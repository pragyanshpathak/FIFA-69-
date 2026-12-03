import copy
import datetime as dt
import io
import unittest
from contextlib import redirect_stdout
from unittest.mock import patch

from textual.app import App
from textual.widgets import Select

from prag_game import manager_mode_career_3 as mm
from prag_game.tui import helpers
from prag_game.tui.manager_career import ManagerDashboardScreen


class _DashboardTestApp(App):
    """Minimal Textual host app for mounting ManagerDashboardScreen directly."""

    def __init__(self, career_data: dict) -> None:
        super().__init__()
        self._career_data = career_data

    def on_mount(self) -> None:
        self.push_screen(ManagerDashboardScreen(self._career_data))


class ManagerCrashRegressionTests(unittest.TestCase):
    def setUp(self) -> None:
        self._saved_squads = copy.deepcopy(mm.real_squads)

    def tearDown(self) -> None:
        mm.real_squads.clear()
        mm.real_squads.update(self._saved_squads)

    # ------------------------------------------------------------------
    # C4: Float-rating rollover crash
    # ------------------------------------------------------------------
    def test_c4_match_performance_keeps_int_rating_and_season_growth_succeeds(self) -> None:
        scorer = {"name": "Test Scorer", "position": "ST", "rating": 84, "age": 22, "potential": 90}
        assister = {"name": "Test Creator", "position": "CAM", "rating": 80, "age": 21, "potential": 88}

        # Single goal + assist should never turn ratings into floats
        mm.process_match_performance(scorer, assister)
        self.assertIsInstance(scorer["rating"], int)
        self.assertIsInstance(assister["rating"], int)
        self.assertEqual(scorer["rating"], 84)
        self.assertAlmostEqual(scorer["form_bonus"], 0.1, places=4)
        self.assertEqual(assister["rating"], 80)
        self.assertAlmostEqual(assister["form_bonus"], 0.05, places=4)

        # 9 more goals => 10 total => +1 integer rating promotion
        for _ in range(9):
            mm.process_match_performance(scorer, None)
        self.assertIsInstance(scorer["rating"], int)
        self.assertEqual(scorer["rating"], 85)
        self.assertAlmostEqual(scorer["form_bonus"], 0.0, places=4)

        # Cap at 99
        elite = {"name": "Elite", "position": "ST", "rating": 99, "age": 26, "potential": 99}
        for _ in range(12):
            mm.process_match_performance(elite, None)
        self.assertIsInstance(elite["rating"], int)
        self.assertEqual(elite["rating"], 99)

        # Season growth after match performance (and with legacy float ratings) must not raise ValueError
        legacy_float = {"name": "Legacy Float", "position": "CM", "rating": 85.1, "age": 20, "potential": 86}
        legacy_decline = {"name": "Veteran Float", "position": "CB", "rating": 82.7, "age": 33, "potential": 80}
        squad = [scorer, assister, elite, legacy_float, legacy_decline]

        with redirect_stdout(io.StringIO()):
            for _ in range(25):
                updated, _updates = mm.apply_season_growth(copy.deepcopy(squad), "Arsenal", "Premier League")
                for p in updated:
                    self.assertIsInstance(p["rating"], int)
                    self.assertGreaterEqual(p["rating"], 50)

    # ------------------------------------------------------------------
    # C9: Infinite loops on <11-player clubs & 1-team leagues
    # ------------------------------------------------------------------
    def test_c9_initialize_formation_terminates_on_7_player_squad(self) -> None:
        small_squad = [
            {"name": f"Player {i}", "position": pos, "rating": 70 + i}
            for i, pos in enumerate(["GK", "CB", "LB", "CM", "CM", "LW", "ST"])
        ]

        # Auto mode
        res_auto = mm.initialize_formation(copy.deepcopy(small_squad), "4-3-3", user_control=False)
        starters_auto = [p for p in res_auto if p.get("is_starting")]
        self.assertEqual(len(starters_auto), 7)

        # User-control mode must break cleanly after 7 players instead of looping forever
        with patch("builtins.input", side_effect=["1"] * 7), redirect_stdout(io.StringIO()):
            res_manual = mm.initialize_formation(copy.deepcopy(small_squad), "4-3-3", user_control=True)
        starters_manual = [p for p in res_manual if p.get("is_starting")]
        self.assertEqual(len(starters_manual), 7)

    def test_c9_sell_squad_player_in_single_team_league_finds_external_buyer(self) -> None:
        # Use a real 1-team league from real_squads (or ensure it has >11 players)
        single_leagues = [lg for lg, clubs in mm.real_squads.items() if len(clubs) == 1]
        self.assertTrue(single_leagues, "Expected at least one 1-team league in real_squads")
        league = single_leagues[0]
        club = next(iter(mm.real_squads[league].keys()))
        squad = mm.real_squads[league][club]
        while len(squad) <= 12:
            squad.append({"name": f"Extra {len(squad)}", "position": "CM", "rating": 70, "age": 22, "potential": 75})
        target_name = squad[-1]["name"]

        ok, new_budget, msg = helpers.sell_squad_player(squad, 50.0, club, league, target_name)
        self.assertTrue(ok)
        self.assertGreater(new_budget, 50.0)
        self.assertNotIn(f"to {club}", msg)
        # Verify the sold player was placed onto some other club's roster
        found_elsewhere = any(
            p["name"] == target_name
            for lg, clubs in mm.real_squads.items()
            for team, roster in clubs.items()
            if team != club
            for p in roster
        )
        self.assertTrue(found_elsewhere)

    def test_c9_transfer_market_sell_in_single_team_league_does_not_hang(self) -> None:
        single_leagues = [lg for lg, clubs in mm.real_squads.items() if len(clubs) == 1]
        league = single_leagues[0]
        club = next(iter(mm.real_squads[league].keys()))
        squad = mm.real_squads[league][club]
        for p in squad:
            p.setdefault("age", 24)
            p.setdefault("potential", p["rating"] + 2)
        orig_len = len(squad)
        # Option 2 (Sell), player 1, accept AI offer ('y')
        with patch("builtins.input", side_effect=["2", "1", "y"]), redirect_stdout(io.StringIO()):
            updated_squad, new_budget = mm.transfer_market(squad, 50.0, club, league)
        self.assertEqual(len(updated_squad), orig_len - 1)
        self.assertGreater(new_budget, 50.0)

    # ------------------------------------------------------------------
    # C10: ZeroDivisionError & KeyError crash guards
    # ------------------------------------------------------------------
    def test_c10_simulate_detailed_match_empty_and_zero_rating_teams(self) -> None:
        mm.real_squads["_TestLeague"] = {
            "_EmptyHome": [],
            "_EmptyAway": [],
            "_ZeroHome": [{"name": "Zero A", "position": "ST", "rating": 0}],
            "_ZeroAway": [{"name": "Zero B", "position": "ST", "rating": 0}],
        }
        with patch.object(mm.time, "sleep", lambda *_a, **_kw: None), patch("builtins.input", return_value=""), redirect_stdout(io.StringIO()):
            hg1, ag1 = mm.simulate_detailed_match("_EmptyHome", "_EmptyAway")
            hg2, ag2 = mm.simulate_detailed_match("_ZeroHome", "_ZeroAway")
        self.assertEqual((hg1, ag1), (0, 0))
        self.assertIsInstance(hg2, int)
        self.assertIsInstance(ag2, int)

    def test_c10_display_squad_empty_does_not_divide_by_zero(self) -> None:
        with redirect_stdout(io.StringIO()):
            mm.display_squad([])

    def test_c10_negotiate_transfer_and_handle_request_reject_non_positive_offers(self) -> None:
        league = "Premier League"
        club = next(iter(mm.real_squads[league].keys()))
        squad = copy.deepcopy(mm.real_squads[league][club])
        for p in squad:
            p.setdefault("age", 24)
            p.setdefault("potential", p["rating"] + 2)
        orig_len = len(squad)

        # Selling counter-offer of 0 then -5 then exit ('7') must not raise ZeroDivisionError
        inputs = ["2", "1", "n", "0", "2", "1", "n", "-5", "7"]
        with patch("builtins.input", side_effect=inputs), redirect_stdout(io.StringIO()):
            res_squad, _budget = mm.transfer_market(squad, 100.0, club, league)
        self.assertEqual(len(res_squad), orig_len)

        # handle_transfer_request counter-offer of 0 then -5 then mark not for sale ('4')
        player = squad[0]
        with patch("builtins.input", side_effect=["3", "0", "3", "-5", "4"]), redirect_stdout(io.StringIO()):
            accepted, fee = mm.handle_transfer_request(player, "Real Madrid", squad, club)
        self.assertFalse(accepted)
        self.assertEqual(fee, 0)

    def test_c10_simulate_penalty_shootout_empty_dicts_no_keyerror(self) -> None:
        with patch.object(mm.time, "sleep", lambda *_a, **_kw: None), redirect_stdout(io.StringIO()):
            winner = mm.simulate_penalty_shootout("_NoSquadHome", "_NoSquadAway", {}, {})
        self.assertIn(winner, ("_NoSquadHome", "_NoSquadAway"))

    def test_c10_champions_league_league_lookup_resolves_serie_a(self) -> None:
        self.assertEqual(mm._resolve_league_key("Serie A"), "Serie A Enilive")
        captured: list[list[str]] = []

        def _fake_play(qualified, managed):
            captured.append(list(qualified))
            return qualified[0]

        with patch.object(mm, "play_champions_league", side_effect=_fake_play):
            champ = mm.start_champions_league("Arsenal")
        self.assertTrue(captured)
        self.assertEqual(len(captured[0]), 32)
        self.assertEqual(champ, captured[0][0])

    # ------------------------------------------------------------------
    # C11: Winter-break double-bookings & season-rollover deadlocks
    # ------------------------------------------------------------------
    def test_c11_round_robin_premier_league_zero_double_bookings(self) -> None:
        clubs = list(mm.real_squads["Premier League"].keys())
        fixtures = mm._career_round_robin(clubs, dt.date(2026, 8, 15), "Premier League", 2026)
        self.assertEqual(len(fixtures), len(clubs) * (len(clubs) - 1))

        seen_club_dates: set[tuple[str, str]] = set()
        for f in fixtures:
            d = dt.date.fromisoformat(f["date"])
            # Winter pause respected: no league match in Dec 20..31
            self.assertFalse(d.month == 12 and d.day >= 20, f"Fixture scheduled in winter break: {f}")
            for team in (f["home"], f["away"]):
                key = (f["date"], team)
                self.assertNotIn(key, seen_club_dates, f"Double-booking for {team} on {f['date']}")
                seen_club_dates.add(key)

    def test_c11_career_advance_blocks_skipping_unplayed_managed_fixture_and_overdue_resolves(self) -> None:
        state = mm._career_new_state("Premier League", "Arsenal", 2026)
        first_managed = mm._career_next_fixture(state)
        self.assertIsNotNone(first_managed)
        match_date = first_managed["date"]

        # Place calendar on matchday and try to advance 1 day -> must NOT advance past unplayed fixture
        state["current_date"] = match_date
        with redirect_stdout(io.StringIO()):
            mm._career_advance(state, 1)
        self.assertEqual(state["current_date"], match_date)
        self.assertEqual(first_managed["status"], "scheduled")

        # Even if a legacy save already has current_date > fixture date, _career_process_date resolves it
        state["current_date"] = (dt.date.fromisoformat(match_date) + dt.timedelta(days=3)).isoformat()
        overdue = mm._career_overdue_managed_fixtures(state)
        self.assertIn(first_managed, overdue)
        with patch("builtins.input", return_value="2"), redirect_stdout(io.StringIO()):
            ok = mm._career_process_date(state, play_managed=True)
        self.assertTrue(ok)
        self.assertEqual(first_managed["status"], "played")

    def test_c11_ai_only_remaining_fixtures_do_not_deadlock_rollover(self) -> None:
        career_data = helpers.create_new_manager_career("Premier League", "Arsenal")
        state = career_data["career_state"]
        # Mark all fixtures played except one future AI cup final
        for f in state["fixtures"]:
            f["status"] = "played"
            f["home_goals"] = 1
            f["away_goals"] = 0
        ai_final_date = (dt.date.fromisoformat(state["current_date"]) + dt.timedelta(days=2)).isoformat()
        state["fixtures"].append({
            "id": "DOM-2026-FINAL",
            "competition": "Domestic Cup",
            "date": ai_final_date,
            "home": "Chelsea",
            "away": "Liverpool",
            "status": "scheduled",
            "home_goals": None,
            "away_goals": None,
            "round": 99,
            "knockout": True,
        })
        state["cup_round"] = 99
        state["cup_byes"] = []

        self.assertIsNone(mm._career_next_fixture(state))
        nxt_any = mm._career_next_any_fixture(state)
        self.assertIsNotNone(nxt_any)
        self.assertEqual(nxt_any["id"], "DOM-2026-FINAL")

        # Advance 2 days via _career_advance (no managed match => no input prompt)
        with redirect_stdout(io.StringIO()):
            mm._career_advance(state, 2)
        self.assertTrue(all(f["status"] == "played" for f in state["fixtures"]))

        # Rollover succeeds cleanly into next season
        updates = helpers.check_and_rollover_season(career_data)
        self.assertIsNotNone(updates)
        self.assertEqual(career_data["career_state"]["season_year"], 2027)


class ManagerCrashTuiTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self._saved_squads = copy.deepcopy(mm.real_squads)

    def tearDown(self) -> None:
        mm.real_squads.clear()
        mm.real_squads.update(self._saved_squads)

    async def test_c5_mount_dashboard_with_extended_and_unknown_formations(self) -> None:
        career_data = helpers.create_new_manager_career("Premier League", "Arsenal")
        career_data["formation"] = "4-3-3 Holding"
        app = _DashboardTestApp(career_data)
        async with app.run_test(size=(140, 45)) as pilot:
            await pilot.pause()
            sel = app.screen.query_one("#sq-formation-select", Select)
            self.assertEqual(sel.value, "4-3-3 Holding")

        # Unknown formation falls back cleanly to FORMATIONS[0] without InvalidSelectValueError
        career_data_bad = helpers.create_new_manager_career("Premier League", "Arsenal")
        career_data_bad["formation"] = "2-2-6 Invalid"
        app_bad = _DashboardTestApp(career_data_bad)
        async with app_bad.run_test(size=(140, 45)) as pilot:
            await pilot.pause()
            sel_bad = app_bad.screen.query_one("#sq-formation-select", Select)
            self.assertEqual(sel_bad.value, mm.FORMATIONS[0])
            self.assertEqual(career_data_bad["formation"], mm.FORMATIONS[0])

    async def test_c11_tui_overdue_and_ai_remaining_rollover(self) -> None:
        career_data = helpers.create_new_manager_career("Premier League", "Arsenal")
        state = career_data["career_state"]
        # Leave 1 overdue managed fixture and 1 future AI fixture
        for f in state["fixtures"]:
            f["status"] = "played"
            f["home_goals"] = 1
            f["away_goals"] = 0
        state["current_date"] = "2026-08-20"
        overdue_managed = {
            "id": "PL-2026-OVERDUE",
            "competition": "Premier League",
            "date": "2026-08-15",
            "home": "Arsenal",
            "away": "Chelsea",
            "status": "scheduled",
            "home_goals": None,
            "away_goals": None,
            "round": 1,
        }
        future_ai = {
            "id": "PL-2026-AI",
            "competition": "Premier League",
            "date": "2026-08-22",
            "home": "Chelsea",
            "away": "Liverpool",
            "status": "scheduled",
            "home_goals": None,
            "away_goals": None,
            "round": 2,
        }
        state["fixtures"].extend([overdue_managed, future_ai])

        app = _DashboardTestApp(career_data)
        async with app.run_test(size=(140, 45)) as pilot:
            await pilot.pause()
            # Quick-sim resolves the overdue managed fixture
            await pilot.click("#btn-play-quick")
            await pilot.pause()
            self.assertEqual(overdue_managed["status"], "played")

            # Advance-to-next advances to remaining AI fixture and triggers season rollover
            await pilot.click("#btn-adv-next")
            await pilot.pause()
            self.assertEqual(career_data["career_state"]["season_year"], 2027)


if __name__ == "__main__":
    unittest.main()
