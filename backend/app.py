"""PLAN//PROOF ingestion API.

Riot Match-V5 is supported as an authenticated public-match ingestion adapter.
It is not a substitute for GRID professional-team scrim telemetry. GRID credentials
and entitlement-specific schemas must be supplied/confirmed before enabling that adapter.
"""
from __future__ import annotations

import errno
import hashlib
import http.client
import json
import logging
import os
import re
import socket
import ssl
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Literal
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from fastapi import FastAPI, HTTPException, Request as FastAPIRequest
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
try:
    from dotenv import load_dotenv
except ImportError:
    load_dotenv = None

from .normalizer import normalize_riot_match
from .evaluator import evaluate_route, detect_grouping
from . import database

BASE_DIR = Path(__file__).resolve().parent
PROJECT_DIR = BASE_DIR.parent


def _load_project_env(env_path: Path | None = None) -> None:
    if load_dotenv is not None:
        load_dotenv(env_path or PROJECT_DIR / ".env")


_load_project_env()

from .auth import SESSION_COOKIE, _require_same_origin, _user_for_session, router as auth_router

DB_PATH = Path(os.getenv("PLANPROOF_DB", BASE_DIR / "planproof.sqlite3"))
RIOT_API_KEY = os.getenv("RIOT_API_KEY", "").strip()
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "").strip()
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "").strip()
STRATEGY_AI_GENERATION_CONTRACT = "strategy-ai-v1"
CHAMPION_CACHE: dict[str, Any] = {}
RIOT_HOSTS = {
    "americas": "https://americas.api.riotgames.com",
    "asia": "https://asia.api.riotgames.com",
    "europe": "https://europe.api.riotgames.com",
    "sea": "https://sea.api.riotgames.com",
}
RIOT_MAX_ATTEMPTS = 3
RIOT_RETRY_BASE_SECONDS = 0.25
RIOT_USER_AGENT = "PLAN-PROOF/0.1 (Riot Match-V5 development client)"

app = FastAPI(title="PLAN//PROOF API", version="0.1.0",
              description="Match ingestion and strategy execution evidence API")
logger = logging.getLogger(__name__)
app.add_middleware(
    CORSMiddleware,
    allow_origins=os.getenv("CORS_ORIGINS", "http://localhost:3000,http://127.0.0.1:3000,http://localhost:8000,http://127.0.0.1:8000,http://localhost:5500,http://127.0.0.1:5500").split(","),
    allow_credentials=True,
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["Content-Type"],
)
app.include_router(auth_router)


@app.middleware("http")
async def require_google_session(request: FastAPIRequest, call_next):
    path = request.url.path
    if (
        not path.startswith("/api/")
        or path == "/api/health"
        or path == "/api/auth"
        or path.startswith("/api/auth/")
        or request.method == "OPTIONS"
    ):
        return await call_next(request)

    try:
        user = _user_for_session(request.cookies.get(SESSION_COOKIE))
    except Exception:
        return JSONResponse(
            status_code=503,
            content={"detail": "Sign-in could not be verified right now. Retry shortly."},
        )
    if not user:
        return JSONResponse(
            status_code=401,
            content={"detail": "Sign in with Google to use the PLAN//PROOF workspace."},
        )
    if request.method in {"POST", "PUT", "PATCH", "DELETE"}:
        try:
            _require_same_origin(request)
        except HTTPException as error:
            return JSONResponse(status_code=error.status_code, content={"detail": error.detail})
    return await call_next(request)


def db():
    return database.connect(DB_PATH)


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
    generate_lists: list[str] | None = Field(default=None, max_length=50)
    clarifications: list[dict[str, str]] = Field(default_factory=list, max_length=100)
    existing_items: list[dict[str, Any]] = Field(default_factory=list, max_length=500)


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


def _riot_retryable_network_error(error: BaseException) -> bool:
    reason = error.reason if isinstance(error, URLError) else error
    if isinstance(reason, ssl.SSLError):
        return False
    if isinstance(reason, (TimeoutError, ConnectionResetError, ConnectionAbortedError,
                           ConnectionRefusedError, http.client.RemoteDisconnected,
                           http.client.IncompleteRead)):
        return True
    retryable_errnos = {
        errno.ECONNRESET, errno.ECONNABORTED, errno.ECONNREFUSED,
        errno.ETIMEDOUT, errno.EPIPE, errno.EHOSTUNREACH, errno.ENETUNREACH,
    }
    return isinstance(reason, OSError) and reason.errno in retryable_errnos


def _riot_network_error_detail(error: BaseException) -> str:
    reason = error.reason if isinstance(error, URLError) else error
    if isinstance(reason, ssl.SSLError):
        return "TLS certificate verification failed while connecting to Riot API. Check the system certificate store and clock; certificate verification remains enabled."
    if isinstance(reason, (TimeoutError, socket.timeout)) or getattr(reason, "errno", None) == errno.ETIMEDOUT:
        return f"Riot API request timed out after {RIOT_MAX_ATTEMPTS} attempts. Check outbound network access to Riot Match-V5 and try again."
    if isinstance(reason, (ConnectionResetError, ConnectionAbortedError)) or getattr(reason, "errno", None) in {
        errno.ECONNRESET, errno.ECONNABORTED,
    }:
        return f"Riot API connection reset after {RIOT_MAX_ATTEMPTS} attempts. Check outbound network access, firewall, or proxy settings for Riot Match-V5."
    if _riot_retryable_network_error(error):
        return f"Riot API connection failed after {RIOT_MAX_ATTEMPTS} attempts. Check outbound network access to Riot Match-V5 and try again."
    return "Could not connect to Riot API. Check outbound network access to Riot Match-V5."


def _riot_get(url: str) -> dict[str, Any]:
    if not RIOT_API_KEY:
        raise HTTPException(status_code=503, detail="RIOT_API_KEY is not configured on the server")
    req = Request(url, headers={
        "X-Riot-Token": RIOT_API_KEY,
        "Accept": "application/json",
        "User-Agent": RIOT_USER_AGENT,
    })
    raw = None
    for attempt in range(1, RIOT_MAX_ATTEMPTS + 1):
        try:
            with urlopen(req, timeout=25) as response:
                raw = response.read(50 * 1024 * 1024 + 1)
            if len(raw) > 50 * 1024 * 1024:
                raise HTTPException(status_code=502, detail="Riot response exceeded the 50 MiB safety limit")
            break
        except HTTPError as exc:
            if exc.code in (401, 403):
                try:
                    error_body = exc.read(4096).lower()
                except OSError:
                    error_body = b""
                finally:
                    exc.close()
                if re.search(rb"(?:error code:\s*|error\s+)1010\b", error_body):
                    raise HTTPException(
                        status_code=502,
                        detail="Riot's Cloudflare security blocked the backend client (error 1010). This is separate from API-key validation; check outbound network or proxy filtering and retry from an allowed network.",
                    ) from exc
                if exc.code == 401:
                    raise HTTPException(status_code=502, detail="Riot rejected the server API key (HTTP 401). Verify that RIOT_API_KEY is current and correctly configured.") from exc
                raise HTTPException(
                    status_code=502,
                    detail="Riot refused the request (HTTP 403). Check that the key is active and allowed to access Match-V5; this status alone does not distinguish credential, product-access, or Riot security filtering.",
                ) from exc
            exc.close()
            if 500 <= exc.code < 600 and attempt < RIOT_MAX_ATTEMPTS:
                time.sleep(RIOT_RETRY_BASE_SECONDS * (2 ** (attempt - 1)))
                continue
            if exc.code == 404:
                raise HTTPException(status_code=404, detail="Riot could not find this match in the selected routing region. Verify the match ID and region.") from exc
            if exc.code == 429:
                raise HTTPException(status_code=429, detail="Riot rate limit reached. Wait before retrying the import.") from exc
            if 500 <= exc.code < 600:
                raise HTTPException(status_code=502, detail=f"Riot API is temporarily unavailable (HTTP {exc.code}) after {RIOT_MAX_ATTEMPTS} attempts. Try again shortly.") from exc
            raise HTTPException(status_code=400, detail=f"Riot API rejected the request (HTTP {exc.code}). Verify the match ID and routing region.") from exc
        except (URLError, TimeoutError, OSError, http.client.IncompleteRead) as exc:
            if _riot_retryable_network_error(exc) and attempt < RIOT_MAX_ATTEMPTS:
                time.sleep(RIOT_RETRY_BASE_SECONDS * (2 ** (attempt - 1)))
                continue
            raise HTTPException(status_code=502, detail=_riot_network_error_detail(exc)) from exc
    try:
        return json.loads(raw)
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise HTTPException(status_code=502, detail="Riot API returned invalid JSON") from exc


@app.get("/api/health")
def health() -> dict[str, Any]:
    return {
        "status": "ok",
        "riot_match_v5_configured": bool(RIOT_API_KEY),
        "riot_match_v5_scope": "public completed matches; not private professional scrim telemetry",
        "gemini_strategy_ai_configured": bool(GEMINI_API_KEY and GEMINI_MODEL),
        "strategy_ai_generation_contract": STRATEGY_AI_GENERATION_CONTRACT,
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
    reference = uuid.uuid4().hex[:12]
    stage = "building Riot Match-V5 request"
    try:
        host = RIOT_HOSTS[request.region]
        match_url = f"{host}/lol/match/v5/matches/{request.match_id}"
        timeline_url = f"{host}/lol/match/v5/matches/{request.match_id}/timeline"
        stage = "fetching Riot match details"
        match = _riot_get(match_url)
        stage = "fetching Riot match timeline"
        timeline = _riot_get(timeline_url)

        stage = "validating Riot response structure"
        if not isinstance(match, dict) or not isinstance(timeline, dict):
            raise HTTPException(status_code=502, detail="Riot returned an unexpected match/timeline structure")
        match_metadata = match.get("metadata")
        timeline_metadata = timeline.get("metadata")
        if not isinstance(match_metadata, dict) or not isinstance(timeline_metadata, dict):
            raise HTTPException(status_code=502, detail="Riot returned unexpected match/timeline metadata")
        details_match_id = match_metadata.get("matchId")
        timeline_match_id = timeline_metadata.get("matchId")
        if details_match_id and details_match_id != request.match_id:
            raise HTTPException(status_code=502, detail="Riot match-details response ID did not match the requested match ID")
        if timeline_match_id and timeline_match_id != request.match_id:
            raise HTTPException(status_code=502, detail="Riot timeline response ID did not match the requested match ID")

        stage = "normalizing Riot match data"
        try:
            normalized = normalize_riot_match(match, timeline, request.our_side)
        except Exception as exc:
            raise HTTPException(
                status_code=502,
                detail="Riot match data could not be normalized; verify the match and timeline response structure.",
            ) from exc

        stage = "serializing Riot match data"
        try:
            raw_payload = {"match": match, "timeline": timeline}
            serialized = json.dumps(raw_payload, separators=(",", ":"), sort_keys=True)
            source_hash = hashlib.sha256(serialized.encode("utf-8")).hexdigest()
        except (TypeError, ValueError, UnicodeEncodeError) as exc:
            raise HTTPException(status_code=502, detail="Riot match data could not be safely serialized") from exc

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

        stage = "persisting imported Riot match"
        conn = db()
        try:
            conn.execute("INSERT INTO ingestions VALUES (?,?,?,?,?,?,?,?)", (
                ingestion_id, normalized["matchId"], "riot-match-v5", fetched_at,
                source_hash, request.our_side, serialized,
                json.dumps(normalized, separators=(",", ":")),
            ))
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()
        return normalized
    except HTTPException:
        raise
    except Exception as exc:
        logger.error("Riot import failed reference=%s stage=%s error_type=%s", reference, stage, type(exc).__name__)
        if stage == "persisting imported Riot match":
            detail = f"Riot match could not be stored. Backend diagnostic reference: {reference}"
        else:
            detail = f"Riot import failed during {stage}. Backend diagnostic reference: {reference}"
        raise HTTPException(status_code=500, detail=detail) from exc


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


def _gemini_json(prompt: str, system: str, response_schema: dict[str, Any]) -> dict[str, Any]:
    if not GEMINI_API_KEY or not GEMINI_MODEL:
        raise HTTPException(status_code=503, detail="GEMINI_API_KEY and GEMINI_MODEL must be configured in the backend .env")
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}", GEMINI_MODEL):
        raise HTTPException(status_code=503, detail="GEMINI_MODEL must be a valid Gemini model identifier")
    payload = json.dumps({
        "systemInstruction": {"parts": [{"text": system}]},
        "contents": [{"role": "user", "parts": [{"text": prompt}]}],
        "generationConfig": {
            "maxOutputTokens": 16000,
            "responseMimeType": "application/json",
            "responseJsonSchema": response_schema,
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
    except (json.JSONDecodeError, UnicodeDecodeError, TypeError) as exc:
        raise HTTPException(status_code=502, detail="Gemini returned an invalid provider response; no strategy changes were applied") from exc
    if not isinstance(envelope, dict):
        raise HTTPException(status_code=502, detail="Gemini returned an invalid provider response; no strategy changes were applied")
    if (envelope.get("promptFeedback") or {}).get("blockReason"):
        raise HTTPException(status_code=502, detail="Gemini blocked the request; no strategy changes were applied")
    candidates = envelope.get("candidates")
    if not isinstance(candidates, list) or not candidates or not isinstance(candidates[0], dict):
        raise HTTPException(status_code=502, detail="Gemini returned no usable candidate; no strategy changes were applied")
    candidate = candidates[0]
    finish_reason = candidate.get("finishReason")
    if finish_reason == "MAX_TOKENS":
        raise HTTPException(status_code=502, detail="Gemini response was truncated at its output limit; no strategy changes were applied")
    if finish_reason != "STOP":
        if finish_reason in {"SAFETY", "BLOCKLIST", "PROHIBITED_CONTENT", "SPII", "IMAGE_SAFETY"}:
            detail = "Gemini blocked the response; no strategy changes were applied"
        else:
            detail = "Gemini did not complete the response; no strategy changes were applied"
        raise HTTPException(status_code=502, detail=detail)
    parts = (candidate.get("content") or {}).get("parts")
    if not isinstance(parts, list):
        raise HTTPException(status_code=502, detail="Gemini returned no structured response content; no strategy changes were applied")
    text_content = "".join(
        part.get("text", "") for part in parts
        if isinstance(part, dict) and not part.get("thought") and isinstance(part.get("text"), str)
    )
    cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", text_content.strip(), flags=re.IGNORECASE)
    try:
        parsed = json.loads(cleaned)
    except json.JSONDecodeError as exc:
        raise HTTPException(status_code=502, detail="Gemini returned malformed structured JSON; no strategy changes were applied") from exc
    if not isinstance(parsed, dict):
        raise HTTPException(status_code=502, detail="Gemini returned a non-object structured response; no strategy changes were applied")
    return parsed


def _prepare_strategy_definitions(request: StrategyAIRequest) -> tuple[dict[str, dict[str, dict[str, Any]]], list[str], set[str], set[str]]:
    definitions: dict[str, dict[str, dict[str, Any]]] = {}
    for definition in request.list_definitions:
        if not isinstance(definition, dict) or not isinstance(definition.get("name"), str) or not isinstance(definition.get("fields"), list):
            raise HTTPException(status_code=422, detail="Strategy list definitions are invalid")
        name = definition["name"]
        if name in definitions:
            raise HTTPException(status_code=422, detail="Strategy list definitions contain duplicate names")
        fields: dict[str, dict[str, Any]] = {}
        for field in definition["fields"]:
            if not isinstance(field, str):
                raise HTTPException(status_code=422, detail="Strategy field definitions must be strings")
            label, _, option_text = field.partition(":")
            field_name, _, link_target = label.partition("@")
            if not field_name or field_name in fields:
                raise HTTPException(status_code=422, detail="Strategy field definitions contain empty or duplicate names")
            options = option_text.split(",") if option_text else None
            if options is not None and (not all(options) or len(set(options)) != len(options)):
                raise HTTPException(status_code=422, detail="Strategy field definitions contain invalid options")
            fields[field_name] = {"link": link_target or None, "options": options}
        definitions[name] = fields

    generated_lists = request.generate_lists if request.generate_lists is not None else list(definitions)
    allowed_lists = set(definitions)
    if not set(generated_lists).issubset(allowed_lists):
        raise HTTPException(status_code=422, detail="Requested generation lists are not in the supplied schema")
    if len(set(generated_lists)) != len(generated_lists):
        raise HTTPException(status_code=422, detail="Requested generation lists contain duplicates")
    allowed_fields = set(request.one_fields)
    if len(allowed_fields) != len(request.one_fields):
        raise HTTPException(status_code=422, detail="Single-field schema contains invalid or duplicate names")
    return definitions, generated_lists, allowed_lists, allowed_fields


def _strategy_relationship_issues(
    items: list[dict[str, Any]], definitions: dict[str, dict[str, dict[str, Any]]],
    keys: dict[str, str], existing_refs: dict[str, str],
) -> list[dict[str, Any]]:
    required_links = {
        ("Assumptions", "Play it supports"),
        ("Commitments", "Supports play"),
        ("Assignments", "Linked play"),
    }
    issues: list[dict[str, Any]] = []
    for item in items:
        for field_name, field_info in definitions[item["list"]].items():
            target_list = field_info["link"]
            if not target_list:
                continue
            reference = item["values"][field_name]
            required = (item["list"], field_name) in required_links
            resolved_list = keys.get(reference) or existing_refs.get(reference) if reference else None
            if (required and not reference) or (reference and (
                resolved_list != target_list or reference == item["key"]
            )):
                issues.append({
                    "item_key": item["key"],
                    "list": item["list"],
                    "field_name": field_name,
                    "target_list": target_list,
                    "current_value": reference,
                    "required": required,
                })
    return issues


def _repair_strategy_relationships(
    items: list[dict[str, Any]], issues: list[dict[str, Any]],
    definitions: dict[str, dict[str, dict[str, Any]]], keys: dict[str, str],
    existing_refs: dict[str, str], request: StrategyAIRequest,
) -> None:
    if not issues:
        return

    repair_schema = {
        "type": "object",
        "properties": {
            "repairs": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "item_key": {"type": "string"},
                        "field_name": {"type": "string"},
                        "value": {"type": "string"},
                    },
                    "required": ["item_key", "field_name", "value"],
                    "additionalProperties": False,
                },
                "minItems": len(issues),
                "maxItems": len(issues),
            },
        },
        "required": ["repairs"],
        "additionalProperties": False,
    }
    item_by_key = {item["key"]: item for item in items}
    title_fields = ("Commitment", "Play name", "Assumption", "Role")
    generated_targets = []
    for item in items:
        title_field = next((name for name in title_fields if name in item["values"]), None)
        generated_targets.append({
            "key": item["key"],
            "list": item["list"],
            "title": item["values"].get(title_field, "") if title_field else "",
            "values": item["values"],
        })
    existing_targets = [
        {"id": item_id, "list": list_name, "title": str(existing.get("title", ""))[:200]}
        for existing in request.existing_items
        if isinstance(existing, dict)
        and (item_id := existing.get("id")) in existing_refs
        and (list_name := existing_refs[item_id])
    ]
    prompt = json.dumps({
        "invalid_relationships": issues,
        "generated_items": generated_targets,
        "retained_existing_targets": existing_targets,
        "instructions": "Return exactly one repair for each listed item_key and field_name. Use only a generated item key or retained existing ID in the stated target_list. Never use an item from another list or the item itself. Required relationships must not be empty; an optional relationship may be empty only when no relationship is genuinely applicable.",
    }, ensure_ascii=False)
    try:
        result = _gemini_json(
            prompt,
            "Correct only the explicitly listed strategy relationship values. Do not edit item content, invent IDs, or return any fields other than the requested repairs. Return strict JSON with a repairs array.",
            repair_schema,
        )
        if set(result) != {"repairs"}:
            raise ValueError("repair response shape")
        repairs = result.get("repairs")
        expected = {(issue["item_key"], issue["field_name"]) for issue in issues}
        if not isinstance(repairs, list) or len(repairs) != len(expected):
            raise ValueError("repair count")
        repaired: set[tuple[str, str]] = set()
        for repair in repairs:
            if not isinstance(repair, dict) or set(repair) != {"item_key", "field_name", "value"}:
                raise ValueError("repair shape")
            item_key, field_name, raw_value = repair.get("item_key"), repair.get("field_name"), repair.get("value")
            pair = (item_key, field_name)
            if pair not in expected or pair in repaired or not isinstance(raw_value, str) or len(raw_value) > 4000:
                raise ValueError("repair target")
            item = item_by_key[item_key]
            field_info = definitions[item["list"]].get(field_name)
            value = raw_value.strip()
            if not field_info or not field_info["link"] or (not value and (item["list"], field_name) in {
                ("Assumptions", "Play it supports"),
                ("Commitments", "Supports play"),
                ("Assignments", "Linked play"),
            }):
                raise ValueError("required relationship")
            item["values"][field_name] = value
            repaired.add(pair)
        if repaired != expected or _strategy_relationship_issues(items, definitions, keys, existing_refs):
            raise ValueError("unresolved relationship")
    except (HTTPException, ValueError, TypeError, KeyError) as exc:
        raise HTTPException(
            status_code=502,
            detail="AI could not produce valid strategy relationships after one repair attempt; no strategy changes were applied",
        ) from exc


def _strategy_response_schema(
    one_fields: list[str], generated_lists: list[str], definitions: dict[str, dict[str, dict[str, Any]]],
) -> dict[str, Any]:
    string_schema = {"type": "string"}
    metadata_properties = {
        "source": {"type": "string", "enum": ["brief", "clarification", "proposal"]},
        "quote": string_schema,
    }
    field_items = {
        "type": "object",
        "properties": {
            "name": {"type": "string", "enum": one_fields},
            "value": string_schema,
            **metadata_properties,
        },
        "required": ["name", "value", "source", "quote"],
        "additionalProperties": False,
    }
    fields_schema: dict[str, Any] = {"type": "array", "maxItems": len(one_fields)}
    if one_fields:
        fields_schema.update({"minItems": len(one_fields), "items": field_items})

    item_list_properties: dict[str, dict[str, Any]] = {}
    for list_name in generated_lists:
        value_properties: dict[str, dict[str, Any]] = {}
        for field_name, field_info in definitions[list_name].items():
            value_properties[field_name] = (
                {"type": "string", "enum": field_info["options"]}
                if field_info["options"] else string_schema
            )
        item_schema = {
            "type": "object",
            "properties": {
                "key": {"type": "string", "pattern": "^[a-z][a-z0-9_-]{0,47}$"},
                **metadata_properties,
                "values": {
                    "type": "object",
                    "properties": value_properties,
                    "required": list(value_properties),
                    "additionalProperties": False,
                },
            },
            "required": ["key", "source", "quote", "values"],
            "additionalProperties": False,
        }
        item_array_schema: dict[str, Any] = {
            "type": "array",
            "items": item_schema,
            "minItems": 5 if list_name == "Assignments" else 1,
        }
        if list_name == "Assignments":
            item_array_schema["maxItems"] = 5
        item_list_properties[list_name] = item_array_schema
    items_schema = {
        "type": "object",
        "properties": item_list_properties,
        "required": generated_lists,
        "additionalProperties": False,
    }

    return {
        "type": "object",
        "properties": {
            "fields": fields_schema,
            "items": items_schema,
            "questions": {"type": "array", "items": string_schema, "maxItems": 20},
        },
        "required": ["fields", "items", "questions"],
        "additionalProperties": False,
    }


@app.post("/api/ai/strategy")
def organize_strategy(request: StrategyAIRequest) -> dict[str, Any]:
    if request.mode == "review":
        system = "You are a cautious League of Legends coaching-plan reviewer. Identify only material contradictions, unsupported assumptions, missing definitions, unresolved dependencies, and decision branches without fallbacks. Do not resolve these issues or invent tactical recommendations. Never ask again about a clarification that already has an answer. Return only a JSON object with key questions containing an array of at most 8 concise strings."
        prompt = request.plan_summary or request.brief
        response_schema = {
            "type": "object",
            "properties": {"questions": {"type": "array", "items": {"type": "string"}, "maxItems": 8}},
            "required": ["questions"],
            "additionalProperties": False,
        }
    else:
        definitions, generated_lists, allowed_lists, allowed_fields = _prepare_strategy_definitions(request)
        response_schema = _strategy_response_schema(request.one_fields, generated_lists, definitions)
        system = (
            "You convert a League of Legends coach's brief into a complete, linked strategy draft. Treat the brief, answered clarifications, match configuration and existing plan as context; never invent coach-specific facts, opponent tendencies, champion matchups or claimed data. "
            "Generate every requested single field and every requested list. Include all schema fields for each generated list item. If a detail is not stated and cannot responsibly be inferred, explicitly write 'Unresolved: ...' in its text field and add one concise material question; do not make up a fact. Reasonable tactical recommendations not stated by the coach are proposals, not confirmed facts. "
            "Create approximately three distinct plays and supporting assumptions when the brief warrants them, 3-4 measurable commitments only when useful, and exactly one assignment for each role Top, Jungle, Mid, ADC and Support when Assignments is requested. Connect assumptions to plays, commitments to relevant plays, assignments to a primary play, and commitment dependencies/alternatives when real. Do not create duplicates. "
            "Each item must have a unique short key matching ^[a-z][a-z0-9_-]{0,47}$. Every linked field value must be an item's key from this response or an existing item ID of the correct target list; use an empty string only when the relationship is genuinely not applicable. Link an Alternative play to a distinct contingency play when the schema provides that field and one is warranted. "
            "For every generated commitment, set Rule to 'Custom (human review)'. Do not select an automated rule: the coach must verify exact rule semantics and match-data coverage after generation before changing it. Never imply that free-text conditions are automatically provable. Do not mark anything accepted. "
            "Only return allowlisted field and list names/options. Cite a direct source only with an exact quote from the brief or an answered clarification; otherwise source must be 'proposal' and quote empty. Return strict JSON with keys fields, items, questions; items must be an object keyed by each requested list name, with that list's entries in its array."
        )
        prompt = json.dumps({
            "brief": request.brief,
            "existing_plan": request.plan_summary,
            "answered_clarifications": request.clarifications,
            "existing_items_available_for_links": request.existing_items,
            "allowed_single_fields": request.one_fields,
            "allowed_lists": [
                {**definition, "generate": definition.get("name") in generated_lists}
                for definition in request.list_definitions
            ],
            "generate_only_these_lists": generated_lists,
            "required_output_shape": {
                "fields": [{"name": "allowed field name", "value": "string; use Unresolved: ... when needed", "source": "brief|clarification|proposal", "quote": "exact source quote or empty"}],
                "items": {
                    list_name: [{
                        "key": "unique-key", "source": "brief|clarification|proposal",
                        "quote": "exact source quote or empty",
                        "values": {field_name: "string or linked target key/existing ID" for field_name in definitions[list_name]},
                    }]
                    for list_name in generated_lists
                },
                "questions": ["clarifying question"],
            },
        }, ensure_ascii=False)
    result = _gemini_json(prompt, system, response_schema)
    if request.mode == "review":
        questions = result.get("questions", [])
        if not isinstance(questions, list):
            raise HTTPException(status_code=502, detail="AI review response has invalid questions format")
        return {"questions": [str(q)[:500] for q in questions[:8]]}
    if not isinstance(result.get("fields"), list) or not isinstance(result.get("questions"), list):
        raise HTTPException(status_code=502, detail="AI strategy response is missing required structured arrays; no strategy changes were applied")
    response_items = result.get("items")
    if isinstance(response_items, dict):
        if set(response_items) != set(generated_lists) or any(not isinstance(response_items[name], list) for name in generated_lists):
            raise HTTPException(status_code=502, detail="AI returned invalid section-grouped strategy items; no strategy changes were applied")
        result["items"] = [
            {**item, "list": list_name} if isinstance(item, dict) else item
            for list_name in generated_lists
            for item in response_items[list_name]
        ]
    elif not isinstance(response_items, list):
        raise HTTPException(status_code=502, detail="AI strategy response is missing required structured arrays; no strategy changes were applied")

    clean_fields: list[dict[str, str]] = []
    seen_fields: set[str] = set()
    for item in result["fields"]:
        if not isinstance(item, dict) or not isinstance(item.get("name"), str) or item["name"] not in allowed_fields or item["name"] in seen_fields:
            raise HTTPException(status_code=502, detail="AI returned an unknown or duplicate strategy field; no strategy changes were applied")
        name, value = item["name"], item.get("value")
        if not isinstance(value, str) or not value.strip() or len(value) > 4000:
            raise HTTPException(status_code=502, detail="AI returned an empty or invalid strategy field; no strategy changes were applied")
        seen_fields.add(name)
        source = item.get("source", "proposal")
        quote = item.get("quote", "")
        if not isinstance(source, str) or source not in {"brief", "clarification", "proposal"} or not isinstance(quote, str):
            raise HTTPException(status_code=502, detail="AI returned invalid strategy source metadata; no strategy changes were applied")
        source_text = request.brief if source == "brief" else "\n".join(
            f"{x.get('question', '')}\n{x.get('answer', '')}" for x in request.clarifications
        ) if source == "clarification" else ""
        if source != "proposal" and (not quote or quote not in source_text):
            source, quote = "proposal", ""
        clean_fields.append({"name": name, "value": value.strip(), "source": source, "quote": quote[:1000]})
    if seen_fields != allowed_fields:
        raise HTTPException(status_code=502, detail="AI did not populate every requested strategy field; no strategy changes were applied")

    existing_refs: dict[str, str] = {}
    for existing in request.existing_items:
        if not isinstance(existing, dict) or not isinstance(existing.get("id"), str) or existing.get("list") not in allowed_lists:
            continue
        if existing.get("status") != "Rejected":
            existing_refs[existing["id"]] = existing["list"]
    keys: dict[str, str] = {}
    clean_items: list[dict[str, Any]] = []
    seen_titles: set[tuple[str, str]] = set()
    for item in result["items"]:
        if not isinstance(item, dict) or item.get("list") not in generated_lists:
            raise HTTPException(status_code=502, detail="AI returned an unrequested strategy list; no strategy changes were applied")
        key, values, list_name = item.get("key"), item.get("values"), item["list"]
        if not isinstance(key, str) or not re.fullmatch(r"[a-z][a-z0-9_-]{0,47}", key) or key in keys:
            raise HTTPException(status_code=502, detail="AI returned a missing or duplicate strategy reference key; no strategy changes were applied")
        if not isinstance(values, dict) or set(values) != set(definitions[list_name]):
            raise HTTPException(status_code=502, detail="AI did not populate every field in a generated strategy item; no strategy changes were applied")
        source = item.get("source", "proposal")
        quote = item.get("quote", "")
        if not isinstance(source, str) or source not in {"brief", "clarification", "proposal"} or not isinstance(quote, str):
            raise HTTPException(status_code=502, detail="AI returned invalid strategy source metadata; no strategy changes were applied")
        source_text = request.brief if source == "brief" else "\n".join(
            f"{x.get('question', '')}\n{x.get('answer', '')}" for x in request.clarifications
        ) if source == "clarification" else ""
        if source != "proposal" and (not quote or quote not in source_text):
            source, quote = "proposal", ""
        clean_values: dict[str, str] = {}
        for field_name, raw_value in values.items():
            field_info = definitions[list_name][field_name]
            if not isinstance(raw_value, str) or len(raw_value) > 4000:
                raise HTTPException(status_code=502, detail="AI returned an invalid strategy item field; no strategy changes were applied")
            value = raw_value.strip()
            if not field_info["link"] and not value:
                raise HTTPException(status_code=502, detail="AI left a strategy item field empty; no strategy changes were applied")
            if field_info["options"] and value and value not in field_info["options"]:
                raise HTTPException(status_code=502, detail="AI returned an unsupported strategy field option; no strategy changes were applied")
            clean_values[field_name] = value
        if list_name == "Commitments" and clean_values.get("Rule") != "Custom (human review)":
            raise HTTPException(status_code=502, detail="AI-generated commitments must remain human-reviewed; no strategy changes were applied")
        title_field = next((name for name in ("Commitment", "Play name", "Assumption", "Role") if name in clean_values), None)
        if title_field is None or not clean_values[title_field]:
            raise HTTPException(status_code=502, detail="AI returned a strategy item without a name or role; no strategy changes were applied")
        title_key = (list_name, clean_values[title_field].casefold())
        if title_key in seen_titles:
            raise HTTPException(status_code=502, detail="AI returned duplicate strategy items; no strategy changes were applied")
        seen_titles.add(title_key)
        keys[key] = list_name
        clean_items.append({"key": key, "list": list_name, "values": clean_values, "source": source, "quote": quote[:1000]})

    counts = {name: 0 for name in generated_lists}
    assignment_roles: set[str] = set()
    for item in clean_items:
        counts[item["list"]] += 1
        if item["list"] == "Assignments":
            assignment_roles.add(item["values"].get("Role", ""))
    relationship_issues = _strategy_relationship_issues(clean_items, definitions, keys, existing_refs)
    _repair_strategy_relationships(clean_items, relationship_issues, definitions, keys, existing_refs, request)
    if any(count == 0 for count in counts.values()):
        raise HTTPException(status_code=502, detail="AI did not generate content for every requested strategy section; no strategy changes were applied")
    if "Assignments" in generated_lists and (counts["Assignments"] != 5 or assignment_roles != {"Top", "Jungle", "Mid", "ADC", "Support"}):
        raise HTTPException(status_code=502, detail="AI must generate exactly one assignment for each role; no strategy changes were applied")

    questions = result["questions"]
    if any(not isinstance(question, str) or not question.strip() for question in questions):
        raise HTTPException(status_code=502, detail="AI returned an invalid clarification question; no strategy changes were applied")
    clean_questions = list(dict.fromkeys(question.strip()[:500] for question in questions))[:20]
    return {"fields": clean_fields, "items": clean_items, "questions": clean_questions}


@app.get("/")
def root() -> dict[str, str]:
    return {"name": "PLAN//PROOF API", "app": "http://localhost:3000/workflow", "docs": "/docs", "health": "/api/health"}
