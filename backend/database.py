"""Shared SQLite and private Supabase PostgreSQL persistence."""
from __future__ import annotations

import os
import re
import sqlite3
from pathlib import Path
from typing import Any


class _HybridRow(dict):
    def __getitem__(self, key: Any) -> Any:
        if isinstance(key, int):
            return tuple(self.values())[key]
        return super().__getitem__(key)


def _hybrid_dict_row(cursor: Any):
    columns = [column.name for column in cursor.description]
    return lambda values: _HybridRow(zip(columns, values))


class PostgresConnection:
    def __init__(self, connection: Any):
        self._connection = connection

    def execute(self, statement: str, parameters: tuple[Any, ...] = ()):
        cursor = self._connection.cursor(row_factory=_hybrid_dict_row)
        statement = statement.replace("?", "%s")
        statement = re.sub(
            r"\b(ingestions|audit_signoffs|auth_users|auth_sessions|auth_transactions)\b",
            r"planproof.\1",
            statement,
        )
        cursor.execute(statement, parameters)
        return cursor

    def commit(self) -> None:
        self._connection.commit()

    def rollback(self) -> None:
        self._connection.rollback()

    def close(self) -> None:
        self._connection.close()


def _create_tables(connection: Any) -> None:
    connection.execute("""CREATE TABLE IF NOT EXISTS ingestions (
        id TEXT PRIMARY KEY, match_id TEXT NOT NULL, provider TEXT NOT NULL,
        fetched_at TEXT NOT NULL, source_hash TEXT NOT NULL, our_side TEXT NOT NULL,
        payload_json TEXT NOT NULL, normalized_json TEXT NOT NULL
    )""")
    connection.execute("""CREATE TABLE IF NOT EXISTS audit_signoffs (
        id TEXT PRIMARY KEY, ingestion_id TEXT NOT NULL, strategy_version TEXT NOT NULL,
        coach TEXT NOT NULL, signed_at TEXT NOT NULL, report_text TEXT NOT NULL,
        FOREIGN KEY(ingestion_id) REFERENCES ingestions(id)
    )""")
    connection.execute("""CREATE TABLE IF NOT EXISTS auth_users (
        google_sub TEXT PRIMARY KEY,
        email TEXT NOT NULL,
        name TEXT NOT NULL,
        picture TEXT NOT NULL DEFAULT '',
        role TEXT NOT NULL CHECK(role IN ('coach', 'player')),
        created_at INTEGER NOT NULL,
        updated_at INTEGER NOT NULL
    )""")
    connection.execute("""CREATE TABLE IF NOT EXISTS auth_sessions (
        token_hash TEXT PRIMARY KEY,
        google_sub TEXT NOT NULL,
        expires_at INTEGER NOT NULL,
        created_at INTEGER NOT NULL,
        FOREIGN KEY(google_sub) REFERENCES auth_users(google_sub) ON DELETE CASCADE
    )""")
    connection.execute("CREATE INDEX IF NOT EXISTS auth_sessions_expiry ON auth_sessions(expires_at)")
    connection.execute("""CREATE TABLE IF NOT EXISTS auth_transactions (
        transaction_hash TEXT PRIMARY KEY,
        state TEXT NOT NULL,
        nonce TEXT NOT NULL,
        code_verifier TEXT NOT NULL,
        role TEXT NOT NULL CHECK(role IN ('coach', 'player')),
        expires_at INTEGER NOT NULL
    )""")


def _connect_sqlite(database_path: Path) -> sqlite3.Connection:
    database_path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(database_path, timeout=10)
    connection.row_factory = sqlite3.Row
    try:
        connection.execute("PRAGMA foreign_keys = ON")
        _create_tables(connection)
        connection.commit()
    except Exception:
        connection.close()
        raise
    return connection


def _connect_postgres(database_url: str) -> PostgresConnection:
    try:
        import psycopg
    except ImportError as exc:
        raise RuntimeError("SUPABASE_DB_URL is set, but the psycopg driver is not installed") from exc

    raw_connection = psycopg.connect(
        database_url,
        sslmode="verify-full",
        connect_timeout=10,
        prepare_threshold=None,
    )
    connection = PostgresConnection(raw_connection)
    try:
        connection.execute("CREATE SCHEMA IF NOT EXISTS planproof")
        connection.execute("REVOKE ALL ON SCHEMA planproof FROM PUBLIC")
        _create_tables(connection)
        connection.commit()
    except Exception:
        connection.rollback()
        connection.close()
        raise
    return connection


def connect(database_path: Path) -> sqlite3.Connection | PostgresConnection:
    """Open the configured server database, or SQLite when none is configured."""
    database_url = os.getenv("SUPABASE_DB_URL", "").strip()
    if database_url:
        return _connect_postgres(database_url)
    return _connect_sqlite(Path(database_path))