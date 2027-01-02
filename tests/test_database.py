import os
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from backend import database


class DatabaseTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "planproof.sqlite3"
        self.environment = patch.dict(os.environ, {}, clear=True)
        self.environment.start()

    def tearDown(self):
        self.environment.stop()
        self.tmp.cleanup()

    def test_sqlite_fallback_creates_all_private_application_tables(self):
        conn = database.connect(self.path)
        try:
            tables = {
                row[0]
                for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'").fetchall()
            }
            self.assertTrue({
                "ingestions", "audit_signoffs", "auth_users", "auth_sessions", "auth_transactions",
            }.issubset(tables))
            self.assertEqual(conn.execute("PRAGMA foreign_keys").fetchone()[0], 1)
        finally:
            conn.close()

    def test_supabase_connection_uses_verified_tls_and_private_schema(self):
        cursor = Mock()
        connection = Mock()
        connection.cursor.return_value = cursor
        psycopg = types.SimpleNamespace(connect=Mock(return_value=connection))
        with patch.dict(sys.modules, {"psycopg": psycopg}), patch.dict(
            os.environ, {"SUPABASE_DB_URL": "postgresql://db.example.test/planproof?sslmode=disable"}
        ):
            conn = database.connect(self.path)

        self.assertIsInstance(conn, database.PostgresConnection)
        psycopg.connect.assert_called_once_with(
            "postgresql://db.example.test/planproof?sslmode=disable",
            sslmode="verify-full",
            connect_timeout=10,
            prepare_threshold=None,
        )
        statements = [call.args[0] for call in cursor.execute.call_args_list]
        self.assertIn("CREATE SCHEMA IF NOT EXISTS planproof", statements)
        self.assertTrue(any("CREATE TABLE IF NOT EXISTS planproof.auth_sessions" in sql for sql in statements))

    def test_postgres_adapter_translates_placeholders_and_preserves_row_access(self):
        class FakeCursor:
            description = [types.SimpleNamespace(name="match_id"), types.SimpleNamespace(name="count")]

            def __init__(self):
                self.statement = None
                self.parameters = None
                self.row_factory = None

            def execute(self, statement, parameters):
                self.statement = statement
                self.parameters = parameters

            def fetchone(self):
                return self.row_factory(self)(["EUW1_1", 4])

        class FakeConnection:
            def __init__(self):
                self.cursor_instance = FakeCursor()

            def cursor(self, *, row_factory):
                self.cursor_instance.row_factory = row_factory
                return self.cursor_instance

        raw_connection = FakeConnection()
        conn = database.PostgresConnection(raw_connection)
        row = conn.execute("SELECT match_id FROM ingestions WHERE id=?", ("ingestion-id",)).fetchone()

        self.assertEqual(
            raw_connection.cursor_instance.statement,
            "SELECT match_id FROM planproof.ingestions WHERE id=%s",
        )
        self.assertEqual(raw_connection.cursor_instance.parameters, ("ingestion-id",))
        self.assertEqual(row["match_id"], "EUW1_1")
        self.assertEqual(row[1], 4)

    def test_configured_database_failure_does_not_fall_back_to_sqlite(self):
        psycopg = types.SimpleNamespace(connect=Mock(side_effect=OSError("connection refused")))
        with patch.dict(sys.modules, {"psycopg": psycopg}), patch.dict(
            os.environ, {"SUPABASE_DB_URL": "postgresql://db.example.test/planproof"}
        ):
            with self.assertRaisesRegex(OSError, "connection refused"):
                database.connect(self.path)

        self.assertFalse(self.path.exists())


if __name__ == "__main__":
    unittest.main()