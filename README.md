# PLAN//PROOF — Lightweight MVP

PLAN//PROOF is a lightweight League of Legends strategy-execution auditor built around three steps:

1. **Plan** — a coach writes the gameplan, defines tactical plays and chooses measurable commitments, then approves and locks the plan.
2. **Implement** — the app generates role-based briefings. Players receive the plan through their normal team process and play the game normally. The analyst links/imports the completed match.
3. **Proof** — the app evaluates supported event-based commitments, shows available match evidence, supports manual tactical-play review and exports an audit report.

The interface intentionally has only three main work areas: **Plan**, **Implement**, and **Proof**. Advanced scouting, draft optimisation, visual tactical maps and complex player workflows are not part of this lightweight MVP workflow.

## What works in this build

- Natural-language strategy brief and match setup.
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
- Local SQLite persistence for server-fetched ingestions and server-side audit sign-offs.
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
```

The Riot key enables public completed-match Match-V5 import. The Gemini key and model enable server-side strategy organisation/review. Both are optional; without them, manual import and non-AI workflow features remain available. The backend loads `.env` from the project root at startup, and existing environment variables take precedence; restart the backend after editing `.env`. Gemini credentials stay on the backend and are never sent to the browser.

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

Open the frontend at http://localhost:3000. The `/`, `/plan`, `/implement`, and `/proof` routes are handled by Next.js. Its `/api/*` requests are proxied to the FastAPI backend at `http://127.0.0.1:8000`; set `PLANPROOF_API_TARGET` before starting Next.js to use a different backend URL.

For a production build, run `npm run build` and `npm run start` from `frontend/` while the backend is available.

The legacy standalone workflow can still be opened directly when needed, but the Next.js app is the primary UI. Plans use browser `localStorage`: `localhost:3000` and `127.0.0.1:8000` are separate browser origins. If you have plans saved by the old backend-hosted app, use its **Back up** action and then **Restore** in the Next.js workflow to move them to the new origin.

Backend-only endpoints remain available at:

- API health: http://127.0.0.1:8000/api/health
- GRID access status: http://127.0.0.1:8000/api/grid/status
- API docs: http://127.0.0.1:8000/docs

## Minimal workflow

### 1. Plan

- Create a match plan and enter the team, opponent, game, patch, side and scheduled start.
- Write the coaching brief in ordinary language.
- Add the tactical plays the team actually intends to execute.
- Add only commitments that have precise, measurable success conditions.
- Assign play/commitment owners where appropriate.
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
- SQLite stores server-fetched ingestions and server-side audit sign-offs.
- There is no production authentication, organization tenancy, role-based access control or collaborative editing.
- Player briefings are generated for the coach to share; there are no player accounts or in-game integrations.
- Players are not monitored live and the app does not direct player decisions during a match.
- Tactical-play reviews are partly manual. Automated observations from sparse snapshots are explicitly limited.
- The built-in map is schematic; the optional local map/video inputs are not a calibrated, persistent replay system.
- Complex tactical judgement (e.g. whether an engage was correct or a player protected a carry) requires replay and coach/analyst review.

## Tests

```bash
python -m unittest discover -s tests -v
python -m py_compile backend/*.py
```

The included tests cover participant/role mapping, event and coordinate normalisation, timeline coverage, route analysis time windows, grouping, server import provenance, sign-off persistence, invalid/mismatched match IDs, static app serving, AI configuration handling and champion catalogue parsing.
# jetbrains
