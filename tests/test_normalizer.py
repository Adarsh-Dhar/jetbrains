import unittest
from backend.normalizer import normalize_riot_match
from backend.evaluator import evaluate_route, detect_grouping


def fixture():
    participants = []
    puuids = []
    for pid in range(1, 11):
        puuid = f"puuid-{pid}"
        puuids.append(puuid)
        participants.append({
            "participantId": pid,
            "puuid": puuid,
            "teamId": 100 if pid <= 5 else 200,
            "teamPosition": ["TOP", "JUNGLE", "MIDDLE", "BOTTOM", "UTILITY"][(pid - 1) % 5],
            "championName": f"Champion{pid}",
            "riotIdGameName": f"Player{pid}",
        })
    frames = []
    for minute in range(3):
        states = {}
        for pid in range(1, 11):
            states[str(pid)] = {
                "totalGold": 500 + minute * 100 + (50 if pid <= 5 else 0),
                "position": {"x": 5000 + pid * 100, "y": 6000 + pid * 80},
            }
        events = []
        if minute == 1:
            events = [
                {"type": "CHAMPION_KILL", "timestamp": 65000, "killerId": 2, "victimId": 7},
                {"type": "ELITE_MONSTER_KILL", "timestamp": 70000, "killerId": 2, "monsterType": "DRAGON", "monsterSubType": "INFERNAL_DRAGON"},
                {"type": "WARD_PLACED", "timestamp": 71000, "creatorId": 5},
                {"type": "BUILDING_KILL", "timestamp": 72000, "killerId": 4, "teamId": 200, "buildingType": "TOWER_BUILDING", "laneType": "BOT_LANE", "towerType": "OUTER_TURRET"},
            ]
        frames.append({"timestamp": minute * 60000, "participantFrames": states, "events": events})
    match = {
        "metadata": {"matchId": "NA1_123456"},
        "info": {
            "gameDuration": 120,
            "gameVersion": "16.1.1",
            "mapId": 11,
            "participants": participants,
            "teams": [{"teamId": 100, "teamName": "Blue Team"}, {"teamId": 200, "teamName": "Red Team"}],
        },
    }
    timeline = {"metadata": {"matchId": "NA1_123456", "participants": puuids}, "info": {"frames": frames}}
    return match, timeline


class NormalizerTests(unittest.TestCase):
    def test_maps_players_roles_and_team_sides(self):
        match, timeline = fixture()
        result = normalize_riot_match(match, timeline, "Blue")
        self.assertEqual(len(result["players"]), 10)
        self.assertEqual(result["players"][0]["role"], "Top")
        self.assertEqual(result["players"][1]["role"], "Jungle")
        self.assertEqual(result["players"][4]["role"], "Support")
        self.assertEqual(result["players"][0]["team"], "us")
        self.assertEqual(result["players"][9]["team"], "them")

    def test_events_and_coordinates_are_normalized(self):
        match, timeline = fixture()
        result = normalize_riot_match(match, timeline, "Blue")
        types = {e["type"] for e in result["events"]}
        self.assertIn("KILL", types)
        self.assertIn("DRAGON_KILL", types)
        self.assertIn("TOWER_DESTROYED", types)
        self.assertIn("WARD_PLACED", types)
        self.assertEqual(len(result["positions"]), 30)
        self.assertTrue(all(0 <= p["x"] <= 1 and 0 <= p["y"] <= 1 for p in result["positions"]))
        self.assertFalse(result["sourceAuthenticated"])

    def test_timeline_coverage_is_explicit(self):
        match, timeline = fixture()
        result = normalize_riot_match(match, timeline, "Blue")
        self.assertTrue(result["coverage"]["timelineReachesEnd"])
        timeline["info"]["frames"] = timeline["info"]["frames"][:1]
        result = normalize_riot_match(match, timeline, "Blue")
        self.assertFalse(result["coverage"]["timelineReachesEnd"])
        self.assertTrue(any("does not demonstrably reach" in issue for issue in result["issues"]))

    def test_missing_middle_frame_blocks_absence_based_coverage(self):
        match, timeline = fixture()
        timeline["info"]["frames"] = [timeline["info"]["frames"][0], timeline["info"]["frames"][2]]
        result = normalize_riot_match(match, timeline, "Blue")
        self.assertTrue(result["coverage"]["timelineReachesEnd"])
        self.assertFalse(result["coverage"]["eventTimelineComplete"])
        self.assertEqual(result["coverage"]["eventTypesCovered"], [])


class EvaluatorTests(unittest.TestCase):
    def test_route_is_strictly_limited_to_window(self):
        positions = [
            {"t": 60, "team": "us", "role": "Jungle", "x": .67, "y": .30},
            {"t": 300, "team": "us", "role": "Jungle", "x": .67, "y": .30},
            {"t": 420, "team": "us", "role": "Jungle", "x": .60, "y": .40},
        ]
        result = evaluate_route(positions, ["Dragon pit", "Bot river"], 5, 8)
        self.assertEqual([m["zone"] for m in result["matched"]], ["Dragon pit", "Bot river"])
        result = evaluate_route(positions, ["Dragon pit"], 2, 3)
        self.assertEqual(result["matched"], [])
        self.assertEqual(len(result["missing"]), 1)

    def test_grouping_window(self):
        positions = [
            {"t": 120, "team": "us", "role": r, "participantId": i, "x": .5 + i*.002, "y": .5}
            for i, r in enumerate(["Top", "Jungle", "Mid"], 1)
        ] + [{"t": 600, "team": "us", "role": "Top", "participantId": 1, "x": .5, "y": .5}]
        self.assertEqual(len(detect_grouping(positions, 1, 3)), 1)
        self.assertEqual(len(detect_grouping(positions, 5, 7)), 0)


if __name__ == "__main__":
    unittest.main()
