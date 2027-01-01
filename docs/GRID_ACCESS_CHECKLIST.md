# GRID access checklist for PLAN//PROOF

The direct GRID adapter is not implemented until the exact entitlement and schema are known. Do not guess GraphQL fields, REST query parameters, file URLs or event payload shapes.

## Questions for GRID Data Portal

Send to `portal@grid.gg`:

- We are building PLAN//PROOF, a coaching workflow that compares a team's pre-match strategy with its post-match execution.
- Can the professional team access its own private scrims through the Data Portal?
- Is programmatic API access available, or is access limited to the portal UI/downloads?
- Which products are enabled: Series State, Series Events, File Download, State files, Events JSONL, LiveStats, replay/video?
- Does the feed include all ten player positions? At what cadence and coordinate scale?
- Which player/team/participant identifiers are stable across games and rosters?
- Which events are included for kills, wards, structures, objectives, recalls, items and player state?
- Can data be exported and retained for the team's internal coaching use?
- Does the entitlement permit using the data to power an independent product offered to multiple teams, or would that require a separate commercial licence?

## Integration artifacts required

Before implementing `GridAdapter.fetch_series()` or `GridAdapter.download_game()` obtain:

1. API base URLs and auth mechanism for the specific Data Portal entitlement.
2. The exact API/OpenAPI or GraphQL schema.
3. One representative real series-state response.
4. One complete events JSONL file.
5. One complete state snapshot file, if available.
6. One example of player/roster identity mapping.
7. Timestamp and coordinate-system documentation.
8. A sample video/replay and its timestamp relationship, if available.
9. Written permission scope for use, storage and downstream processing.

## Why Open Access is not enough for the full Execution Hub

GRID's Open Access materials describe Central Data, Series State and Stats access. GRID help material specifically lists Series Events API and File Download API among features outside the limited Open Access scope. Those feeds are the likely candidates for the detailed event/state export needed by a private-scrim execution auditor. Confirm the exact current scope with GRID rather than assuming it from public documentation.
