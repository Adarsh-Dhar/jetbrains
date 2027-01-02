import io
import json
import os
import secrets
import sqlite3
import ssl
import tempfile
import time
import unittest
from pathlib import Path
from urllib.error import HTTPError, URLError
from unittest.mock import patch
from fastapi.testclient import TestClient

from backend import app as api
from backend import auth
from test_normalizer import fixture


def strategy_ai_schema():
    roles = "Team,Top,Jungle,Mid,ADC,Support"
    return [
        {"name": "Plays", "fields": [
            "Play name", "Type:Objective contest,Objective trade,Tower pressure,Split push,Siege,Tempo",
            "Desired outcome", "Preconditions", "Trigger or timing", "Participants", f"Owner:{roles}",
            "Actions and expected map state", "Risk", "Alternative", "Alternative play@Plays",
        ]},
        {"name": "Assumptions", "fields": ["Assumption", "Explanation", "Play it supports@Plays", "If it proves false"]},
        {"name": "Commitments", "fields": [
            "Commitment", "Type:Outcome,Process,Decision,Tactical behaviour,Strategic hypothesis",
            "Rule:Custom (human review),First Dragon", "Success criteria", "Failure criteria", "Limits (N, M or lane)",
            "Trigger and preconditions", "Approved exception", f"Owner:{roles}", "Supports play@Plays",
            "Depends on@Commitments", "Conflicts or alternative@Commitments", "Evidence required",
        ]},
        {"name": "Assignments", "fields": [
            f"Role:{roles}", "Responsibility", "Linked play@Plays", "Information to communicate",
            "Decisions this player owns", "If the team response is unavailable",
        ]},
    ]


def complete_strategy_ai_output():
    plays = []
    for key, name, kind in [
        ("p-bot", "Establish bot pressure", "Tempo"),
        ("p-dragon", "Prepare first Dragon", "Objective contest"),
        ("p-mid", "Convert pressure to mid", "Tower pressure"),
    ]:
        plays.append({"key": key, "list": "Plays", "source": "proposal", "quote": "", "values": {
            "Play name": name, "Type": kind, "Desired outcome": "Create a safe advantage for our team.",
            "Preconditions": "Unresolved: confirm the lane state.", "Trigger or timing": "When the stated conditions are met.",
            "Participants": "Jungle, Mid, ADC and Support as available.", "Owner": "Team",
            "Actions and expected map state": "Coordinate the stated play and reassess map state.",
            "Risk": "The opponent responds first.", "Alternative": "Disengage and trade the opposite side.",
            "Alternative play": "p-bot" if key == "p-dragon" else "",
        }})
    assumptions = [
        {"key": "a-bot", "list": "Assumptions", "source": "proposal", "quote": "", "values": {
            "Assumption": "Bot can create early pressure.", "Explanation": "This enables the route described in the brief.",
            "Play it supports": "p-bot", "If it proves false": "Avoid forcing and reassess the route.",
        }},
        {"key": "a-dragon", "list": "Assumptions", "source": "proposal", "quote": "", "values": {
            "Assumption": "The team can prepare river safely.", "Explanation": "Preparation depends on coordinated lane movement.",
            "Play it supports": "p-dragon", "If it proves false": "Trade the objective instead.",
        }},
        {"key": "a-mid", "list": "Assumptions", "source": "proposal", "quote": "", "values": {
            "Assumption": "Bot pressure can create a mid transition.", "Explanation": "The transition must follow a safe window.",
            "Play it supports": "p-mid", "If it proves false": "Keep pressure in bot lane.",
        }},
    ]
    commitments = []
    for i, play_key in enumerate(("p-bot", "p-dragon", "p-mid"), 1):
        commitments.append({"key": f"c-{i}", "list": "Commitments", "source": "proposal", "quote": "", "values": {
            "Commitment": f"Review play {i} conditions", "Type": "Process", "Rule": "Custom (human review)",
            "Success criteria": "Coach confirms the agreed condition was met.", "Failure criteria": "Coach confirms the condition was missed.",
            "Limits (N, M or lane)": "No automated threshold proposed.", "Trigger and preconditions": "Review after the play trigger.",
            "Approved exception": "None unless the coach records an exception.", "Owner": "Team", "Supports play": play_key,
            "Depends on": "", "Conflicts or alternative": "", "Evidence required": "Coach review of the match record.",
        }})
    assignments = []
    for i, (role, play_key) in enumerate(zip(("Top", "Jungle", "Mid", "ADC", "Support"),
                                               ("p-mid", "p-dragon", "p-dragon", "p-bot", "p-bot")), 1):
        assignments.append({"key": f"r-{i}", "list": "Assignments", "source": "proposal", "quote": "", "values": {
            "Role": role, "Responsibility": f"Coordinate the {role} responsibility for the selected play.",
            "Linked play": play_key, "Information to communicate": "Communicate position and readiness.",
            "Decisions this player owns": "Use the agreed trigger and call when it changes.",
            "If the team response is unavailable": "Use the linked play's safe alternative.",
        }})
    return {
        "fields": [
            {"name": "Strategic intent", "value": "Build bot pressure and use it to contest objectives.", "source": "proposal", "quote": ""},
            {"name": "How we gain and convert advantages", "value": "Convert pressure into a safe Dragon setup and mid transition.", "source": "proposal", "quote": ""},
        ],
        "items": plays + assumptions + commitments + assignments,
        "questions": ["What jungle route is available for this match?"],
    }


def grouped_strategy_ai_output():
    output = complete_strategy_ai_output()
    grouped = {name: [] for name in ("Plays", "Assumptions", "Commitments", "Assignments")}
    for item in output["items"]:
        list_name = item.pop("list")
        grouped[list_name].append(item)
    output["items"] = grouped
    return output


class ApiTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        api.DB_PATH = Path(self.tmp.name) / "test.sqlite3"
        api.RIOT_API_KEY = "test-key"
        self.original_gemini_key = api.GEMINI_API_KEY
        self.original_gemini_model = api.GEMINI_MODEL
        self.match, self.timeline = fixture()
        self.original_get = api._riot_get
        def fake_get(url):
            return self.match if "/timeline" not in url else self.timeline
        api._riot_get = fake_get
        self.session_token = secrets.token_urlsafe(32)
        now = int(time.time())
        conn = api.db()
        try:
            conn.execute(
                "INSERT INTO auth_users(google_sub, email, name, picture, role, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                ("test-user", "test@example.com", "Test User", "", "coach", now, now),
            )
            conn.execute(
                "INSERT INTO auth_sessions(token_hash, google_sub, expires_at, created_at) VALUES (?, ?, ?, ?)",
                (auth._token_hash(self.session_token), "test-user", now + 3600, now),
            )
            conn.commit()
        finally:
            conn.close()
        self.client = self.authenticated_client()

    def authenticated_client(self, raise_server_exceptions=True):
        client = TestClient(
            api.app,
            raise_server_exceptions=raise_server_exceptions,
            headers={"Origin": auth.PLANPROOF_APP_ORIGIN},
        )
        client.cookies.set(auth.SESSION_COOKIE, self.session_token, path="/")
        return client

    def tearDown(self):
        api._riot_get = self.original_get
        api.GEMINI_API_KEY = self.original_gemini_key
        api.GEMINI_MODEL = self.original_gemini_model
        self.tmp.cleanup()

    def test_authenticated_server_import_persists_and_signs_off(self):
        response = self.client.post("/api/riot/import", json={
            "match_id": "NA1_123456", "region": "americas", "our_side": "Blue"
        })
        self.assertEqual(response.status_code, 200, response.text)
        payload = response.json()
        self.assertTrue(payload["sourceAuthenticated"])
        self.assertTrue(payload["provenance"]["authenticated"])
        self.assertEqual(len(payload["players"]), 10)
        ingestion_id = payload["provenance"]["ingestionId"]
        fetched = self.client.get(f"/api/ingestions/{ingestion_id}")
        self.assertEqual(fetched.status_code, 200)
        signoff = self.client.post("/api/audits/signoff", json={
            "ingestion_id": ingestion_id, "strategy_version": "1",
            "coach": "Coach", "report_text": "Test report"
        })
        self.assertEqual(signoff.status_code, 200, signoff.text)
        self.assertTrue(signoff.json()["server_persisted"])

    def test_riot_match_and_timeline_requests_send_identifying_user_agent(self):
        responses = [
            io.BytesIO(json.dumps(self.match).encode("utf-8")),
            io.BytesIO(json.dumps(self.timeline).encode("utf-8")),
        ]
        with patch.object(api, "_riot_get", self.original_get), patch.object(
            api, "urlopen", side_effect=responses
        ) as request:
            response = self.client.post("/api/riot/import", json={
                "match_id": "NA1_123456", "region": "americas", "our_side": "Blue"
            })

        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(request.call_count, 2)
        requested_urls = []
        for call in request.call_args_list:
            riot_request = call.args[0]
            headers = {name.lower(): value for name, value in riot_request.header_items()}
            requested_urls.append(riot_request.full_url)
            self.assertEqual(headers["user-agent"], api.RIOT_USER_AGENT)
            self.assertEqual(headers["x-riot-token"], "test-key")
            self.assertEqual(headers["accept"], "application/json")
        self.assertTrue(requested_urls[0].endswith("/lol/match/v5/matches/NA1_123456"))
        self.assertTrue(requested_urls[1].endswith("/lol/match/v5/matches/NA1_123456/timeline"))

    def test_riot_import_rejects_unsafe_match_id(self):
        response = self.client.post("/api/riot/import", json={
            "match_id": "../etc/passwd", "region": "americas", "our_side": "Blue"
        })
        self.assertEqual(response.status_code, 422)

    def test_riot_import_rejects_mismatched_timeline_match_id(self):
        original = api._riot_get
        def wrong_timeline(url):
            payload = original(url)
            if "/timeline" in url:
                payload = json.loads(json.dumps(payload))
                payload["metadata"]["matchId"] = "NA1_999999"
            return payload
        api._riot_get = wrong_timeline
        try:
            response = self.client.post("/api/riot/import", json={
                "match_id": "NA1_123456", "region": "americas", "our_side": "Blue"
            })
        finally:
            api._riot_get = original
        self.assertEqual(response.status_code, 502)

    def test_riot_import_rejects_malformed_metadata_as_sanitized_json(self):
        def malformed_metadata(url):
            payload = json.loads(json.dumps(self.match))
            payload["metadata"] = "unexpected metadata"
            return payload if "/timeline" not in url else self.timeline

        with patch.object(api, "_riot_get", side_effect=malformed_metadata):
            with self.authenticated_client(raise_server_exceptions=False) as client:
                response = client.post("/api/riot/import", json={
                    "match_id": "NA1_123456", "region": "americas", "our_side": "Blue"
                })
        self.assertEqual(response.status_code, 502)
        self.assertIn("application/json", response.headers["content-type"])
        self.assertIn("metadata", response.json()["detail"].lower())
        conn = api.db()
        try:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM ingestions").fetchone()[0], 0)
        finally:
            conn.close()

    def test_riot_import_sanitizes_normalization_failure(self):
        with patch.object(api, "normalize_riot_match", side_effect=ValueError("private malformed provider payload")):
            with self.authenticated_client(raise_server_exceptions=False) as client:
                response = client.post("/api/riot/import", json={
                    "match_id": "NA1_123456", "region": "americas", "our_side": "Blue"
                })
        self.assertEqual(response.status_code, 502)
        self.assertIn("application/json", response.headers["content-type"])
        self.assertIn("could not be normalized", response.json()["detail"].lower())
        self.assertNotIn("private malformed provider payload", response.text)

    def test_riot_import_reports_database_failure_as_json_without_persisting(self):
        conn = api.db()
        conn.close()
        original_db = api.db
        with patch.object(api, "db", side_effect=sqlite3.OperationalError("private database path")):
            with self.authenticated_client(raise_server_exceptions=False) as client:
                response = client.post("/api/riot/import", json={
                    "match_id": "NA1_123456", "region": "americas", "our_side": "Blue"
                })
        self.assertEqual(response.status_code, 500)
        self.assertIn("application/json", response.headers["content-type"])
        self.assertIn("could not be stored", response.json()["detail"].lower())
        self.assertNotIn("private database path", response.text)
        conn = original_db()
        try:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM ingestions").fetchone()[0], 0)
        finally:
            conn.close()

    def test_riot_import_correlates_unexpected_failures_without_exposing_exception_text(self):
        with self.assertLogs("backend.app", level="ERROR") as captured, patch.object(
            api, "_riot_get", side_effect=RuntimeError("private upstream implementation detail")
        ):
            with self.authenticated_client(raise_server_exceptions=False) as client:
                response = client.post("/api/riot/import", json={
                    "match_id": "NA1_123456", "region": "americas", "our_side": "Blue"
                })
        self.assertEqual(response.status_code, 500)
        self.assertIn("application/json", response.headers["content-type"])
        detail = response.json()["detail"]
        self.assertIn("reference", detail.lower())
        self.assertNotIn("private upstream implementation detail", response.text)
        self.assertTrue(any("RuntimeError" in record for record in captured.output))
        reference = detail.rsplit(" ", 1)[-1]
        self.assertTrue(any(reference in record for record in captured.output))

    def test_riot_get_rejects_invalid_utf8_as_sanitized_upstream_json_error(self):
        class FakeResponse:
            def __enter__(self): return self
            def __exit__(self, *args): return False
            def read(self, size=-1): return b"\xff"

        with patch.object(api, "urlopen", return_value=FakeResponse()):
            with self.assertRaises(api.HTTPException) as raised:
                self.original_get("https://americas.api.riotgames.com/test")
        self.assertEqual(raised.exception.status_code, 502)
        self.assertIn("invalid JSON", raised.exception.detail)

    def test_riot_get_retries_connection_reset_and_returns_success(self):
        class FakeResponse:
            def __enter__(self): return self
            def __exit__(self, *args): return False
            def read(self, size=-1): return b'{"matchId":"NA1_123456"}'

        with patch("time.sleep"), patch.object(api, "urlopen", side_effect=[
            URLError(ConnectionResetError(54, "Connection reset by peer")), FakeResponse()
        ]) as request:
            payload = self.original_get("https://americas.api.riotgames.com/test")
        self.assertEqual(payload["matchId"], "NA1_123456")
        self.assertEqual(request.call_count, 2)

    def test_riot_get_bounds_reset_retries_and_sanitizes_network_diagnostic(self):
        reset = URLError(ConnectionResetError(54, "Connection reset by peer"))
        with patch("time.sleep"), patch.object(api, "urlopen", side_effect=reset) as request:
            with self.assertRaises(api.HTTPException) as raised:
                self.original_get("https://americas.api.riotgames.com/test")
        self.assertEqual(request.call_count, 3)
        self.assertEqual(raised.exception.status_code, 502)
        self.assertIn("Riot API connection reset", raised.exception.detail)
        self.assertNotIn("ConnectionResetError", raised.exception.detail)
        self.assertNotIn("54", raised.exception.detail)

    def test_riot_get_retries_timeout_but_not_tls_or_upstream_auth_and_rate_limit(self):
        with patch("time.sleep"), patch.object(api, "urlopen", side_effect=TimeoutError()) as request:
            with self.assertRaises(api.HTTPException) as raised:
                self.original_get("https://americas.api.riotgames.com/test")
        self.assertEqual(request.call_count, 3)
        self.assertIn("timed out", raised.exception.detail.lower())

        cases = [
            (URLError(ssl.SSLCertVerificationError("certificate verify failed")), 1, "TLS certificate"),
            (HTTPError("https://riot.invalid", 401, "Unauthorized", {}, io.BytesIO(b"secret body")), 1, "RIOT_API_KEY"),
            (HTTPError("https://riot.invalid", 429, "Rate limited", {}, io.BytesIO(b"secret body")), 1, "rate limit"),
        ]
        for error, expected_calls, expected_detail in cases:
            with self.subTest(error=type(error).__name__), patch.object(api, "urlopen", side_effect=error) as request:
                with self.assertRaises(api.HTTPException) as raised:
                    self.original_get("https://americas.api.riotgames.com/test")
            self.assertEqual(request.call_count, expected_calls)
            self.assertIn(expected_detail.lower(), raised.exception.detail.lower())
            self.assertNotIn("secret body", raised.exception.detail)

    def test_riot_get_distinguishes_cloudflare_1010_from_generic_forbidden(self):
        errors = [
            (HTTPError("https://riot.invalid", 403, "Forbidden", {}, io.BytesIO(b"error code: 1010")),
             "Cloudflare", "separate from API-key validation"),
            (HTTPError("https://riot.invalid", 403, "Forbidden", {}, io.BytesIO(b"private provider body")),
             "HTTP 403", "does not distinguish"),
        ]
        for error, expected_detail, additional_detail in errors:
            with self.subTest(expected_detail=expected_detail), patch.object(api, "urlopen", side_effect=error):
                with self.assertRaises(api.HTTPException) as raised:
                    self.original_get("https://americas.api.riotgames.com/test")
            self.assertEqual(raised.exception.status_code, 502)
            self.assertIn(expected_detail.lower(), raised.exception.detail.lower())
            self.assertIn(additional_detail.lower(), raised.exception.detail.lower())
            self.assertNotIn("private provider body", raised.exception.detail)

    def test_riot_get_retries_server_errors_without_exposing_provider_body(self):
        class FakeResponse:
            def __enter__(self): return self
            def __exit__(self, *args): return False
            def read(self, size=-1): return b'{"matchId":"NA1_123456"}'

        unavailable = HTTPError("https://riot.invalid", 503, "Unavailable", {}, io.BytesIO(b"private provider body"))
        with patch("time.sleep"), patch.object(api, "urlopen", side_effect=[unavailable, FakeResponse()]) as request:
            payload = self.original_get("https://americas.api.riotgames.com/test")
        self.assertEqual(payload["matchId"], "NA1_123456")
        self.assertEqual(request.call_count, 2)

        unavailable_errors = [HTTPError("https://riot.invalid", 503, "Unavailable", {}, io.BytesIO(b"private provider body")) for _ in range(3)]
        with patch("time.sleep"), patch.object(api, "urlopen", side_effect=unavailable_errors) as request:
            with self.assertRaises(api.HTTPException) as raised:
                self.original_get("https://americas.api.riotgames.com/test")
        self.assertEqual(request.call_count, 3)
        self.assertEqual(raised.exception.status_code, 502)
        self.assertIn("temporarily unavailable", raised.exception.detail.lower())
        self.assertNotIn("private provider body", raised.exception.detail)

    def test_riot_import_does_not_persist_when_timeline_fetch_fails(self):
        def fail_timeline(url):
            if "/timeline" in url:
                raise api.HTTPException(status_code=502, detail="Riot API connection reset")
            return self.match

        original = api._riot_get
        api._riot_get = fail_timeline
        try:
            response = self.client.post("/api/riot/import", json={
                "match_id": "NA1_123456", "region": "americas", "our_side": "Blue"
            })
        finally:
            api._riot_get = original
        self.assertEqual(response.status_code, 502)
        conn = api.db()
        try:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM ingestions").fetchone()[0], 0)
        finally:
            conn.close()

    def test_signoff_rejects_unknown_ingestion(self):
        response = self.client.post("/api/audits/signoff", json={
            "ingestion_id": "not-stored", "strategy_version": "1",
            "coach": "Coach", "report_text": "Test report"
        })
        self.assertEqual(response.status_code, 409)

    def test_grid_status_does_not_claim_a_fake_connection(self):
        response = self.client.get("/api/grid/status")
        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.json()["connected"])
        self.assertEqual(response.json()["status"], "awaiting_entitlement_and_feed_schema")

    def test_api_does_not_serve_frontend_sources_builds_or_local_env_files(self):
        for path in (
            "/app/strategy-studio.html",
            "/app/public/strategy-ai.js",
            "/app/.next/server/app/page.js",
            "/app/.env.local",
        ):
            with self.subTest(path=path):
                self.assertEqual(self.client.get(path).status_code, 404)

    def test_root_links_to_next_workflow(self):
        response = self.client.get("/")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["app"], "http://localhost:3000/workflow")

    def test_ai_endpoint_reports_missing_server_configuration(self):
        api.GEMINI_API_KEY = ""
        api.GEMINI_MODEL = ""
        response = self.client.post("/api/ai/strategy", json={
            "mode": "review", "brief": "We play bot side", "plan_summary": "We play bot side"
        })
        self.assertEqual(response.status_code, 503)
        self.assertIn("GEMINI_API_KEY and GEMINI_MODEL", response.json()["detail"])

    def test_health_reports_gemini_configuration(self):
        api.GEMINI_API_KEY = "server-only-test-key"
        api.GEMINI_MODEL = "gemini-2.5-flash"
        response = self.client.get("/api/health")
        self.assertTrue(response.json()["gemini_strategy_ai_configured"])
        self.assertEqual(response.json()["strategy_ai_generation_contract"], api.STRATEGY_AI_GENERATION_CONTRACT)
        self.assertNotIn("anthropic_strategy_ai_configured", response.json())

    def test_ai_endpoint_uses_gemini_for_organize_and_review(self):
        class FakeResponse:
            def __init__(self, value):
                self.payload = json.dumps(value).encode()
            def __enter__(self): return self
            def __exit__(self, *args): return False
            def read(self): return self.payload

        api.GEMINI_API_KEY = "server-only-test-key"
        api.GEMINI_MODEL = "gemini-2.5-flash"
        outputs = [grouped_strategy_ai_output(), {"questions": ["What is the fallback?"]}]
        captured_requests = []

        def fake_urlopen(request, timeout=60):
            captured_requests.append(request)
            output = outputs.pop(0)
            encoded = json.dumps(output)
            return FakeResponse({"candidates": [{
                "content": {"parts": [
                    {"text": "internal thought", "thought": True},
                    {"text": encoded[:len(encoded) // 2]},
                    {"text": encoded[len(encoded) // 2:]},
                ]},
                "finishReason": "STOP",
            }]})

        with patch.object(api, "urlopen", side_effect=fake_urlopen):
            organized = self.client.post("/api/ai/strategy", json={
                "mode": "organize", "brief": "We play for bot", "one_fields": ["Strategic intent", "How we gain and convert advantages"],
                "list_definitions": strategy_ai_schema(), "generate_lists": ["Plays", "Assumptions", "Commitments", "Assignments"],
                "clarifications": [{"question": "Which lane?", "answer": "Bot lane"}],
                "existing_items": [{"id": "old-play", "list": "Plays", "status": "Accepted", "title": "Existing route"}],
            })
            reviewed = self.client.post("/api/ai/strategy", json={
                "mode": "review", "brief": "We play for bot", "plan_summary": "The plan",
            })

        self.assertEqual(organized.status_code, 200, organized.text)
        generated = organized.json()
        self.assertEqual(len(generated["fields"]), 2)
        self.assertEqual(len([item for item in generated["items"] if item["list"] == "Plays"]), 3)
        self.assertEqual(len([item for item in generated["items"] if item["list"] == "Assignments"]), 5)
        self.assertEqual(generated["items"][3]["values"]["Play it supports"], "p-bot")
        self.assertEqual(reviewed.status_code, 200, reviewed.text)
        self.assertEqual(reviewed.json()["questions"], ["What is the fallback?"])
        self.assertEqual(len(captured_requests), 2)
        generation_prompt = json.loads(json.loads(captured_requests[0].data)["contents"][0]["parts"][0]["text"])
        self.assertEqual(generation_prompt["answered_clarifications"][0]["answer"], "Bot lane")
        self.assertEqual(generation_prompt["existing_items_available_for_links"][0]["id"], "old-play")
        self.assertIn("generate_only_these_lists", generation_prompt)
        for request in captured_requests:
            self.assertEqual(request.full_url, "https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash:generateContent")
            self.assertEqual(request.get_header("X-goog-api-key"), "server-only-test-key")
            self.assertNotIn("server-only-test-key", request.full_url)
            body = json.loads(request.data)
            self.assertEqual(body["generationConfig"]["responseMimeType"], "application/json")
            self.assertIn("responseJsonSchema", body["generationConfig"])
            self.assertIn("systemInstruction", body)

        generation_schema = json.loads(captured_requests[0].data)["generationConfig"]["responseJsonSchema"]
        review_schema = json.loads(captured_requests[1].data)["generationConfig"]["responseJsonSchema"]
        self.assertEqual(generation_schema["properties"]["fields"]["items"]["properties"]["name"]["enum"], [
            "Strategic intent", "How we gain and convert advantages",
        ])
        item_schemas = generation_schema["properties"]["items"]["properties"]
        self.assertEqual(list(item_schemas), ["Plays", "Assumptions", "Commitments", "Assignments"])
        play_schema = item_schemas["Plays"]["items"]
        expected_play_fields = {field.split(":", 1)[0].split("@", 1)[0] for field in strategy_ai_schema()[0]["fields"]}
        self.assertEqual(set(play_schema["properties"]["values"]["required"]), expected_play_fields)
        commitment_schema = item_schemas["Commitments"]["items"]
        self.assertEqual(commitment_schema["properties"]["values"]["properties"]["Type"]["enum"], [
            "Outcome", "Process", "Decision", "Tactical behaviour", "Strategic hypothesis",
        ])
        self.assertEqual(review_schema["properties"]["questions"]["items"]["type"], "string")

    def test_ai_endpoint_accepts_scoped_and_empty_generation_schemas(self):
        class FakeResponse:
            def __init__(self, value): self.payload = json.dumps(value).encode()
            def __enter__(self): return self
            def __exit__(self, *args): return False
            def read(self): return self.payload

        api.GEMINI_API_KEY = "server-only-test-key"
        api.GEMINI_MODEL = "gemini-2.5-flash"
        captured_requests = []
        scoped_output = {
            "fields": [{"name": "Strategic intent", "value": "Build bot pressure.", "source": "proposal", "quote": ""}],
            "items": {"Plays": [{"key": "p-bot", "source": "proposal", "quote": "", "values": {
                "Play name": "Establish bot pressure", "Type": "Tempo", "Desired outcome": "Create a safe advantage.",
                "Preconditions": "Confirm lane priority.", "Trigger or timing": "When the lane can move.",
                "Participants": "Jungle, ADC and Support.", "Owner": "Team", "Actions and expected map state": "Coordinate the route.",
                "Risk": "The route can be contested.", "Alternative": "Disengage safely.", "Alternative play": "",
            }}]},
            "questions": [],
        }
        outputs = [scoped_output, {"fields": [], "items": {}, "questions": []}]

        def fake_urlopen(request, timeout=60):
            captured_requests.append(request)
            return FakeResponse({"candidates": [{
                "content": {"parts": [{"text": json.dumps(outputs.pop(0))}]}, "finishReason": "STOP",
            }]})

        with patch.object(api, "urlopen", side_effect=fake_urlopen):
            scoped = self.client.post("/api/ai/strategy", json={
                "mode": "organize", "brief": "Build bot pressure.", "one_fields": ["Strategic intent"],
                "list_definitions": strategy_ai_schema(), "generate_lists": ["Plays"],
            })
            empty = self.client.post("/api/ai/strategy", json={
                "mode": "organize", "brief": "No sections requested.", "one_fields": [],
                "list_definitions": strategy_ai_schema(), "generate_lists": [],
            })

        self.assertEqual(scoped.status_code, 200, scoped.text)
        self.assertEqual(empty.status_code, 200, empty.text)
        scoped_schema = json.loads(captured_requests[0].data)["generationConfig"]["responseJsonSchema"]
        empty_schema = json.loads(captured_requests[1].data)["generationConfig"]["responseJsonSchema"]
        expected_play_fields = {field.split(":", 1)[0].split("@", 1)[0] for field in strategy_ai_schema()[0]["fields"]}
        self.assertEqual(scoped_schema["properties"]["fields"]["items"]["properties"]["name"]["enum"], ["Strategic intent"])
        self.assertEqual(list(scoped_schema["properties"]["items"]["properties"]), ["Plays"])
        self.assertEqual(
            set(scoped_schema["properties"]["items"]["properties"]["Plays"]["items"]["properties"]["values"]["required"]),
            expected_play_fields,
        )
        self.assertEqual(empty_schema["properties"]["fields"]["maxItems"], 0)
        self.assertEqual(empty_schema["properties"]["items"]["properties"], {})

    def test_ai_endpoint_distinguishes_blocked_truncated_and_malformed_outputs(self):
        class FakeResponse:
            def __init__(self, value): self.payload = json.dumps(value).encode()
            def __enter__(self): return self
            def __exit__(self, *args): return False
            def read(self): return self.payload

        api.GEMINI_API_KEY = "server-only-test-key"
        api.GEMINI_MODEL = "gemini-2.5-flash"
        cases = [
            ({"promptFeedback": {"blockReason": "SAFETY"}}, "Gemini blocked the request"),
            ({"candidates": [{"content": {"parts": [{"text": "{}"}]}, "finishReason": "MAX_TOKENS"}], "usageMetadata": {"promptTokenCount": 1}}, "Gemini response was truncated"),
            ({"candidates": [{"content": {"parts": [{"text": "{not json}"}]}, "finishReason": "STOP"}]}, "Gemini returned malformed structured JSON"),
        ]
        for provider_output, expected_detail in cases:
            with self.subTest(expected_detail=expected_detail), patch.object(api, "urlopen", return_value=FakeResponse(provider_output)):
                response = self.client.post("/api/ai/strategy", json={
                    "mode": "review", "brief": "We play for bot", "plan_summary": "The strategy is unchanged.",
                })
            self.assertEqual(response.status_code, 502)
            self.assertIn(expected_detail, response.json()["detail"])
            self.assertNotIn("{not json}", response.json()["detail"])

    def test_ai_endpoint_rejects_incomplete_strategy_and_dangling_relationships(self):
        class FakeResponse:
            def __init__(self, value): self.payload = json.dumps(value).encode()
            def __enter__(self): return self
            def __exit__(self, *args): return False
            def read(self): return self.payload

        api.GEMINI_API_KEY = "server-only-test-key"
        api.GEMINI_MODEL = "gemini-2.5-flash"
        invalid_outputs = []
        incomplete = complete_strategy_ai_output()
        incomplete["items"] = [item for item in incomplete["items"] if not (item["list"] == "Assignments" and item["values"]["Role"] == "Support")]
        invalid_outputs.append(incomplete)
        dangling = complete_strategy_ai_output()
        dangling["items"][3]["values"]["Play it supports"] = "missing-play"
        invalid_outputs.append(dangling)
        unverified_rule = complete_strategy_ai_output()
        next(item for item in unverified_rule["items"] if item["list"] == "Commitments")["values"]["Rule"] = "First Dragon"
        invalid_outputs.append(unverified_rule)
        for output in invalid_outputs:
            with self.subTest(output=output), patch.object(api, "urlopen", return_value=FakeResponse({"candidates": [{
                "content": {"parts": [{"text": json.dumps(output)}]}, "finishReason": "STOP",
            }]})):
                response = self.client.post("/api/ai/strategy", json={
                    "mode": "organize", "brief": "We play for bot", "one_fields": ["Strategic intent", "How we gain and convert advantages"],
                    "list_definitions": strategy_ai_schema(), "generate_lists": ["Plays", "Assumptions", "Commitments", "Assignments"],
                })
                self.assertEqual(response.status_code, 502)
                self.assertIn("no strategy changes were applied", response.json()["detail"])

    def test_ai_endpoint_repairs_relationships_once_and_revalidates_targets(self):
        class FakeResponse:
            def __init__(self, value): self.payload = json.dumps(value).encode()
            def __enter__(self): return self
            def __exit__(self, *args): return False
            def read(self): return self.payload

        api.GEMINI_API_KEY = "server-only-test-key"
        api.GEMINI_MODEL = "gemini-2.5-flash"

        def envelope(value):
            return {"candidates": [{
                "content": {"parts": [{"text": json.dumps(value)}]}, "finishReason": "STOP",
            }]}

        valid_original = complete_strategy_ai_output()
        next(item for item in valid_original["items"] if item["key"] == "a-bot")["values"]["Play it supports"] = ""
        captured_requests = []
        responses = [valid_original, {"repairs": [{
            "item_key": "a-bot", "field_name": "Play it supports", "value": "existing-play",
        }]}]

        def fake_urlopen(request, timeout=60):
            captured_requests.append(request)
            return FakeResponse(envelope(responses.pop(0)))

        payload = {
            "mode": "organize", "brief": "We play for bot", "one_fields": ["Strategic intent", "How we gain and convert advantages"],
            "list_definitions": strategy_ai_schema(), "generate_lists": ["Plays", "Assumptions", "Commitments", "Assignments"],
            "existing_items": [{"id": "existing-play", "list": "Plays", "status": "Accepted", "title": "Bot pressure"}],
        }
        with patch.object(api, "urlopen", side_effect=fake_urlopen):
            response = self.client.post("/api/ai/strategy", json=payload)

        self.assertEqual(response.status_code, 200, response.text)
        assumption = next(item for item in response.json()["items"] if item["key"] == "a-bot")
        self.assertEqual(assumption["values"]["Play it supports"], "existing-play")
        self.assertEqual(len(captured_requests), 2, "one bounded repair request follows the original generation")
        repair_body = json.loads(captured_requests[1].data)
        repair_prompt = json.loads(repair_body["contents"][0]["parts"][0]["text"])
        self.assertEqual(repair_prompt["retained_existing_targets"], [{"id": "existing-play", "list": "Plays", "title": "Bot pressure"}])
        self.assertEqual(repair_body["generationConfig"]["responseJsonSchema"]["properties"]["repairs"]["minItems"], 1)

    def test_ai_endpoint_rejects_wrong_list_dangling_self_and_rejected_repair_targets(self):
        class FakeResponse:
            def __init__(self, value): self.payload = json.dumps(value).encode()
            def __enter__(self): return self
            def __exit__(self, *args): return False
            def read(self): return self.payload

        api.GEMINI_API_KEY = "server-only-test-key"
        api.GEMINI_MODEL = "gemini-2.5-flash"
        cases = [
            ("wrong-list", "c-1", []),
            ("dangling", "missing-play", []),
            ("self-reference", "a-bot", []),
            ("required-empty", "", []),
            ("rejected-existing", "rejected-play", [{"id": "rejected-play", "list": "Plays", "status": "Rejected", "title": "Rejected play"}]),
        ]
        for case_name, bad_value, existing_items in cases:
            with self.subTest(case=case_name):
                generated = complete_strategy_ai_output()
                assumption = next(item for item in generated["items"] if item["key"] == "a-bot")
                assumption["values"]["Play it supports"] = bad_value
                responses = [generated, {"repairs": [{
                    "item_key": "a-bot", "field_name": "Play it supports", "value": bad_value,
                }]}]
                calls = []

                def fake_urlopen(request, timeout=60):
                    calls.append(request)
                    value = responses.pop(0)
                    return FakeResponse({"candidates": [{
                        "content": {"parts": [{"text": json.dumps(value)}]}, "finishReason": "STOP",
                    }]})

                with patch.object(api, "urlopen", side_effect=fake_urlopen):
                    response = self.client.post("/api/ai/strategy", json={
                        "mode": "organize", "brief": "We play for bot", "one_fields": ["Strategic intent", "How we gain and convert advantages"],
                        "list_definitions": strategy_ai_schema(), "generate_lists": ["Plays", "Assumptions", "Commitments", "Assignments"],
                        "existing_items": existing_items,
                    })

                self.assertEqual(response.status_code, 502)
                self.assertIn("one repair attempt", response.json()["detail"])
                self.assertIn("no strategy changes were applied", response.json()["detail"])
                self.assertEqual(len(calls), 2)

    def test_ai_endpoint_rejects_incomplete_relationship_repairs_without_retrying(self):
        class FakeResponse:
            def __init__(self, value): self.payload = json.dumps(value).encode()
            def __enter__(self): return self
            def __exit__(self, *args): return False
            def read(self): return self.payload

        api.GEMINI_API_KEY = "server-only-test-key"
        api.GEMINI_MODEL = "gemini-2.5-flash"
        generated = complete_strategy_ai_output()
        next(item for item in generated["items"] if item["key"] == "a-bot")["values"]["Play it supports"] = "missing-play"
        outputs = [generated, {"repairs": []}]
        calls = []

        def fake_urlopen(request, timeout=60):
            calls.append(request)
            return FakeResponse({"candidates": [{
                "content": {"parts": [{"text": json.dumps(outputs.pop(0))}]}, "finishReason": "STOP",
            }]})

        with patch.object(api, "urlopen", side_effect=fake_urlopen):
            response = self.client.post("/api/ai/strategy", json={
                "mode": "organize", "brief": "We play for bot", "one_fields": ["Strategic intent", "How we gain and convert advantages"],
                "list_definitions": strategy_ai_schema(), "generate_lists": ["Plays", "Assumptions", "Commitments", "Assignments"],
            })
        self.assertEqual(response.status_code, 502)
        self.assertIn("one repair attempt", response.json()["detail"])
        self.assertEqual(len(calls), 2)

    def test_ai_endpoint_rejects_invalid_model_before_request(self):
        api.GEMINI_API_KEY = "server-only-test-key"
        api.GEMINI_MODEL = "../models/attacker"
        with patch.object(api, "urlopen") as mocked:
            response = self.client.post("/api/ai/strategy", json={
                "mode": "review", "brief": "We play bot side", "plan_summary": "We play bot side"
            })
        self.assertEqual(response.status_code, 503)
        mocked.assert_not_called()

    def test_ai_endpoint_does_not_expose_provider_error_body(self):
        api.GEMINI_API_KEY = "server-only-test-key"
        api.GEMINI_MODEL = "gemini-2.5-flash"
        provider_error = HTTPError("https://example.test", 429, "rate limited", {}, None)
        provider_error.read = lambda size=-1: b"request rejected server-only-test-key"
        with patch.object(api, "urlopen", side_effect=provider_error):
            response = self.client.post("/api/ai/strategy", json={
                "mode": "review", "brief": "We play bot side", "plan_summary": "We play bot side"
            })
        self.assertEqual(response.status_code, 502)
        self.assertNotIn("server-only-test-key", response.text)
        with patch.object(api, "urlopen", side_effect=URLError("connection unavailable")):
            response = self.client.post("/api/ai/strategy", json={
                "mode": "review", "brief": "We play bot side", "plan_summary": "We play bot side"
            })
        self.assertEqual(response.status_code, 502)
        self.assertEqual(response.json()["detail"], "Could not reach Gemini API")
        self.assertNotIn("server-only-test-key", response.text)

    def test_ai_endpoint_rejects_malformed_and_blocked_gemini_outputs(self):
        class FakeResponse:
            def __init__(self, value):
                self.payload = json.dumps(value).encode()
            def __enter__(self): return self
            def __exit__(self, *args): return False
            def read(self): return self.payload

        api.GEMINI_API_KEY = "server-only-test-key"
        api.GEMINI_MODEL = "gemini-2.5-flash"
        bad_outputs = [
            {"candidates": [{"content": {"parts": [{"text": "not JSON"}]}, "finishReason": "STOP"}]},
            {"candidates": [{"content": {"parts": [{"text": '{"questions": []}' }]}, "finishReason": "MAX_TOKENS"}]},
            {"promptFeedback": {"blockReason": "SAFETY"}, "candidates": []},
        ]
        for payload in bad_outputs:
            with self.subTest(payload=payload), patch.object(api, "urlopen", return_value=FakeResponse(payload)):
                response = self.client.post("/api/ai/strategy", json={
                    "mode": "review", "brief": "We play bot side", "plan_summary": "We play bot side"
                })
                self.assertEqual(response.status_code, 502)
                self.assertIn("no strategy changes were applied", response.json()["detail"])

    def test_project_dotenv_loads_gemini_settings_without_overriding_environment(self):
        with tempfile.TemporaryDirectory() as directory:
            env_file = Path(directory) / ".env"
            env_file.write_text("GEMINI_API_KEY=file-key\nGEMINI_MODEL=gemini-from-file\n", encoding="utf-8")
            with patch.dict(os.environ, {"GEMINI_API_KEY": "environment-key"}, clear=True):
                api._load_project_env(env_file)
                self.assertEqual(os.environ["GEMINI_API_KEY"], "environment-key")
                self.assertEqual(os.environ["GEMINI_MODEL"], "gemini-from-file")

    def test_project_env_loader_uses_root_env_file(self):
        with patch.object(api, "load_dotenv") as load_dotenv:
            api._load_project_env()
        load_dotenv.assert_called_once_with(api.PROJECT_DIR / ".env")

    def test_champion_catalogue_uses_data_dragon_shape(self):
        class FakeResponse:
            def __init__(self, payload): self.payload = json.dumps(payload).encode()
            def __enter__(self): return self
            def __exit__(self, *args): return False
            def read(self): return self.payload
        calls = {"n": 0}
        def fake_urlopen(request, timeout=25):
            url = request.full_url
            calls["n"] += 1
            if "versions.json" in url:
                return FakeResponse(["16.24.1"])
            return FakeResponse({"data": {"Aatrox": {"id": "Aatrox", "key": "266", "name": "Aatrox", "title": "the Darkin Blade", "tags": ["Fighter"], "image": {"full": "Aatrox.png"}}}})
        original = api.urlopen
        api.urlopen = fake_urlopen
        api.CHAMPION_CACHE.clear()
        try:
            response = self.client.get("/api/game-data/champions?language=en_US")
        finally:
            api.urlopen = original
            api.CHAMPION_CACHE.clear()
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["version"], "16.24.1")
        self.assertEqual(response.json()["champions"][0]["name"], "Aatrox")
        self.assertIn("Aatrox.png", response.json()["champions"][0]["imageUrl"])


if __name__ == "__main__":
    unittest.main()
