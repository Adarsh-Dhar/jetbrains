"""Window-bounded tactical play evaluation primitives."""
from __future__ import annotations
from math import hypot
from typing import Any

# These are analysis anchors for a schematic overlay, not game-object hitboxes.
ZONES = {
    "Dragon pit": (0.67, 0.30), "Baron pit": (0.33, 0.70),
    "Top lane": (0.12, 0.88), "Mid lane": (0.50, 0.50), "Bot lane": (0.88, 0.12),
    "Top river": (0.40, 0.60), "Bot river": (0.60, 0.40),
    "Blue top jungle": (0.25, 0.55), "Blue bot jungle": (0.52, 0.25),
    "Red top jungle": (0.48, 0.75), "Red bot jungle": (0.75, 0.45),
}


def evaluate_route(positions: list[dict[str, Any]], route: list[str], start_minute: float,
                   end_minute: float, team: str = "us", role: str = "Jungle",
                   tolerance: float = 0.16) -> dict[str, Any]:
    """Match ordered route anchors only inside the configured play time window.

    With sparse one-minute Match-V5 snapshots this returns sample observations,
    never proof of continuous path traversal.
    """
    start_s, end_s = start_minute * 60, end_minute * 60
    if end_s <= start_s:
        raise ValueError("The play time window must have end > start")
    samples = sorted((p for p in positions if p.get("team") == team and p.get("role") == role
                      and start_s <= float(p.get("t", -1)) <= end_s), key=lambda p: p["t"])
    cursor = 0
    matched = []
    missing = []
    for zone_name in route:
        if zone_name not in ZONES:
            missing.append({"zone": zone_name, "reason": "unknown zone"})
            continue
        zx, zy = ZONES[zone_name]
        found = None
        for sample in samples[cursor:]:
            distance = hypot(float(sample["x"]) - zx, float(sample["y"]) - zy)
            if distance <= tolerance:
                found = (sample, distance)
                break
        if found:
            sample, distance = found
            matched.append({"zone": zone_name, "t": sample["t"], "distance": round(distance, 4),
                            "participantId": sample.get("participantId"), "playerId": sample.get("playerId")})
            cursor = samples.index(sample, cursor) + 1
        else:
            missing.append({"zone": zone_name, "reason": "not observed in samples within this play window"})
    return {
        "window": {"fromSeconds": start_s, "toSeconds": end_s},
        "samplesConsidered": len(samples),
        "matched": matched,
        "missing": missing,
        "assessment": "sampled_route_observations" if matched else "insufficient_position_observations",
        "limitation": "A match is based on sparse snapshots and does not prove continuous traversal or intent.",
    }


def detect_grouping(positions: list[dict[str, Any]], start_minute: float, end_minute: float,
                    team: str = "us", min_players: int = 3, radius: float = 0.13) -> list[dict[str, Any]]:
    """Find same-timestamp player clusters inside the selected play window."""
    start_s, end_s = start_minute * 60, end_minute * 60
    grouped: dict[float, list[dict[str, Any]]] = {}
    for p in positions:
        t = float(p.get("t", -1))
        if p.get("team") == team and start_s <= t <= end_s:
            grouped.setdefault(t, []).append(p)
    results = []
    for t, points in sorted(grouped.items()):
        best: list[dict[str, Any]] = []
        for center in points:
            cluster = [p for p in points if hypot(float(p["x"]) - float(center["x"]),
                                                  float(p["y"]) - float(center["y"])) <= radius]
            if len({p.get("participantId", p.get("role")) for p in cluster}) > len({p.get("participantId", p.get("role")) for p in best}):
                best = cluster
        if len({p.get("participantId", p.get("role")) for p in best}) >= min_players:
            results.append({"t": t, "players": sorted({p.get("role", "Unknown") for p in best}),
                            "participantIds": sorted({p.get("participantId") for p in best if p.get("participantId") is not None})})
    return results
