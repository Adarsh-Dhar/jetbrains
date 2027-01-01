import json
import os
import tempfile
import unittest
from pathlib import Path
from urllib.error import HTTPError, URLError
from unittest.mock import patch
from fastapi.testclient import TestClient

from backend import app as api
from test_normalizer import fixture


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
        self.client = TestClient(api.app)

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

    def test_static_strategy_app_is_served(self):
        response = self.client.get("/app/strategy-studio.html")
        self.assertEqual(response.status_code, 200)
        self.assertIn("PLAN//PROOF", response.text)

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
        outputs = [
            {"fields": [{"name": "Strategic intent", "value": "Play for bot", "quote": "play for bot"}], "items": [], "questions": []},
            {"questions": ["What is the fallback?"]},
        ]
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
                "mode": "organize", "brief": "We play for bot", "one_fields": ["Strategic intent"],
                "list_definitions": [{"name": "Plays", "fields": []}],
            })
            reviewed = self.client.post("/api/ai/strategy", json={
                "mode": "review", "brief": "We play for bot", "plan_summary": "The plan",
            })

        self.assertEqual(organized.status_code, 200, organized.text)
        self.assertEqual(organized.json()["fields"][0]["value"], "Play for bot")
        self.assertEqual(reviewed.status_code, 200, reviewed.text)
        self.assertEqual(reviewed.json()["questions"], ["What is the fallback?"])
        self.assertEqual(len(captured_requests), 2)
        for request in captured_requests:
            self.assertEqual(request.full_url, "https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash:generateContent")
            self.assertEqual(request.get_header("X-goog-api-key"), "server-only-test-key")
            self.assertNotIn("server-only-test-key", request.full_url)
            body = json.loads(request.data)
            self.assertEqual(body["generationConfig"]["responseMimeType"], "application/json")
            self.assertIn("systemInstruction", body)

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
