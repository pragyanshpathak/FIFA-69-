import pathlib
import py_compile
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent


class SmokeTests(unittest.TestCase):
    def test_all_primary_modules_compile(self):
        pkg_files = sorted((ROOT / "src" / "prag_game").rglob("*.py"))
        self.assertGreater(len(pkg_files), 10)
        with tempfile.TemporaryDirectory() as tmpdir:
            for mod_path in pkg_files:
                rel = mod_path.relative_to(ROOT)
                with self.subTest(module=str(rel)):
                    cfile = pathlib.Path(tmpdir) / f"{rel.as_posix().replace('/', '_')}.pyc"
                    py_compile.compile(str(mod_path), cfile=str(cfile), doraise=True)

    def test_player_simulation_and_serialization(self):
        from prag_game import football

        p = football.Player("Test Striker")
        d = p.to_dict()
        restored = football.Player.from_dict(d)
        self.assertEqual(restored.name, "Test Striker")
        self.assertEqual(restored.pace, p.pace)
        self.assertEqual(restored.shooting, p.shooting)

        matches, goals, assists = p.simulate_match()
        self.assertGreaterEqual(matches, 3)
        self.assertGreaterEqual(goals, 0)
        self.assertGreaterEqual(assists, 0)

    def test_stadium_persistence_and_team_normalization(self):
        from prag_game import manager_mode_career_3 as mm
        from prag_game import stadiums

        self.assertIn("Man Utd", stadiums.stadiums)
        try:
            custom = stadiums.get_or_create_stadium("Test FC")
            custom["name"] = "Test Arena"
            self.assertEqual(stadiums.get_or_create_stadium("Test FC")["name"], "Test Arena")
        finally:
            stadiums.stadiums.pop("Test FC", None)

        self.assertEqual(mm.normalize_team_name("Manchester United"), "Man Utd")
        self.assertEqual(mm.normalize_team_name("Tottenham Hotspur"), "Spurs")

    def test_career_calendar_round_robin(self):
        from prag_game import career_calendar

        teams = ["Alpha FC", "Beta FC", "Gamma FC", "Delta FC"]
        state = career_calendar.init_calendar_state(teams, "Test League", "Alpha FC", 2026)
        self.assertEqual(len(state["fixtures"]), 12)
        self.assertEqual(len(state["standings"]), 4)


if __name__ == "__main__":
    unittest.main()
