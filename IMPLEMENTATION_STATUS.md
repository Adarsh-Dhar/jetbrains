# PLAN//PROOF lightweight MVP — implementation status

## Main workflow

The frontend is deliberately reduced to three main work areas:

1. **Plan** — match/strategy brief, selected tactical plays, measurable commitments, player responsibilities and coach approval.
2. **Implement** — role-specific briefings and completed-match association/import. Players still play normally through their existing team process.
3. **Proof** — timeline/map inspection, basic sampled-position observations, manual tactical-play review, event-based commitment evaluation, audit sign-off and report export.

## Implemented in this package

- Three-step Plan / Implement / Proof navigation.
- Strategy brief, tactical plays, commitments and owner assignments.
- Coach approval/version locking in browser storage.
- Role-based briefing generation.
- Server-side Riot Match-V5 completed public-match fetch.
- Manual Match-V5 JSON pair import, clearly labelled unverified.
- Synthetic demonstration data, clearly labelled and blocked from audit sign-off.
- Participant/team/role mapping where Riot match details provide the required metadata.
- Event, position snapshot and gold normalisation.
- Provenance hash and data coverage metadata.
- Deterministic event-based commitment evaluation for supported rules.
- Basic sampled-position route and grouping observations.
- Manual tactical play assessment and effectiveness notes.
- Player reflections, audit report export and basic series commitment comparison.
- SQLite server storage for ingestions and sign-offs.
- 14 automated backend tests.

## Explicitly not included

- GRID private-scrim integration or credentials.
- Continuous/high-frequency professional player tracking.
- Automatic evaluation of complex tactical plays, teamfight quality, lane priority or decision quality.
- Automatic player communications, player accounts or live-game overlay.
- Production authentication, multi-organization tenancy, shared strategy database or collaborative editing.
- Fully calibrated replay/map video synchronisation.

## Verification

- `python -m unittest discover -s tests -v`: 14 tests pass in the reviewed environment.
- `python -m py_compile backend/*.py`: passes.
- Frontend JavaScript syntax check: passes after the three-step UI change.
- API smoke test: health and app static serving checked locally.

This is a lightweight working development MVP for event-based strategy auditing, not a completed commercial/professional scrim telemetry platform. The core product promise is limited to what the available match data can actually demonstrate.
