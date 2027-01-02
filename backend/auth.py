"""Google OpenID Connect sign-in and opaque browser sessions."""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import secrets
import sys
import time
from typing import Any, Literal
from urllib.parse import urlencode, urlsplit
from urllib.request import Request as URLRequest, urlopen

from authlib.integrations.requests_client import OAuth2Session
from authlib.jose import jwt
from authlib.oidc.core import CodeIDToken
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse, RedirectResponse
from pydantic import BaseModel

from . import database

GOOGLE_DISCOVERY_URL = "https://accounts.google.com/.well-known/openid-configuration"
GOOGLE_CLIENT_ID = os.getenv("GOOGLE_CLIENT_ID", "").strip()
GOOGLE_CLIENT_SECRET = os.getenv("GOOGLE_CLIENT_SECRET", "").strip()
GOOGLE_REDIRECT_URI = os.getenv("GOOGLE_REDIRECT_URI", "").strip()
PLANPROOF_APP_ORIGIN = os.getenv("PLANPROOF_APP_ORIGIN", "http://localhost:3000").strip().rstrip("/")

SESSION_COOKIE = "planproof_session"
TRANSACTION_COOKIE = "planproof_oauth"
SESSION_TTL_SECONDS = 30 * 24 * 60 * 60
TRANSACTION_TTL_SECONDS = 10 * 60
router = APIRouter(prefix="/api/auth", tags=["authentication"])


class ProfileUpdate(BaseModel):
    role: Literal["coach", "player"]


def _database_path():
    app_module = sys.modules.get("backend.app")
    if app_module is not None and getattr(app_module, "DB_PATH", None) is not None:
        return app_module.DB_PATH
    from pathlib import Path

    return Path(os.getenv("PLANPROOF_DB", Path(__file__).resolve().parent / "planproof.sqlite3"))


def _connect():
    return database.connect(_database_path())


def _canonical_origin(value: str) -> str:
    parsed = urlsplit(value)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname or parsed.username or parsed.password:
        raise ValueError("Invalid application origin")
    if parsed.path not in {"", "/"} or parsed.query or parsed.fragment:
        raise ValueError("Application origin must not include a path")
    hostname = parsed.hostname.lower()
    if parsed.scheme == "http" and hostname not in {"localhost", "127.0.0.1", "::1"}:
        raise ValueError("Non-local application origins must use HTTPS")
    port = parsed.port
    default_port = 80 if parsed.scheme == "http" else 443
    host = f"[{hostname}]" if ":" in hostname else hostname
    netloc = f"{host}:{port}" if port is not None and port != default_port else host
    return f"{parsed.scheme}://{netloc}"


def _configuration_ready() -> bool:
    if not GOOGLE_CLIENT_ID or not GOOGLE_CLIENT_SECRET or not GOOGLE_REDIRECT_URI:
        return False
    try:
        app_origin = _canonical_origin(PLANPROOF_APP_ORIGIN)
        redirect = urlsplit(GOOGLE_REDIRECT_URI)
        redirect_origin = _canonical_origin(f"{redirect.scheme}://{redirect.netloc}")
        return (
            redirect_origin == app_origin
            and redirect.path == "/api/auth/google/callback"
            and not redirect.query
            and not redirect.fragment
        )
    except ValueError:
        return False


def _require_configuration() -> None:
    if not _configuration_ready():
        raise HTTPException(
            status_code=503,
            detail="Google sign-in is not configured. Check the server's Google OAuth settings and callback URL.",
        )


def _google_endpoint(value: Any, allowed_hosts: set[str]) -> str:
    if not isinstance(value, str):
        raise ValueError("Invalid Google discovery endpoint")
    parsed = urlsplit(value)
    if (parsed.scheme != "https" or parsed.hostname not in allowed_hosts or parsed.username or parsed.password
            or parsed.port is not None or parsed.query or parsed.fragment):
        raise ValueError("Invalid Google discovery endpoint")
    return value


def _get_google_metadata() -> dict[str, Any]:
    request = URLRequest(GOOGLE_DISCOVERY_URL, headers={"Accept": "application/json"})
    with urlopen(request, timeout=8) as response:
        raw = response.read(256 * 1024 + 1)
    if len(raw) > 256 * 1024:
        raise ValueError("Google discovery response was too large")
    metadata = json.loads(raw)
    if not isinstance(metadata, dict) or metadata.get("issuer") != "https://accounts.google.com":
        raise ValueError("Invalid Google discovery document")
    metadata["authorization_endpoint"] = _google_endpoint(metadata.get("authorization_endpoint"), {"accounts.google.com"})
    metadata["token_endpoint"] = _google_endpoint(metadata.get("token_endpoint"), {"oauth2.googleapis.com"})
    metadata["jwks_uri"] = _google_endpoint(metadata.get("jwks_uri"), {"www.googleapis.com"})
    return metadata


def _new_oauth_client() -> OAuth2Session:
    return OAuth2Session(
        GOOGLE_CLIENT_ID,
        GOOGLE_CLIENT_SECRET,
        scope="openid email profile",
        redirect_uri=GOOGLE_REDIRECT_URI,
    )


def _exchange_code(code: str, code_verifier: str, token_endpoint: str) -> dict[str, Any]:
    client = _new_oauth_client()
    return client.fetch_token(token_endpoint, code=code, code_verifier=code_verifier)


def _fetch_google_jwks(jwks_uri: str) -> dict[str, Any]:
    request = URLRequest(jwks_uri, headers={"Accept": "application/json"})
    with urlopen(request, timeout=8) as response:
        raw = response.read(256 * 1024 + 1)
    if len(raw) > 256 * 1024:
        raise ValueError("Google signing-key response was too large")
    keys = json.loads(raw)
    if not isinstance(keys, dict) or not isinstance(keys.get("keys"), list):
        raise ValueError("Invalid Google signing-key response")
    return keys


def _verify_google_id_token(id_token: str, expected_nonce: str, metadata: dict[str, Any]) -> dict[str, str]:
    jwks = _fetch_google_jwks(metadata["jwks_uri"])
    claims = jwt.decode(id_token, jwks, claims_cls=CodeIDToken)
    claims.validate(leeway=60)

    now = time.time()
    issuer = claims.get("iss")
    if issuer not in {"https://accounts.google.com", "accounts.google.com"}:
        raise ValueError("Invalid Google ID-token issuer")
    audiences = claims.get("aud")
    if isinstance(audiences, str):
        audiences = [audiences]
    if not isinstance(audiences, list) or GOOGLE_CLIENT_ID not in audiences:
        raise ValueError("Google ID token was issued for a different client")
    if len(audiences) > 1 and claims.get("azp") != GOOGLE_CLIENT_ID:
        raise ValueError("Google ID token has an invalid authorized party")
    if not isinstance(claims.get("exp"), (int, float)) or claims["exp"] <= now:
        raise ValueError("Google ID token is expired")
    if not isinstance(claims.get("iat"), (int, float)) or claims["iat"] > now + 60:
        raise ValueError("Google ID token has an invalid issue time")
    nonce = claims.get("nonce")
    if not isinstance(nonce, str) or not hmac.compare_digest(nonce, expected_nonce):
        raise ValueError("Google ID token nonce did not match")
    if claims.get("email_verified") is not True:
        raise ValueError("Google account email is not verified")

    google_sub = claims.get("sub")
    email = claims.get("email")
    name = claims.get("name") or email
    picture = claims.get("picture") or ""
    if not isinstance(google_sub, str) or not google_sub or len(google_sub) > 255:
        raise ValueError("Google ID token has no usable account identifier")
    if not isinstance(email, str) or not email or len(email) > 320:
        raise ValueError("Google ID token has no usable email")
    if not isinstance(name, str) or not name or len(name) > 200:
        name = email
    if not isinstance(picture, str) or len(picture) > 2048:
        picture = ""
    return {"google_sub": google_sub, "email": email, "name": name, "picture": picture}


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _set_auth_cookie(response: JSONResponse | RedirectResponse, name: str, value: str, max_age: int) -> None:
    response.set_cookie(
        name,
        value,
        max_age=max_age,
        path="/" if name == SESSION_COOKIE else "/api/auth",
        secure=PLANPROOF_APP_ORIGIN.startswith("https://"),
        httponly=True,
        samesite="lax",
    )


def _clear_auth_cookie(response: JSONResponse | RedirectResponse, name: str) -> None:
    response.delete_cookie(
        name,
        path="/" if name == SESSION_COOKIE else "/api/auth",
        secure=PLANPROOF_APP_ORIGIN.startswith("https://"),
        httponly=True,
        samesite="lax",
    )


def _user_for_session(token: str | None) -> dict[str, str] | None:
    if not token:
        return None
    conn = _connect()
    try:
        row = conn.execute(
            """SELECT u.email, u.name, u.picture, u.role
               FROM auth_sessions s JOIN auth_users u ON u.google_sub = s.google_sub
               WHERE s.token_hash = ? AND s.expires_at > ?""",
            (_token_hash(token), int(time.time())),
        ).fetchone()
        return dict(row) if row else None
    finally:
        conn.close()


def _require_same_origin(request: Request) -> None:
    origin = request.headers.get("origin")
    try:
        expected = _canonical_origin(PLANPROOF_APP_ORIGIN)
        actual = _canonical_origin(origin or "")
    except ValueError:
        raise HTTPException(status_code=403, detail="A same-origin browser request is required") from None
    if actual != expected:
        raise HTTPException(status_code=403, detail="Cross-origin account changes are not allowed")


@router.get("/me")
def get_current_account(request: Request) -> dict[str, Any]:
    return {
        "configured": _configuration_ready(),
        "user": _user_for_session(request.cookies.get(SESSION_COOKIE)),
    }


@router.get("/google/start")
def google_start(role: Literal["coach", "player"] = "coach") -> RedirectResponse:
    _require_configuration()
    try:
        metadata = _get_google_metadata()
        transaction_token = secrets.token_urlsafe(32)
        nonce = secrets.token_urlsafe(32)
        code_verifier = secrets.token_urlsafe(64)
        challenge = base64.urlsafe_b64encode(hashlib.sha256(code_verifier.encode("ascii")).digest()).rstrip(b"=").decode("ascii")
        authorization_url, state = _new_oauth_client().create_authorization_url(
            metadata["authorization_endpoint"],
            nonce=nonce,
            code_challenge=challenge,
            code_challenge_method="S256",
            access_type="online",
            prompt="select_account",
        )
        now = int(time.time())
        conn = _connect()
        try:
            conn.execute("DELETE FROM auth_transactions WHERE expires_at <= ?", (now,))
            conn.execute(
                "INSERT INTO auth_transactions(transaction_hash, state, nonce, code_verifier, role, expires_at) VALUES (?, ?, ?, ?, ?, ?)",
                (_token_hash(transaction_token), state, nonce, code_verifier, role, now + TRANSACTION_TTL_SECONDS),
            )
            conn.commit()
        finally:
            conn.close()
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(status_code=503, detail="Google sign-in could not be started. Check the server configuration and network.") from None

    response = RedirectResponse(authorization_url, status_code=302)
    _set_auth_cookie(response, TRANSACTION_COOKIE, transaction_token, TRANSACTION_TTL_SECONDS)
    return response


@router.get("/google/callback")
def google_callback(request: Request) -> RedirectResponse:
    _require_configuration()
    provider_error = request.query_params.get("error")
    if provider_error:
        response = RedirectResponse(f"{_canonical_origin(PLANPROOF_APP_ORIGIN)}/signin?reason=cancelled", status_code=303)
        _clear_auth_cookie(response, TRANSACTION_COOKIE)
        return response

    code = request.query_params.get("code", "")
    state = request.query_params.get("state", "")
    transaction_token = request.cookies.get(TRANSACTION_COOKIE, "")
    if not code or len(code) > 4096 or not state or len(state) > 512 or not transaction_token:
        raise HTTPException(status_code=400, detail="Google sign-in response is incomplete. Start sign-in again.")

    conn = _connect()
    try:
        transaction = conn.execute(
            "SELECT state, nonce, code_verifier, role, expires_at FROM auth_transactions WHERE transaction_hash = ?",
            (_token_hash(transaction_token),),
        ).fetchone()
        if not transaction or transaction["expires_at"] <= int(time.time()):
            if transaction:
                conn.execute("DELETE FROM auth_transactions WHERE transaction_hash = ?", (_token_hash(transaction_token),))
                conn.commit()
            raise HTTPException(status_code=400, detail="Google sign-in expired. Start sign-in again.")
        if not hmac.compare_digest(transaction["state"], state):
            raise HTTPException(status_code=400, detail="Google sign-in state did not match. Start sign-in again.")
        conn.execute("DELETE FROM auth_transactions WHERE transaction_hash = ?", (_token_hash(transaction_token),))
        conn.commit()
    finally:
        conn.close()

    try:
        metadata = _get_google_metadata()
        token_response = _exchange_code(code, transaction["code_verifier"], metadata["token_endpoint"])
        id_token = token_response.get("id_token") if isinstance(token_response, dict) else None
        if not isinstance(id_token, str) or not id_token:
            raise ValueError("Google did not return an ID token")
        identity = _verify_google_id_token(id_token, transaction["nonce"], metadata)
        now = int(time.time())
        conn = _connect()
        try:
            conn.execute(
                """INSERT INTO auth_users(google_sub, email, name, picture, role, created_at, updated_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?) ON CONFLICT(google_sub) DO NOTHING""",
                (identity["google_sub"], identity["email"], identity["name"], identity["picture"], transaction["role"], now, now),
            )
            user = conn.execute("SELECT role FROM auth_users WHERE google_sub = ?", (identity["google_sub"],)).fetchone()
            if not user or user["role"] not in {"coach", "player"}:
                raise ValueError("Google account has no valid saved profile role")
            saved_role = user["role"]
            conn.execute(
                "UPDATE auth_users SET email = ?, name = ?, picture = ?, updated_at = ? WHERE google_sub = ?",
                (identity["email"], identity["name"], identity["picture"], now, identity["google_sub"]),
            )
            if saved_role == transaction["role"]:
                session_token = secrets.token_urlsafe(32)
                conn.execute(
                    "INSERT INTO auth_sessions(token_hash, google_sub, expires_at, created_at) VALUES (?, ?, ?, ?)",
                    (_token_hash(session_token), identity["google_sub"], now + SESSION_TTL_SECONDS, now),
                )
            conn.commit()
        finally:
            conn.close()
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(status_code=502, detail="Google sign-in could not be verified. Start sign-in again.") from None

    if saved_role != transaction["role"]:
        query = urlencode({"reason": "role_mismatch", "role": saved_role})
        response = RedirectResponse(f"{_canonical_origin(PLANPROOF_APP_ORIGIN)}/signin?{query}", status_code=303)
        _clear_auth_cookie(response, SESSION_COOKIE)
        _clear_auth_cookie(response, TRANSACTION_COOKIE)
        return response

    response = RedirectResponse(f"{_canonical_origin(PLANPROOF_APP_ORIGIN)}/", status_code=303)
    _set_auth_cookie(response, SESSION_COOKIE, session_token, SESSION_TTL_SECONDS)
    _clear_auth_cookie(response, TRANSACTION_COOKIE)
    return response


@router.post("/profile")
def update_profile(profile: ProfileUpdate, request: Request) -> dict[str, Any]:
    _require_same_origin(request)
    token = request.cookies.get(SESSION_COOKIE)
    user = _user_for_session(token)
    if not token or not user:
        raise HTTPException(status_code=401, detail="Sign in before updating your profile")
    if profile.role != user["role"]:
        raise HTTPException(status_code=409, detail="Your profile role is fixed after your first sign-in and cannot be changed")
    return {"user": user}


@router.post("/logout")
def logout(request: Request) -> JSONResponse:
    _require_same_origin(request)
    token = request.cookies.get(SESSION_COOKIE)
    if token:
        conn = _connect()
        try:
            conn.execute("DELETE FROM auth_sessions WHERE token_hash = ?", (_token_hash(token),))
            conn.commit()
        finally:
            conn.close()
    response = JSONResponse({"signed_out": True})
    _clear_auth_cookie(response, SESSION_COOKIE)
    return response