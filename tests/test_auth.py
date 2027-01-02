import sqlite3
import tempfile
import time
import unittest
from pathlib import Path
from urllib.parse import parse_qs, urlsplit
from unittest.mock import patch

from authlib.jose import JsonWebKey, jwt
from fastapi.testclient import TestClient

from backend import app as api
from backend import auth


class GoogleAuthTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.original_db_path = api.DB_PATH
        api.DB_PATH = Path(self.tmp.name) / "auth.sqlite3"
        self.original_settings = {
            "GOOGLE_CLIENT_ID": auth.GOOGLE_CLIENT_ID,
            "GOOGLE_CLIENT_SECRET": auth.GOOGLE_CLIENT_SECRET,
            "GOOGLE_REDIRECT_URI": auth.GOOGLE_REDIRECT_URI,
            "PLANPROOF_APP_ORIGIN": auth.PLANPROOF_APP_ORIGIN,
        }
        auth.GOOGLE_CLIENT_ID = "test-client-id"
        auth.GOOGLE_CLIENT_SECRET = "test-client-secret"
        auth.GOOGLE_REDIRECT_URI = "http://localhost:3000/api/auth/google/callback"
        auth.PLANPROOF_APP_ORIGIN = "http://localhost:3000"
        self.client = TestClient(api.app, follow_redirects=False)
        self.metadata = {
            "issuer": "https://accounts.google.com",
            "authorization_endpoint": "https://accounts.google.com/o/oauth2/v2/auth",
            "token_endpoint": "https://oauth2.googleapis.com/token",
            "jwks_uri": "https://www.googleapis.com/oauth2/v3/certs",
        }

    def tearDown(self):
        self.client.close()
        api.DB_PATH = self.original_db_path
        for name, value in self.original_settings.items():
            setattr(auth, name, value)
        self.tmp.cleanup()

    def begin_login(self, role="coach"):
        with patch.object(auth, "_get_google_metadata", return_value=self.metadata):
            response = self.client.get(f"/api/auth/google/start?role={role}")
        self.login_start_response = response
        self.assertEqual(response.status_code, 302)
        query = parse_qs(urlsplit(response.headers["location"]).query)
        return query

    def finish_login(self, role="coach", identity=None):
        response = self.complete_login(role, identity)
        self.assertEqual(response.status_code, 303)
        self.assertEqual(response.headers["location"], "http://localhost:3000/")
        return response

    def complete_login(self, role="coach", identity=None):
        query = self.begin_login(role)
        identity = identity or {
            "google_sub": "google-sub-1",
            "email": "coach@example.com",
            "name": "Coach Example",
            "picture": "",
        }
        with patch.object(auth, "_get_google_metadata", return_value=self.metadata), \
             patch.object(auth, "_exchange_code", return_value={"id_token": "verified-id-token"}), \
             patch.object(auth, "_verify_google_id_token", return_value=identity):
            response = self.client.get(
                "/api/auth/google/callback",
                params={"code": "one-time-code", "state": query["state"][0]},
            )
        return response

    def test_sign_in_disabled_without_google_credentials(self):
        auth.GOOGLE_CLIENT_ID = ""
        auth.GOOGLE_CLIENT_SECRET = ""
        auth.GOOGLE_REDIRECT_URI = ""

        status = self.client.get("/api/auth/me")
        start = self.client.get("/api/auth/google/start")

        self.assertEqual(status.status_code, 200)
        self.assertFalse(status.json()["configured"])
        self.assertEqual(start.status_code, 503)

    def test_google_redirect_contains_state_nonce_and_pkce(self):
        query = self.begin_login("player")

        self.assertTrue(query["state"][0])
        self.assertTrue(query["nonce"][0])
        self.assertEqual(query["code_challenge_method"], ["S256"])
        self.assertEqual(len(query["code_challenge"][0]), 43)
        transaction_cookie = self.client.cookies.get(auth.TRANSACTION_COOKIE)
        self.assertTrue(transaction_cookie)
        cookie_header = self.login_start_response.headers["set-cookie"].lower()
        self.assertIn("httponly", cookie_header)
        self.assertIn("samesite=lax", cookie_header)
        self.assertIn("path=/api/auth", cookie_header)

    def test_https_origin_marks_oauth_transaction_cookie_secure(self):
        auth.PLANPROOF_APP_ORIGIN = "https://studio.example"
        auth.GOOGLE_REDIRECT_URI = "https://studio.example/api/auth/google/callback"
        with patch.object(auth, "_get_google_metadata", return_value=self.metadata):
            response = self.client.get("/api/auth/google/start?role=coach")

        self.assertEqual(response.status_code, 302)
        self.assertIn("secure", response.headers["set-cookie"].lower())

    def test_callback_rejects_state_mismatch_and_consumes_valid_state_once(self):
        query = self.begin_login()
        response = self.client.get(
            "/api/auth/google/callback",
            params={"code": "one-time-code", "state": "incorrect-state"},
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("state did not match", response.json()["detail"])

        response = self.client.get(
            "/api/auth/google/callback",
            params={"code": "one-time-code", "state": query["state"][0]},
        )
        self.assertEqual(response.status_code, 502)

    def test_verified_google_identity_creates_persistent_player_session(self):
        response = self.finish_login("player")

        current = self.client.get("/api/auth/me")

        self.assertEqual(current.status_code, 200)
        self.assertTrue(current.json()["configured"])
        self.assertEqual(current.json()["user"]["email"], "coach@example.com")
        self.assertEqual(current.json()["user"]["role"], "player")
        cookie = self.client.cookies.get(auth.SESSION_COOKIE)
        self.assertTrue(cookie)
        session_cookie = next(
            value.lower()
            for value in response.headers.get_list("set-cookie")
            if value.startswith(f"{auth.SESSION_COOKIE}=")
        )
        self.assertIn("path=/;", session_cookie)
        conn = sqlite3.connect(api.DB_PATH)
        try:
            stored_session = conn.execute("SELECT token_hash FROM auth_sessions").fetchone()[0]
        finally:
            conn.close()
        self.assertNotEqual(stored_session, cookie)

    def test_workspace_api_requires_a_valid_session_but_health_and_auth_remain_public(self):
        self.assertEqual(self.client.get("/api/health").status_code, 200)
        self.assertIsNone(self.client.get("/api/auth/me").json()["user"])
        self.assertEqual(self.client.get("/api/grid/status").status_code, 401)

        self.finish_login()

        self.assertEqual(self.client.get("/api/grid/status").status_code, 200)

    def test_workspace_mutations_reject_cross_origin_cookie_requests(self):
        self.finish_login()

        response = self.client.post(
            "/api/riot/import",
            json={"match_id": "NA1_123456", "region": "americas", "our_side": "Blue"},
            headers={"Origin": "https://attacker.example"},
        )

        self.assertEqual(response.status_code, 403)
        self.assertIn("cross-origin", response.json()["detail"].lower())

    def test_expired_session_is_not_authenticated(self):
        self.finish_login()
        cookie = self.client.cookies.get(auth.SESSION_COOKIE)
        conn = auth._connect()
        try:
            conn.execute("UPDATE auth_sessions SET expires_at = 0 WHERE token_hash = ?", (auth._token_hash(cookie),))
            conn.commit()
        finally:
            conn.close()

        self.assertIsNone(self.client.get("/api/auth/me").json()["user"])
        self.assertEqual(self.client.get("/api/grid/status").status_code, 401)

    def test_profile_role_change_and_logout_require_same_origin(self):
        self.finish_login()
        wrong_origin = {"Origin": "https://attacker.example"}
        denied_role = self.client.post("/api/auth/profile", json={"role": "player"}, headers=wrong_origin)
        denied_logout = self.client.post("/api/auth/logout", headers=wrong_origin)
        self.assertEqual(denied_role.status_code, 403)
        self.assertEqual(denied_logout.status_code, 403)

        allowed_origin = {"Origin": auth.PLANPROOF_APP_ORIGIN}
        unchanged = self.client.post("/api/auth/profile", json={"role": "coach"}, headers=allowed_origin)
        self.assertEqual(unchanged.status_code, 200)
        self.assertEqual(unchanged.json()["user"]["role"], "coach")

        signed_out = self.client.post("/api/auth/logout", headers=allowed_origin)
        self.assertEqual(signed_out.status_code, 200)
        self.assertIsNone(self.client.get("/api/auth/me").json()["user"])
        self.assertEqual(self.client.get("/api/grid/status").status_code, 401)

    def test_google_account_role_is_fixed_after_first_sign_in(self):
        self.finish_login("coach")
        allowed_origin = {"Origin": auth.PLANPROOF_APP_ORIGIN}

        changed = self.client.post(
            "/api/auth/profile",
            json={"role": "player"},
            headers=allowed_origin,
        )
        self.assertEqual(changed.status_code, 409)
        self.assertIn("cannot be changed", changed.json()["detail"].lower())
        self.assertEqual(self.client.get("/api/auth/me").json()["user"]["role"], "coach")

        unchanged = self.client.post(
            "/api/auth/profile",
            json={"role": "coach"},
            headers=allowed_origin,
        )
        self.assertEqual(unchanged.status_code, 200)
        self.assertEqual(unchanged.json()["user"]["role"], "coach")

    def test_google_login_rejects_role_mismatch_and_allows_saved_role_retry(self):
        for account_number, saved_role in enumerate(("player", "coach"), start=1):
            identity = {
                "google_sub": f"google-sub-{account_number}",
                "email": f"account-{account_number}@example.com",
                "name": f"Account {account_number}",
                "picture": "",
            }
            self.finish_login(saved_role, identity)
            original_session = self.client.cookies.get(auth.SESSION_COOKIE)
            conn = auth._connect()
            try:
                sessions_before = conn.execute("SELECT COUNT(*) FROM auth_sessions").fetchone()[0]
            finally:
                conn.close()

            selected_role = "coach" if saved_role == "player" else "player"
            mismatch = self.complete_login(selected_role, identity)

            self.assertEqual(mismatch.status_code, 303)
            self.assertEqual(
                mismatch.headers["location"],
                f"http://localhost:3000/signin?reason=role_mismatch&role={saved_role}",
            )
            cleared_cookies = [value.lower() for value in mismatch.headers.get_list("set-cookie")]
            for cookie_name in (auth.SESSION_COOKIE, auth.TRANSACTION_COOKIE):
                self.assertTrue(
                    any(cookie.startswith(f"{cookie_name}=") and "max-age=0" in cookie for cookie in cleared_cookies)
                )
            self.assertIsNone(self.client.cookies.get(auth.SESSION_COOKIE))
            self.assertIsNone(self.client.get("/api/auth/me").json()["user"])
            self.assertEqual(auth._user_for_session(original_session)["role"], saved_role)
            conn = auth._connect()
            try:
                self.assertEqual(conn.execute("SELECT COUNT(*) FROM auth_sessions").fetchone()[0], sessions_before)
            finally:
                conn.close()

            self.finish_login(saved_role, identity)
            self.assertEqual(self.client.get("/api/auth/me").json()["user"]["role"], saved_role)

    def test_id_token_signature_and_nonce_are_verified_even_if_token_disables_nonce_check(self):
        private_key = JsonWebKey.generate_key("RSA", 2048, options={"kid": "google-test"}, is_private=True)
        now = int(time.time())
        claims = {
            "iss": "https://accounts.google.com",
            "sub": "google-sub-verified",
            "aud": auth.GOOGLE_CLIENT_ID,
            "iat": now,
            "exp": now + 300,
            "nonce": "expected-nonce",
            "nonce_supported": False,
            "email": "verified@example.com",
            "email_verified": True,
            "name": "Verified User",
        }
        token = jwt.encode({"alg": "RS256", "kid": "google-test"}, claims, private_key).decode("ascii")
        jwks = {"keys": [private_key.as_dict(is_private=False)]}
        metadata = {**self.metadata, "jwks_uri": self.metadata["jwks_uri"]}

        with patch.object(auth, "_fetch_google_jwks", return_value=jwks):
            identity = auth._verify_google_id_token(token, "expected-nonce", metadata)
            with self.assertRaises(ValueError):
                auth._verify_google_id_token(token, "different-nonce", metadata)

        self.assertEqual(identity["google_sub"], "google-sub-verified")
        self.assertEqual(identity["email"], "verified@example.com")


if __name__ == "__main__":
    unittest.main()