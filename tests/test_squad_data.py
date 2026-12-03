import json
import unittest

from prag_game import real_squads as rs_compat
from prag_game import squad_data


class SquadDataTests(unittest.TestCase):
    def test_loader_returns_fresh_dicts_and_matches_shim(self):
        first = squad_data.load_real_squads()
        second = squad_data.load_real_squads()
        self.assertIsNot(first, second)
        self.assertEqual(first, second)
        self.assertEqual(rs_compat.real_squads, first)

        # Mutating one copy does not affect subsequent loads
        first["Premier League"]["Liverpool"][0]["rating"] = 1
        self.assertNotEqual(second["Premier League"]["Liverpool"][0]["rating"], 1)

    def test_schema_types_and_no_empty_csv_columns(self):
        raw = json.loads(squad_data.SQUADS_JSON_PATH.read_text(encoding="utf-8"))
        self.assertGreaterEqual(len(raw), 45)
        seen_pids: set[int] = set()
        for lg, clubs in raw.items():
            self.assertIsInstance(lg, str)
            self.assertIsInstance(clubs, dict)
            for cl, players in clubs.items():
                self.assertIsInstance(cl, str)
                self.assertIsInstance(players, list)
                self.assertGreater(len(players), 0, f"Empty club {lg}/{cl}")
                for p in players:
                    self.assertIsInstance(p["name"], str)
                    self.assertTrue(p["name"])
                    self.assertIsInstance(p["position"], str)
                    self.assertIsInstance(p["rating"], int)
                    self.assertIsInstance(p["age"], int)
                    self.assertIsInstance(p["potential"], int)
                    self.assertNotIn("height_cm", p)
                    self.assertNotIn("weight_kg", p)
                    if "player_id" in p:
                        pid = p["player_id"]
                        self.assertIsInstance(pid, int)
                        self.assertNotIn(pid, seen_pids)
                        seen_pids.add(pid)
                        self.assertIsInstance(p["attributes"], dict)
                        self.assertEqual(p["edition"], "fc27")
                        self.assertEqual(p["snapshot_date"], "2026-09-12")

    def test_fc27_players_and_premier_league_promotions(self):
        data = squad_data.load_real_squads()
        pl = data["Premier League"]
        self.assertEqual(len(pl), 20)
        for promoted in ("Ipswich", "Coventry City", "Hull City"):
            self.assertIn(promoted, pl)
        for relegated in ("Burnley", "West Ham", "Wolves"):
            self.assertNotIn(relegated, pl)
            self.assertIn(relegated, data["EFL Championship"])

        rm_names = {p["name"]: p for p in data["LALIGA EA SPORTS"]["Real Madrid"]}
        self.assertIn("Kylian Mbappé", rm_names)
        self.assertEqual(rm_names["Kylian Mbappé"]["player_id"], 231747)
        self.assertEqual(rm_names["Kylian Mbappé"]["nationality"], "France")

        mc_names = {p["name"]: p for p in data["Premier League"]["Manchester City"]}
        self.assertIn("Erling Haaland", mc_names)
        self.assertEqual(mc_names["Erling Haaland"]["player_id"], 239085)

        liv_names = {p["name"]: p for p in data["Premier League"]["Liverpool"]}
        self.assertIn("Virgil van Dijk", liv_names)
        self.assertEqual(liv_names["Virgil van Dijk"]["edition"], "fc27")

        trab_names = {p["name"]: p for p in data["Trendyol Süper Lig"]["Trabzonspor"]}
        self.assertIn("Mohamed Salah", trab_names)
        self.assertEqual(trab_names["Mohamed Salah"]["player_id"], 209331)
        self.assertEqual(trab_names["Mohamed Salah"]["edition"], "fc27")


if __name__ == "__main__":
    unittest.main()
