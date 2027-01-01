"""Riot Match-V5 + Timeline normalisation for PLAN//PROOF.

This module is deliberately pure Python so it can be tested without credentials.
Uploaded files are not treated as authenticated. Authentication/provenance is assigned
by the ingestion adapter, never by fields inside a user-supplied JSON document.
"""
from __future__ import annotations

from typing import Any

ROLE_MAP = {
    "TOP": "Top",
    "JUNGLE": "Jungle",
    "MIDDLE": "Mid",
    "MID": "Mid",
    "BOTTOM": "ADC",
    "BOT": "ADC",
    "UTILITY": "Support",
    "SUPPORT": "Support",
}

MAX_WORLD_COORDINATE = 15000.0


def _team_side(team_id: Any, our_team_id: int) -> str:
    try:
        value = int(team_id)
    except (TypeError, ValueError):
        return "unknown"
    if value == our_team_id:
        return "us"
    if value in (100, 200):
        return "them"
    return "unknown"


def _role(participant: dict[str, Any]) -> str:
    raw = (participant.get("teamPosition") or participant.get("individualPosition") or "").upper()
    return ROLE_MAP.get(raw, "Unknown")


def _participant_index_from_puuid(match_info: dict[str, Any], timeline_metadata: dict[str, Any]) -> dict[int, dict[str, Any]]:
    participants = match_info.get("participants") or []
    by_puuid = {p.get("puuid"): p for p in participants if p.get("puuid")}
    metadata_puuids = timeline_metadata.get("participants") or []
    mapped: dict[int, dict[str, Any]] = {}
    for idx, puuid in enumerate(metadata_puuids, start=1):
        participant = by_puuid.get(puuid)
        if participant:
            mapped[idx] = participant
    # Match-V5 participants normally contain participantId; retain a fallback if
    # timeline metadata is absent or incomplete.
    for idx, p in enumerate(participants, start=1):
        pid = int(p.get("participantId") or idx)
        mapped.setdefault(pid, p)
    return mapped


def normalize_riot_match(match: dict[str, Any], timeline: dict[str, Any], our_side: str = "Blue") -> dict[str, Any]:
    """Convert Riot Match-V5 match and timeline payloads into canonical events/states.

    Coordinates retain raw world coordinates and normalized [0, 1] map coordinates.
    Team attribution is based on the match-detail participant/team mapping.
    """
    info = match.get("info") or {}
    tinfo = timeline.get("info") or {}
    frames = tinfo.get("frames") or []
    if not isinstance(frames, list) or not frames:
        raise ValueError("Timeline contains no frames")

    our_team_id = 100 if str(our_side).lower() in ("blue", "100") else 200
    match_id = (match.get("metadata") or {}).get("matchId") or info.get("gameId") or (timeline.get("metadata") or {}).get("matchId")
    timeline_metadata = timeline.get("metadata") or {}
    participant_map = _participant_index_from_puuid(info, timeline_metadata)
    team_names = {100: "Blue", 200: "Red"}
    for team in info.get("teams") or []:
        team_id = team.get("teamId")
        if team_id in (100, 200):
            team_names[team_id] = (team.get("teamName") or team.get("name") or team_names[team_id])

    players: list[dict[str, Any]] = []
    for pid, p in sorted(participant_map.items()):
        tid = int(p.get("teamId") or (100 if pid <= 5 else 200))
        role = _role(p)
        players.append({
            "participantId": pid,
            "puuid": p.get("puuid"),
            "riotIdGameName": p.get("riotIdGameName") or p.get("summonerName") or p.get("summonerId"),
            "riotIdTagline": p.get("riotIdTagline"),
            "championName": p.get("championName"),
            "teamId": tid,
            "teamName": team_names.get(tid, str(tid)),
            "team": _team_side(tid, our_team_id),
            "role": role,
        })
    by_pid = {p["participantId"]: p for p in players}

    events: list[dict[str, Any]] = []
    positions: list[dict[str, Any]] = []
    gold: list[dict[str, Any]] = []
    issues: list[str] = []
    frame_times: list[int] = []
    event_counts: dict[str, int] = {}
    missing_position_frames = 0

    for frame_index, frame in enumerate(frames):
        timestamp_ms = int(frame.get("timestamp") or 0)
        timestamp_s = timestamp_ms / 1000.0
        frame_times.append(timestamp_ms)
        participant_frames = frame.get("participantFrames") or {}
        if len(participant_frames) != 10:
            missing_position_frames += 1
            issues.append(f"Frame at {int(timestamp_s)}s contains {len(participant_frames)} participant states, expected 10")

        frame_gold: list[tuple[int, int]] = []
        for raw_pid, state in participant_frames.items():
            try:
                pid = int(raw_pid)
            except (TypeError, ValueError):
                continue
            player = by_pid.get(pid)
            if not player:
                continue
            total_gold = int(state.get("totalGold") or 0)
            frame_gold.append((pid, total_gold))
            pos = state.get("position") or {}
            if pos and isinstance(pos.get("x"), (int, float)) and isinstance(pos.get("y"), (int, float)):
                x_world, y_world = float(pos["x"]), float(pos["y"])
                positions.append({
                    "t": timestamp_s,
                    "participantId": pid,
                    "playerId": player.get("puuid") or str(pid),
                    "playerName": player.get("riotIdGameName"),
                    "champion": player.get("championName"),
                    "role": player.get("role"),
                    "team": player.get("team"),
                    "teamId": player.get("teamId"),
                    "worldX": x_world,
                    "worldY": y_world,
                    "x": max(0.0, min(1.0, x_world / MAX_WORLD_COORDINATE)),
                    "y": max(0.0, min(1.0, y_world / MAX_WORLD_COORDINATE)),
                })
        if len(frame_gold) == 10:
            blue = sum(v for pid, v in frame_gold if by_pid.get(pid, {}).get("teamId") == 100)
            red = sum(v for pid, v in frame_gold if by_pid.get(pid, {}).get("teamId") == 200)
            us_gold = blue if our_team_id == 100 else red
            them_gold = red if our_team_id == 100 else blue
            gold.append({"t": timestamp_s, "us": us_gold, "them": them_gold, "diff": us_gold - them_gold})

        for event_index, event in enumerate(frame.get("events") or []):
            etype = event.get("type")
            event_ms = int(event.get("timestamp") or timestamp_ms)
            event_s = event_ms / 1000.0
            pid = event.get("killerId") or event.get("creatorId")
            actor = by_pid.get(int(pid)) if str(pid or "").isdigit() and int(pid) > 0 else None
            actor_team = actor.get("team") if actor else "unknown"
            canonical = None
            detail = None

            if etype == "CHAMPION_KILL":
                victim = by_pid.get(int(event.get("victimId") or 0))
                canonical = "KILL"
                detail = f"{actor.get('role') if actor else 'Unknown'} killed {victim.get('role') if victim else 'unknown player'}"
            elif etype == "ELITE_MONSTER_KILL":
                monster = event.get("monsterType")
                canonical = {"DRAGON": "DRAGON_KILL", "RIFTHERALD": "HERALD_KILL", "BARON_NASHOR": "BARON_KILL"}.get(monster)
                if canonical:
                    detail = event.get("monsterSubType") or monster
            elif etype == "BUILDING_KILL" and event.get("buildingType") == "TOWER_BUILDING":
                canonical = "TOWER_DESTROYED"
                destroyed_team = int(event.get("teamId") or 0)
                actor_team = _team_side(200 if destroyed_team == 100 else 100, our_team_id) if destroyed_team in (100, 200) else actor_team
                lane_raw = (event.get("laneType") or "").replace("_LANE", "").lower()
                lane = {"top": "Top", "mid": "Mid", "bot": "Bot"}.get(lane_raw, lane_raw.title())
                tier = "outer" if event.get("towerType") == "OUTER_TURRET" else str(event.get("towerType") or "unknown").lower()
                detail = f"{lane} {tier} tower"
            elif etype == "WARD_PLACED":
                canonical = "WARD_PLACED"
                detail = f"Ward placed by {actor.get('role') if actor else 'unknown player'}"
            elif etype == "WARD_KILL":
                canonical = "WARD_KILLED"
                detail = f"Ward cleared by {actor.get('role') if actor else 'unknown player'}"

            if canonical:
                eid = f"riot:{match_id}:{event_ms}:{frame_index}:{event_index}"
                events.append({
                    "id": eid,
                    "t": event_s,
                    "timestampMs": event_ms,
                    "type": canonical,
                    "team": actor_team,
                    "actorParticipantId": actor.get("participantId") if actor else None,
                    "actorRole": actor.get("role") if actor else None,
                    "victimParticipantId": event.get("victimId"),
                    "lane": lane if canonical == "TOWER_DESTROYED" else None,
                    "tier": tier if canonical == "TOWER_DESTROYED" else None,
                    "detail": detail,
                    "sourceEventType": etype,
                    "sourceFrame": frame_index,
                })
                event_counts[canonical] = event_counts.get(canonical, 0) + 1

    frame_times.sort()
    intervals = [b - a for a, b in zip(frame_times, frame_times[1:]) if b > a]
    typical_interval = sorted(intervals)[len(intervals) // 2] if intervals else None
    max_gap = max(intervals) if intervals else None
    duration_s = float(info.get("gameDuration") or 0)
    last_frame_s = (max(frame_times) / 1000.0) if frame_times else 0.0
    # Riot timeline frames are typically minute-spaced. A completed timeline's
    # final frame may be up to roughly one frame before gameDuration.
    first_frame_s = (min(frame_times) / 1000.0) if frame_times else 0.0
    timeline_reaches_end = bool(duration_s and last_frame_s >= max(0.0, duration_s - 90.0))
    # A late final frame alone is not enough: a missing middle section could hide events.
    event_timeline_complete = bool(
        timeline_reaches_end
        and first_frame_s <= 60.0
        and (max_gap is None or max_gap <= 90_000)
    )
    if not timeline_reaches_end:
        issues.append("Timeline does not demonstrably reach the match end; absence-based findings must remain not assessable")
    if max_gap is not None and max_gap > 90_000:
        issues.append(f"Timeline frame gap of {max_gap / 1000:.0f}s exceeds the 90s completeness threshold")
    if missing_position_frames:
        issues.append(f"{missing_position_frames} frame(s) have incomplete participant snapshots")

    coverage = {
        "events": sorted(event_counts),
        # Riot Match-V5 timeline is a completed-match event feed. Only declare
        # absence-based event coverage when the fetched timeline reaches the end.
        "eventTypesCovered": (["KILL", "DRAGON_KILL", "TOWER_DESTROYED", "HERALD_KILL", "BARON_KILL", "WARD_PLACED", "WARD_KILLED"] if event_timeline_complete else []),
        "eventTimelineComplete": event_timeline_complete,
        "firstFrameSeconds": first_frame_s,
        "positionSnapshots": len(positions),
        "expectedPositionSnapshots": len(frames) * 10,
        "positionCoverageRatio": round(len(positions) / max(1, len(frames) * 10), 4),
        "timelineReachesEnd": timeline_reaches_end,
        "frameCount": len(frames),
        "typicalFrameIntervalSeconds": typical_interval,
        "maxFrameGapSeconds": max_gap,
        "limitations": ["Riot Match-V5 timeline positions are sparse snapshots (commonly about once per minute); they do not prove continuous movement or fast rotations."],
    }

    return {
        "matchId": str(match_id or "unknown"),
        "gameVersion": info.get("gameVersion"),
        "gameDuration": duration_s,
        "mapId": info.get("mapId"),
        "queueId": info.get("queueId"),
        "ourTeamId": our_team_id,
        "teams": team_names,
        "players": players,
        "identitySource": "match_details" if bool(info.get("participants")) else "participant_order_fallback",
        "rolesValidated": len(players) == 10 and all(p.get("role") != "Unknown" for p in players),
        "events": sorted(events, key=lambda e: (e["t"], e["id"])),
        "positions": sorted(positions, key=lambda p: (p["t"], p["participantId"])),
        "gold": gold,
        "coverage": coverage,
        "issues": issues,
        "sourceFormat": "riot-match-v5+timeline-v5",
        "sourceAuthenticated": False,
        "complete": False,
    }
