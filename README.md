# PLAN//PROOF — Lightweight MVP

PLAN//PROOF is a lightweight League of Legends strategy-execution auditor built around three steps:

1. **Plan** — a coach writes the gameplan, defines tactical plays and chooses measurable commitments, then approves and locks the plan.
2. **Implement** — the app generates role-based briefings. Players receive the plan through their normal team process and play the game normally. The analyst links/imports the completed match.
3. **Proof** — the app evaluates supported event-based commitments, shows available match evidence, supports manual tactical-play review and exports an audit report.

The interface intentionally has only three main work areas: **Plan**, **Implement**, and **Proof**. Advanced scouting, draft optimisation, visual tactical maps and complex player workflows are not part of this lightweight MVP workflow.

## What works in this build

- Natural-language strategy brief and match setup.
- Gemini gap review and complete proposal generation for strategic intent, advantage conversion, plays, assumptions, commitments and all five role assignments, with linked play references and section regeneration.
- Structured tactical plays, player responsibilities and measurable commitments.
- Basic coach approval and version locking in the browser.
- Role-specific player briefings.
- Public Riot Match-V5 completed-match import through a server-side API key.
- Manual paired Match-V5 JSON import, labelled unverified until an analyst attests it.
- Synthetic sample generation for UI/testing only; synthetic data cannot be signed off.
- Normalisation of participant, team, role, event, sampled position and gold data.
- Event-based commitment rules where data coverage is sufficient.
- Basic sampled-position checks for jungle routes and player grouping.
- Match timeline/map view, manual play assessment, player reflections and text report export.
- SQLite or optional Supabase PostgreSQL persistence for server-fetched ingestions, audit sign-offs and sign-in sessions.
- Backend tests for normalisation, provenance, imports, evaluator windows, and API behaviour.

## Run locally

Python 3.10+ is recommended.

```bash
python -m venv .venv
# macOS / Linux
source .venv/bin/activate
# Windows PowerShell
# .venv\\Scripts\\Activate.ps1
pip install -r requirements.txt
cp .env.example .env
```

Edit `.env`:

```dotenv
RIOT_API_KEY=your_riot_developer_portal_key
GEMINI_API_KEY=your_google_ai_studio_api_key
GEMINI_MODEL=gemini-2.5-flash
GOOGLE_CLIENT_ID=your-google-oauth-web-client-id
GOOGLE_CLIENT_SECRET=your-google-oauth-web-client-secret
GOOGLE_REDIRECT_URI=http://localhost:3000/api/auth/google/callback
PLANPROOF_APP_ORIGIN=http://localhost:3000
SUPABASE_DB_URL=
```

The Riot key enables public completed-match Match-V5 import. The Gemini key and model enable server-side strategy organisation/review. Google credentials enable Google sign-in and must remain on the backend; never put the client secret in frontend variables or commit it. The backend loads `.env` from the project root at startup, and existing environment variables take precedence; restart the backend after editing `.env`.

### Supabase PostgreSQL setup (optional)

1. In the Supabase dashboard, open **Connect** for the project and copy a PostgreSQL connection URI. Use the session pooler URI if direct database connections are unavailable on your network. Replace its password placeholder with the database password, URL-encoding reserved characters.
2. Put the URI in the project-root `.env` as `SUPABASE_DB_URL`. This must be a server-only database connection string; the project URL and `sb_publishable_...` key are not database credentials. Do not put the URI in `NEXT_PUBLIC_*` settings or commit it.
3. Restart the backend. The backend connects with certificate and hostname verification, creates its tables in a separate `planproof` schema, and revokes default `PUBLIC` schema access. Keep `planproof` out of Supabase's exposed API schemas; the tables contain private OAuth sessions and server-side provenance records.

If `SUPABASE_DB_URL` is blank, the app continues using the local SQLite file configured by `PLANPROOF_DB`. If a Supabase URL is configured but unreachable or invalid, database operations fail rather than silently switching to SQLite. Existing SQLite records are not automatically copied to Supabase; changing the setting starts using the configured database without migrating old records. Plans remain in browser localStorage in either mode.

### Google Cloud sign-in setup

1. In Google Cloud Console, select a project and configure the OAuth consent screen. Add your Google account under test users while the app is in testing mode.
2. Create an OAuth client ID with application type **Web application**.
3. Add `http://localhost:3000/api/auth/google/callback` as an authorized redirect URI. The Next.js frontend proxies this callback to FastAPI; do not register the backend's port `8000` URL.
4. Put the client ID, client secret, redirect URI and browser-visible frontend origin in the project-root `.env` using the names above, then restart the backend and frontend.
5. In production, use the public HTTPS frontend origin and register its matching `/api/auth/google/callback` URL. Set `PLANPROOF_APP_ORIGIN` and `GOOGLE_REDIRECT_URI` to that deployment origin; the session cookies are marked `Secure` for HTTPS.

The sign-in screen asks for **Coach** or **Player** at every login, but Google accounts have one fixed profile role established on first sign-in. If the selected role does not match the saved role, sign-in is rejected and the screen explains which role to choose; no session is created for the mismatched attempt. Existing sessions remain valid, and the role cannot be changed from the account menu or profile API. It is a profile label only—not an authorization role, organization membership, team account or access restriction. Plans still live in each browser's localStorage and are not linked to the signed-in identity.

All workspace pages require an active Google session. Requests without a valid session are redirected to `/signin`; protected backend workspace APIs independently return `401` when the session is missing or expired. Health and sign-in endpoints remain public so the application can check service availability and complete OAuth. If the sign-in page says the backend needs a restart, the running FastAPI process is outdated (it does not have `/api/auth/me`): stop it with `Ctrl+C` in its existing terminal, restart the current project backend from the project root using `./run.sh`, and select **Retry sign-in check**. Do not start a second backend while the old one still owns port `8000`. If the page says Google sign-in is not configured, fill in the server-only Google OAuth settings above, verify the registered callback URL, and restart the backend. The workspace stays locked while account verification is unavailable.

### Local files and Git hygiene

The root `.gitignore` excludes local environment files (while keeping `.env.example` templates), Python environments and caches, SQLite databases, Node dependencies/build output, generated Next.js type files, IDE/OS state, and temporary root-level `.worktree-*` directories. Keep real API keys and other secrets in local `.env` files; do not add them to Git. `package-lock.json` and `pnpm-lock.yaml` are intentionally not ignored.

Ignore rules do not automatically untrack files that were already committed. Tracked local IDE/build artifacts have been removed from the Git index without deleting their local copies. If a real credential was ever committed, adding it to `.gitignore` is not enough: revoke or rotate it, and treat old Git history as exposed until it has been safely purged from every repository copy.

Start the FastAPI backend from the project root (terminal 1):

```bash
uvicorn backend.app:app --host 127.0.0.1 --port 8000
```

Start the Next.js frontend in another terminal (terminal 2):

```bash
cd frontend
npm install
npm run dev
```

Development and production builds use separate Next.js output directories, so running a production build does not replace chunks used by the development server. If the dev server is already open when this configuration changes or reports a missing chunk, stop it with `Ctrl+C` and run `npm run dev` again; do not delete the production `.next` directory.

Open the frontend at http://localhost:3000. The home page (`/`) explains the Plan → Implement → Proof workflow. Open `/plans` to see every saved match plan and create one in a popup; each plan has a detail page at `/plans/{planId}` and dedicated work areas at `/plans/{planId}/plan`, `/plans/{planId}/implement`, and `/plans/{planId}/proof`. The old `/plan`, `/implement`, and `/proof` routes redirect to `/plans`; direct `/workflow` access also returns to the plan list unless it has a valid internal embed URL. The frontend's `/api/*` requests are proxied to the FastAPI backend at `http://127.0.0.1:8000`; set `PLANPROOF_API_TARGET` before starting Next.js to use a different backend URL.

FastAPI does not serve the frontend directory. The old workflow is embedded only inside a selected plan's stage pages; do not add a broad static mount for `frontend/`, since it would expose source, build output and local configuration files.

Before generating or regenerating AI strategy, the frontend checks the backend's uncached `/api/health` response for `strategy_ai_generation_contract: strategy-ai-v1`. If that marker is missing or different, stop the old backend in its terminal with `Ctrl+C` and restart it from the project root using `./run.sh`; check the health endpoint again before retrying. This prevents a stale backend response format from being submitted to the current strategy validator.

For a production build, run `npm run build` and `npm run start` from `frontend/` while the backend is available.

Plans remain in browser `localStorage`; they are not server-synced. The plan directory has **Import backup** and **Export backup** controls. Existing `planproof-v2` plans are assigned stable IDs when loaded, and old `planproof-v1` data is migrated without discarding its match context. Backups import additively; an imported ID that collides with a saved plan is re-keyed instead of replacing that plan. Links to unknown plan IDs show a not-found page rather than selecting a different match. `localhost:3000` and `127.0.0.1:8000` are separate browser origins; to recover data from the old FastAPI-hosted app, use that same old origin's browser console to copy `localStorage.getItem('planproof-v2')` into a local `.json` file, then use **Import backup** at `http://localhost:3000/plans`. The standalone HTML file is no longer served by FastAPI.

**Security boundary:** Google sign-in is required for workspace pages and protected backend APIs. Each Google account's Coach/Player profile role is fixed on its first sign-in and cannot be switched later, but it is a profile label only and does not enforce team roles or organization membership. Application records and APIs are not tenant-isolated: any signed-in account can access the same server-side records, and plans remain browser-local. In particular, `/api/ai/strategy` can spend the server's Gemini quota, and `/api/audits/signoff` trusts the coach name and report text supplied by the caller. Keep the backend bound to loopback for local development; do not expose it through a public or LAN-facing proxy. CORS is not authentication.

Backend-only endpoints remain available at:

- API health: http://127.0.0.1:8000/api/health
- GRID access status: http://127.0.0.1:8000/api/grid/status
- API docs: http://127.0.0.1:8000/docs

## Minimal workflow

### Plan directory

- Open `/plans` to find all saved match plans. Use **Create a plan** to enter match context in the popup; saving opens that plan's detail page.
- Open a plan card for its overview, then choose its own **Plan**, **Implement**, or **Proof** page. These routes retain the plan ID on direct visits and refreshes.
- Use **Import backup** and **Export backup** on the directory page to move browser-local plans. Copies for the next game are available from the plan detail page.

### 1. Plan

- Create a match plan and enter the team, opponent, game, patch, side and scheduled start.
- Write the coaching brief in ordinary language, then use **Check for gaps and conflicts** to review material questions; this action validates and asks questions but does not generate plan content.
- Answer the questions that matter and click **Organize with AI** to create a complete structured draft. The original brief, match context and answered clarifications are included; individual sections can also be regenerated.
- Review, edit, accept or reject every AI proposal. Generated assumptions, plays, commitments and assignments are linked automatically; regeneration replaces only unreviewed AI drafts in the selected sections and preserves coach-authored entries.
- AI marks unsupported details as unresolved rather than claiming they are known. Resolve open questions, unresolved fields and broken links before approval; nothing is approved automatically.
- Gemini generation requests use a JSON Schema for the requested fields and section shapes. Blocked, truncated or malformed responses are reported without changing the existing plan.
- If a generated relationship points to a missing, wrong-section or self target, the backend makes one bounded repair request using only generated keys and retained existing targets, then validates every link again. A failed repair is rejected atomically; section regeneration does not offer unreviewed drafts it will replace as existing targets.
- Generated commitment rules remain human-assessed unless a coach verifies that a supported event rule exactly matches its success/failure definitions and available data.
- Review and approve the plan before the scheduled match start.

### 2. Implement

- Open the generated role briefings and share them through the team's existing communication process.
- Players play League of Legends normally. They do not need to operate PLAN//PROOF during the match.
- After the match, link the completed match by entering the Riot Match-V5 match ID and region, or upload the permitted Match-V5 match-details and timeline JSON files.

### 3. Proof

- Inspect the imported roster, events, position coverage and data provenance.
- Review available map/timeline observations.
- For each accepted tactical play, set the time window and record the analyst's assessment and reasoning.
- Review deterministic commitment results and their source event IDs/timestamps.
- Export the audit report.

## Data source limitations — read before interpreting results

### Riot Match-V5

The built-in server connector retrieves **public completed matches** using Riot Match-V5. It is useful for testing the Plan → Implement → Proof workflow with real public match records. Match-V5 timeline positions are sparse snapshots (commonly approximately once per minute). They are not continuous movement telemetry and cannot prove detailed jungle routes, fast rotations, wave management, vision control, or teamfight formations.

The server identifies its Match-V5 client with a descriptive `User-Agent`, retries reads up to three times for connection resets, timeouts, and transient Riot 5xx responses, and does not retry TLS errors, authorization failures, or rate limits. It does not expose Riot response bodies. A reset that persists after retries indicates Riot-host reachability or an outbound firewall/proxy issue—not a browser-to-backend failure; the UI reports backend connectivity separately. Do not disable TLS verification. If the machine cannot reach Riot, use the manual paired JSON import instead.

Malformed Riot response data is rejected with a sanitized JSON 502. Unexpected server-side import failures return a JSON 500 with a diagnostic reference; find the matching backend log entry by its `reference=...` value, which records only the import stage and exception type. A non-JSON 500 usually means the response was generated before reaching this handler or by a stale server/proxy, so check both the backend and Next.js terminal output. A Riot response containing Cloudflare error `1010` means the edge security layer blocked the client signature; it is not evidence that the API key is invalid. The backend now sends a descriptive User-Agent; if `1010` persists, check outbound proxy/network filtering or retry from an allowed network. A different HTTP 403 can have several causes, including credentials, product access, or provider security filtering; the status alone cannot identify which one. Never include API keys in logs or support messages.

### GRID private scrims

There is **no GRID connector in this build**. A direct professional-team connector cannot be implemented safely by guessing an endpoint or payload format. It requires the team's approved entitlement, credentials, exact enabled feed products/schema and a real sample export. Confirm position fields, sampling frequency, player identifiers, event coverage, replay/video synchronisation, retention and permitted use with GRID before implementing it.

Useful official access points:

- Riot Developer Portal: https://developer.riotgames.com/docs/lol
- GRID Riot Open Access docs: https://docs.grid.gg/public/documentation/riot-open-acccess
- GRID File Download API docs: https://docs.grid.gg/public/documentation/api-documentation/in-game-data/grid-file-download-api
- GRID plans / professional team access: https://grid.gg/plans/

GRID professional-team Data Portal contact shown on its plans page: `portal@grid.gg`. Commercial licensing enquiries: `sales@grid.gg`.

A public Riot Match-V5 import is not a private professional scrim feed. A recognised JSON structure is not proof of source authenticity. Uploaded files remain user-uploaded/unverified until reviewed and analyst-attested; analyst attestation is not provider authentication. Synthetic samples are never match evidence and cannot be signed off.

## Current product boundaries

This is a **lightweight local development MVP**, not a production multi-team SaaS product.

- Browser strategy drafts are stored in localStorage on that device/browser.
- SQLite (by default) or the optional private Supabase PostgreSQL schema stores server-fetched ingestions, audit sign-offs and Google sign-in session records.
- Google sign-in gates workspace and API access. Each account's profile role is fixed after its first sign-in, but roles do not grant different permissions; there is no organization tenancy or collaborative editing.
- Player briefings are generated for the coach to share; there are no player accounts or in-game integrations.
- Players are not monitored live and the app does not direct player decisions during a match.
- Tactical-play reviews are partly manual. Automated observations from sparse snapshots are explicitly limited.
- The built-in map is schematic; the optional local map/video inputs are not a calibrated, persistent replay system.
- Complex tactical judgement (e.g. whether an engage was correct or a player protected a carry) requires replay and coach/analyst review.

## Tests

```bash
python -m unittest discover -s tests -v
python -m py_compile backend/*.py
cd frontend && npm run test:ai
cd frontend && npm run test:plans
```

The included tests cover participant/role mapping, event and coordinate normalisation, timeline coverage, route analysis time windows, grouping, server import provenance, sign-off persistence, invalid/mismatched match IDs, frontend source/build/local-env isolation from the API, Gemini strategy schema/relationship validation, safe client-side generation, champion catalogue parsing, and plan storage migration, stable IDs, copying, backup collision handling, unknown IDs, and stale-tab conflict detection.
# jetbrains
