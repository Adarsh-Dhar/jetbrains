"""PLAN//PROOF ingestion API.

Riot Match-V5 is supported as an authenticated public-match ingestion adapter.
It is not a substitute for GRID professional-team scrim telemetry. GRID credentials
and entitlement-specific schemas must be supplied/confirmed before enabling that adapter.
"""
from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import re
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Literal
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from fastapi import FastAPI, HTTPException
from fastapi.staticfiles import StaticFiles
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field
try:
    from dotenv import load_dotenv
except ImportError:
    load_dotenv = None

from .normalizer import normalize_riot_match
from .evaluator import evaluate_route, detect_grouping

BASE_DIR = Path(__file__).resolve().parent
PROJECT_DIR = BASE_DIR.parent


def _load_project_env(env_path: Path | None = None) -> None:
    if load_dotenv is not None:
        load_dotenv(env_path or PROJECT_DIR / ".env")


_load_project_env()

DB_PATH = Path(os.getenv("PLANPROOF_DB", BASE_DIR / "planproof.sqlite3"))
RIOT_API_KEY = os.getenv("RIOT_API_KEY", "").strip()
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "").strip()
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "").strip()
FRONTEND_DIR = PROJECT_DIR / "frontend"
CHAMPION_CACHE: dict[str, Any] = {}
RIOT_HOSTS = {
    "americas": "https://americas.api.riotgames.com",
    "asia": "https://asia.api.riotgames.com",
    "europe": "https://europe.api.riotgames.com",
    "sea": "https://sea.api.riotgames.com",
}

app = FastAPI(title="PLAN//PROOF API", version="0.1.0",
              description="Match ingestion and strategy execution evidence API")
app.add_middleware(
    CORSMiddleware,
    allow_origins=os.getenv("CORS_ORIGINS", "http://localhost:8000,http://127.0.0.1:8000,http://localhost:5500,http://127.0.0.1:5500").split(","),
    allow_credentials=False,
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["Content-Type"],
)


def db() -> sqlite3.Connection:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("""CREATE TABLE IF NOT EXISTS ingestions (
        id TEXT PRIMARY KEY, match_id TEXT NOT NULL, provider TEXT NOT NULL,
        fetched_at TEXT NOT NULL, source_hash TEXT NOT NULL, our_side TEXT NOT NULL,
        payload_json TEXT NOT NULL, normalized_json TEXT NOT NULL
    )""")
    conn.execute("""CREATE TABLE IF NOT EXISTS audit_signoffs (
        id TEXT PRIMARY KEY, ingestion_id TEXT NOT NULL, strategy_version TEXT NOT NULL,
        coach TEXT NOT NULL, signed_at TEXT NOT NULL, report_text TEXT NOT NULL,
        FOREIGN KEY(ingestion_id) REFERENCES ingestions(id)
    )""")
    conn.commit()
    return conn


class RiotImportRequest(BaseModel):
    match_id: str = Field(min_length=3, max_length=128, pattern=r"^[A-Za-z0-9_-]{3,128}$")
    region: Literal["americas", "asia", "europe", "sea"]
    our_side: Literal["Blue", "Red"] = "Blue"


class AuditSignoffRequest(BaseModel):
    ingestion_id: str
    strategy_version: str
    coach: str = Field(min_length=1, max_length=200)
    report_text: str = Field(min_length=1, max_length=200_000)


class StrategyAIRequest(BaseModel):
    mode: Literal["organize", "review"]
    brief: str = Field(min_length=1, max_length=30_000)
    plan_summary: str = Field(default="", max_length=50_000)
    one_fields: list[str] = Field(default_factory=list, max_length=100)
    list_definitions: list[dict[str, Any]] = Field(default_factory=list, max_length=50)


class RouteRequest(BaseModel):
    positions: list[dict[str, Any]]
    route: list[str]
    from_minute: float = Field(ge=0)
    to_minute: float = Field(gt=0)
    team: Literal["us", "them"] = "us"
    role: str = "Jungle"


class GroupRequest(BaseModel):
    positions: list[dict[str, Any]]
    from_minute: float = Field(ge=0)
    to_minute: float = Field(gt=0)
    team: Literal["us", "them"] = "us"
    min_players: int = Field(default=3, ge=2, le=5)


def _riot_get(url: str) -> dict[str, Any]:
    if not RIOT_API_KEY:
        raise HTTPException(status_code=503, detail="RIOT_API_KEY is not configured on the server")
    req = Request(url, headers={"X-Riot-Token": RIOT_API_KEY, "Accept": "application/json"})
    try:
        with urlopen(req, timeout=25) as response:
            raw = response.read(50 * 1024 * 1024 + 1)
        if len(raw) > 50 * 1024 * 1024:
            raise HTTPException(status_code=502, detail="Riot response exceeded the 50 MiB safety limit")
    except HTTPError as exc:
        body = exc.read(500).decode("utf-8", "replace")
        status = 429 if exc.code == 429 else (502 if exc.code >= 500 else 400)
        raise HTTPException(status_code=status, detail=f"Riot API returned HTTP {exc.code}: {body}") from exc
    except (URLError, TimeoutError) as exc:
        raise HTTPException(status_code=502, detail=f"Could not reach Riot API: {exc}") from exc
    try:
        return json.loads(raw)
    except json.JSONDecodeError as exc:
        raise HTTPException(status_code=502, detail="Riot API returned invalid JSON") from exc


@app.get("/api/health")
def health() -> dict[str, Any]:
    return {
        "status": "ok",
        "riot_match_v5_configured": bool(RIOT_API_KEY),
        "riot_match_v5_scope": "public completed matches; not private professional scrim telemetry",
        "gemini_strategy_ai_configured": bool(GEMINI_API_KEY and GEMINI_MODEL),
        "grid_professional_feed": "not_connected — professional team entitlement and schema required",
        "database": str(DB_PATH.name),
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }


@app.post("/api/riot/import")
def import_riot_match(request: RiotImportRequest) -> dict[str, Any]:
    """Fetch match details + timeline directly from Riot Match-V5.

    The API key stays server-side. This authenticates the fetch source, not a claim
    that this public match feed contains high-frequency professional scrim telemetry.
    """
    host = RIOT_HOSTS[request.region]
    match_url = f"{host}/lol/match/v5/matches/{request.match_id}"
    timeline_url = f"{host}/lol/match/v5/matches/{request.match_id}/timeline"
    match = _riot_get(match_url)
    timeline = _riot_get(timeline_url)
    if not isinstance(match, dict) or not isinstance(timeline, dict):
        raise HTTPException(status_code=502, detail="Riot returned an unexpected match/timeline structure")
    details_match_id = (match.get("metadata") or {}).get("matchId")
    timeline_match_id = (timeline.get("metadata") or {}).get("matchId")
    if details_match_id and details_match_id != request.match_id:
        raise HTTPException(status_code=502, detail="Riot match-details response ID did not match the requested match ID")
    if timeline_match_id and timeline_match_id != request.match_id:
        raise HTTPException(status_code=502, detail="Riot timeline response ID did not match the requested match ID")
    try:
        normalized = normalize_riot_match(match, timeline, request.our_side)
    except (TypeError, ValueError, KeyError) as exc:
        raise HTTPException(status_code=502, detail=f"Riot match data could not be normalized: {exc}") from exc
    raw_payload = {"match": match, "timeline": timeline}
    serialized = json.dumps(raw_payload, separators=(",", ":"), sort_keys=True)
    source_hash = hashlib.sha256(serialized.encode("utf-8")).hexdigest()
    ingestion_id = str(uuid.uuid4())
    fetched_at = datetime.now(timezone.utc).isoformat()
    normalized["provenance"] = {
        "provider": "Riot Games Match-V5 API",
        "kind": "provider_api_fetch",
        "authenticated": True,
        "ingestionId": ingestion_id,
        "fetchedAt": fetched_at,
        "sha256": source_hash,
        "matchEndpoint": match_url,
        "timelineEndpoint": timeline_url,
        "limitations": [
            "This is an authenticated fetch from Riot's public Match-V5 API.",
            "It is not GRID professional-team private scrim data.",
            "Timeline position snapshots are sparse and cannot prove continuous movement."
        ],
    }
    normalized["sourceAuthenticated"] = True
    normalized["complete"] = bool(normalized["coverage"]["timelineReachesEnd"] and not normalized["issues"])
    conn = db()
    try:
        conn.execute("INSERT INTO ingestions VALUES (?,?,?,?,?,?,?,?)", (
            ingestion_id, normalized["matchId"], "riot-match-v5", fetched_at,
            source_hash, request.our_side, serialized,
            json.dumps(normalized, separators=(",", ":")),
        ))
        conn.commit()
    finally:
        conn.close()
    return normalized


@app.get("/api/ingestions/{ingestion_id}")
def get_ingestion(ingestion_id: str) -> dict[str, Any]:
    conn = db()
    try:
        row = conn.execute("SELECT normalized_json FROM ingestions WHERE id=?", (ingestion_id,)).fetchone()
    finally:
        conn.close()
    if not row:
        raise HTTPException(status_code=404, detail="Ingestion record not found")
    return json.loads(row["normalized_json"])


@app.post("/api/analysis/jungle-route")
def analyze_route(request: RouteRequest) -> dict[str, Any]:
    if request.to_minute <= request.from_minute:
        raise HTTPException(status_code=422, detail="to_minute must be greater than from_minute")
    return evaluate_route(request.positions, request.route, request.from_minute,
                          request.to_minute, request.team, request.role)


@app.post("/api/analysis/grouping")
def analyze_grouping(request: GroupRequest) -> dict[str, Any]:
    if request.to_minute <= request.from_minute:
        raise HTTPException(status_code=422, detail="to_minute must be greater than from_minute")
    return {"clusters": detect_grouping(request.positions, request.from_minute,
                                          request.to_minute, request.team,
                                          request.min_players)}


@app.post("/api/audits/signoff")
def signoff_audit(request: AuditSignoffRequest) -> dict[str, Any]:
    conn = db()
    try:
        exists = conn.execute("SELECT id FROM ingestions WHERE id=?", (request.ingestion_id,)).fetchone()
        if not exists:
            raise HTTPException(status_code=409, detail="Cannot sign off: ingestion is not present in the server-side provenance store")
        signoff_id = str(uuid.uuid4())
        signed_at = datetime.now(timezone.utc).isoformat()
        conn.execute("INSERT INTO audit_signoffs VALUES (?,?,?,?,?,?)", (
            signoff_id, request.ingestion_id, request.strategy_version,
            request.coach, signed_at, request.report_text,
        ))
        conn.commit()
    finally:
        conn.close()
    return {"signoff_id": signoff_id, "signed_at": signed_at, "coach": request.coach,
            "ingestion_id": request.ingestion_id, "server_persisted": True}


@app.get("/api/game-data/champions")
def get_champions(language: str = "en_US", version: str | None = None) -> dict[str, Any]:
    """Return the Riot Data Dragon champion catalogue for the requested patch."""
    import re as _re
    if not _re.fullmatch(r"[a-z]{2}_[A-Z]{2}", language):
        raise HTTPException(status_code=422, detail="Invalid Data Dragon language code")
    cache_key = f"{language}:{version or 'latest'}"
    if cache_key in CHAMPION_CACHE:
        return CHAMPION_CACHE[cache_key]
    def get_json(url: str) -> dict[str, Any] | list[Any]:
        try:
            with urlopen(Request(url, headers={"Accept": "application/json"}), timeout=25) as response:
                return json.loads(response.read())
        except (HTTPError, URLError, TimeoutError, json.JSONDecodeError) as exc:
            raise HTTPException(status_code=502, detail=f"Data Dragon request failed: {exc}") from exc
    if version:
        selected_version = version
    else:
        versions = get_json("https://ddragon.leagueoflegends.com/api/versions.json")
        if not isinstance(versions, list) or not versions:
            raise HTTPException(status_code=502, detail="Data Dragon did not return a version list")
        selected_version = str(versions[0])
    if not _re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", selected_version):
        raise HTTPException(status_code=422, detail="Version must look like 16.1.1")
    url = f"https://ddragon.leagueoflegends.com/cdn/{selected_version}/data/{language}/champion.json"
    payload = get_json(url)
    data = payload.get("data") if isinstance(payload, dict) else None
    if not isinstance(data, dict):
        raise HTTPException(status_code=502, detail="Data Dragon champion catalogue has an unexpected shape")
    champions = []
    for champion in data.values():
        image_file = (champion.get("image") or {}).get("full")
        champions.append({
            "id": champion.get("id"), "key": champion.get("key"), "name": champion.get("name"),
            "title": champion.get("title"), "tags": champion.get("tags") or [],
            "image": image_file,
            "imageUrl": f"https://ddragon.leagueoflegends.com/cdn/{selected_version}/img/champion/{image_file}" if image_file else None,
        })
    result = {"version": selected_version, "language": language, "champions": sorted(champions, key=lambda x: (x["name"] or "").casefold()), "source": "Riot Data Dragon"}
    CHAMPION_CACHE[cache_key] = result
    return result


@app.get("/api/grid/status")
def grid_status() -> dict[str, Any]:
    return {
        "connected": False,
        "status": "awaiting_entitlement_and_feed_schema",
        "message": "No GRID endpoint is guessed or simulated. Obtain professional-team Data Portal access and the exact permitted Series Events / State / File Download schemas before enabling a direct connector.",
        "team_contact": "portal@grid.gg",
        "commercial_product_contact": "sales@grid.gg",
        "required_confirmation": [
            "Private scrim access for the named team",
            "Raw event and state feed availability",
            "Player position fields and sampling frequency",
            "Historical retention and API/file-download rights",
            "Permitted use in PLAN//PROOF and any downstream commercial product",
        ],
    }


def _gemini_json(prompt: str, system: str) -> dict[str, Any]:
    if not GEMINI_API_KEY or not GEMINI_MODEL:
        raise HTTPException(status_code=503, detail="GEMINI_API_KEY and GEMINI_MODEL must be configured in the backend .env")
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}", GEMINI_MODEL):
        raise HTTPException(status_code=503, detail="GEMINI_MODEL must be a valid Gemini model identifier")
    payload = json.dumps({
        "systemInstruction": {"parts": [{"text": system}]},
        "contents": [{"role": "user", "parts": [{"text": prompt}]}],
        "generationConfig": {
            "maxOutputTokens": 5000,
            "responseMimeType": "application/json",
        },
    }).encode("utf-8")
    req = Request(f"https://generativelanguage.googleapis.com/v1beta/models/{GEMINI_MODEL}:generateContent", data=payload, method="POST", headers={
        "X-goog-api-key": GEMINI_API_KEY,
        "content-type": "application/json",
        "accept": "application/json",
    })
    try:
        with urlopen(req, timeout=60) as response:
            raw = response.read()
    except HTTPError as exc:
        raise HTTPException(status_code=502, detail=f"Gemini API returned HTTP {exc.code}") from exc
    except (URLError, TimeoutError) as exc:
        raise HTTPException(status_code=502, detail="Could not reach Gemini API") from exc
    try:
        envelope = json.loads(raw)
        if not isinstance(envelope, dict) or (envelope.get("promptFeedback") or {}).get("blockReason"):
            raise ValueError("Gemini blocked the prompt")
        candidates = envelope.get("candidates")
        if not isinstance(candidates, list) or not candidates or not isinstance(candidates[0], dict):
            raise ValueError("Gemini returned no candidate")
        candidate = candidates[0]
        if candidate.get("finishReason") != "STOP":
            raise ValueError("Gemini response was blocked or incomplete")
        parts = (candidate.get("content") or {}).get("parts")
        if not isinstance(parts, list):
            raise ValueError("Gemini returned no response parts")
        text_content = "".join(
            part.get("text", "") for part in parts
            if isinstance(part, dict) and not part.get("thought") and isinstance(part.get("text"), str)
        )
        cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", text_content.strip(), flags=re.IGNORECASE)
        parsed = json.loads(cleaned)
        if not isinstance(parsed, dict):
            raise ValueError("AI response must be a JSON object")
        return parsed
    except (json.JSONDecodeError, ValueError, TypeError, AttributeError) as exc:
        raise HTTPException(status_code=502, detail="AI returned invalid structured JSON; no strategy changes were applied") from exc


@app.post("/api/ai/strategy")
def organize_strategy(request: StrategyAIRequest) -> dict[str, Any]:
    if request.mode == "review":
        system = "You are a cautious League of Legends coaching-plan reviewer. Identify contradictions, unsupported assumptions, missing definitions, unresolved dependencies, and decision branches without fallbacks. Do not resolve these issues and do not invent tactical recommendations. Return only a JSON object with key questions containing an array of at most 8 concise strings."
        prompt = request.plan_summary or request.brief
    else:
        system = (
            "You organize professional League of Legends coaching instructions. Use only the coach's stated intent; never invent opponent tendencies, champion matchups, game facts, or tactical actions. "
            "Keep assumptions, strategic intent, tactical plays, decision policies, assignments, and measurable commitments distinct. "
            "Only return fields from the supplied allowlists. A quote must be an exact substring from the coach brief. Omit unknown fields. Put ambiguity into questions. "
            "Do not mark items accepted. Return strict JSON with keys fields, items, questions."
        )
        prompt = json.dumps({
            "brief": request.brief,
            "existing_plan": request.plan_summary,
            "allowed_single_fields": request.one_fields,
            "allowed_lists": request.list_definitions,
            "required_output_shape": {
                "fields": [{"name": "allowed field name", "value": "string", "quote": "exact quote from brief"}],
                "items": [{"list": "allowed list name", "quote": "exact quote from brief", "values": {"field name": "value"}}],
                "questions": ["clarifying question"],
            },
        }, ensure_ascii=False)
    result = _gemini_json(prompt, system)
    if request.mode == "review":
        questions = result.get("questions", [])
        if not isinstance(questions, list):
            raise HTTPException(status_code=502, detail="AI review response has invalid questions format")
        return {"questions": [str(q)[:500] for q in questions[:8]]}
    if not isinstance(result.get("fields", []), list) or not isinstance(result.get("items", []), list) or not isinstance(result.get("questions", []), list):
        raise HTTPException(status_code=502, detail="AI strategy response is missing required structured arrays")
    allowed_fields = set(request.one_fields)
    allowed_lists = {str(x.get("name")) for x in request.list_definitions if x.get("name")}
    clean_fields = [x for x in result.get("fields", []) if isinstance(x, dict) and x.get("name") in allowed_fields][:100]
    clean_items = [x for x in result.get("items", []) if isinstance(x, dict) and x.get("list") in allowed_lists][:100]
    return {"fields": clean_fields, "items": clean_items, "questions": [str(q)[:500] for q in result.get("questions", [])[:20]]}


@app.get("/")
def root() -> dict[str, str]:
    return {"name": "PLAN//PROOF API", "app": "/app/strategy-studio.html", "docs": "/docs", "health": "/api/health"}


if FRONTEND_DIR.exists():
    app.mount("/app", StaticFiles(directory=FRONTEND_DIR, html=True), name="frontend")
