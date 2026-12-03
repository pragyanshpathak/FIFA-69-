import os
import tempfile
import unittest
from unittest import mock

from textual.widgets import DataTable, Select, Static

from prag_game import stadiums as st
from prag_game.tui.app import FootballApp
from prag_game.tui.manager_career import BuyPlayerModal, ManagerDashboardScreen, ManagerSetupScreen
from prag_game.tui.player_career import PlayerCareerScreen, PlayerCareerSetupScreen, QuickMatchScreen


class TextualPilotTests(unittest.IsolatedAsyncioTestCase):
    async def test_main_menu_and_quick_match(self):
        app = FootballApp()
        async with app.run_test() as pilot:
            await pilot.pause()
            self.assertTrue(await pilot.click("#menu-quick"))
            await pilot.pause()
            self.assertIsInstance(app.screen, QuickMatchScreen)
            result_text = str(app.screen.query_one("#qm-result", Static).render())
            self.assertIn("Player 1", result_text)
            self.assertTrue(await pilot.click("#qm-play"))
            await pilot.pause()
            self.assertTrue(await pilot.click("#qm-back"))
            await pilot.pause()

    async def test_player_career_flow(self):
        app = FootballApp()
        with tempfile.TemporaryDirectory() as tmpdir:
            save_path = os.path.join(tmpdir, "test_pc.json")
            with mock.patch.dict(os.environ, {"PRAG_GAME_SAVE_DIR": tmpdir}):
                async with app.run_test(size=(120, 40)) as pilot:
                    await pilot.pause()
                    self.assertTrue(await pilot.click("#menu-player"))
                    await pilot.pause()
                    self.assertIsInstance(app.screen, PlayerCareerSetupScreen)
                    app.screen.query_one("#pc-save-name").value = "test_pc.json"
                    self.assertTrue(await pilot.click("#pc-start-btn"))
                    await pilot.pause()
                    self.assertIsInstance(app.screen, PlayerCareerScreen)
                    self.assertTrue(await pilot.click("#pc-sim-season"))
                    await pilot.pause()
                    self.assertTrue(os.path.exists(save_path))
                    self.assertEqual(len(app.screen.log1), 1)
                    self.assertTrue(await pilot.click("#pc-h2h"))
                    await pilot.pause()
                    self.assertTrue(await pilot.click("#pc-exit"))
                    await pilot.pause()
                    self.assertIsInstance(app.screen, PlayerCareerSetupScreen)

    async def test_manager_career_flow(self):
        app = FootballApp()
        async with app.run_test(size=(140, 45)) as pilot:
            await pilot.pause()
            self.assertTrue(await pilot.click("#menu-manager"))
            await pilot.pause()
            self.assertIsInstance(app.screen, ManagerSetupScreen)
            self.assertTrue(await pilot.click("#mm-start-btn"))
            await pilot.pause()
            self.assertIsInstance(app.screen, ManagerDashboardScreen)

            # Advance to next match and quick-simulate it
            self.assertTrue(await pilot.click("#btn-adv-next"))
            await pilot.pause()
            self.assertTrue(await pilot.click("#btn-play-quick"))
            await pilot.pause()

            # Switch tabs via real user clicks and verify post-click state changes
            self.assertTrue(await pilot.click("#--content-tab-tab-squad"))
            await pilot.pause()
            sq_table = app.screen.query_one("#sq-table", DataTable)
            self.assertGreater(sq_table.row_count, 10)

            self.assertTrue(await pilot.click("#--content-tab-tab-youth"))
            await pilot.pause()
            self.assertTrue(await pilot.click("#btn-ya-intake"))
            await pilot.pause()
            ya_table = app.screen.query_one("#ya-prospects-table", DataTable)
            self.assertGreater(ya_table.row_count, 0)

            self.assertTrue(await pilot.click("#--content-tab-tab-stadium"))
            await pilot.pause()
            stadium = st.get_or_create_stadium(app.screen.managed_team)
            orig_pitch = stadium.get("pitch_quality", 1)
            try:
                stadium["pitch_quality"] = min(int(orig_pitch), 4)
                pitch_before = int(stadium["pitch_quality"])
                budget_before = app.screen.budget
                self.assertTrue(await pilot.click("#st-up-pitch"))
                await pilot.pause()
                self.assertEqual(int(stadium["pitch_quality"]), pitch_before + 1)
                self.assertLess(app.screen.budget, budget_before)
            finally:
                stadium["pitch_quality"] = orig_pitch

            self.assertTrue(await pilot.click("#btn-exit"))
            await pilot.pause()
            self.assertIsInstance(app.screen, ManagerSetupScreen)

    async def test_sell_player_blank_select_guard(self):
        app = FootballApp()
        async with app.run_test(size=(140, 45)) as pilot:
            await pilot.pause()
            self.assertTrue(await pilot.click("#menu-manager"))
            await pilot.pause()
            self.assertTrue(await pilot.click("#mm-start-btn"))
            await pilot.pause()
            self.assertIsInstance(app.screen, ManagerDashboardScreen)

            self.assertTrue(await pilot.click("#--content-tab-tab-transfers"))
            await pilot.pause()
            sell_select = app.screen.query_one("#tr-sell-select", Select)
            self.assertIs(sell_select.value, Select.NULL)

            self.assertTrue(await pilot.click("#btn-sell-player"))
            await pilot.pause()

            messages = [n.message for n in app._notifications]
            self.assertIn("Select a player to sell.", messages)
            self.assertNotIn("Player not found in squad.", messages)

    async def test_manager_toolbar_controls_on_screen_and_clickable(self):
        width, height = 140, 45
        tab_controls = [
            ("tab-transfers", ["#btn-buy-player"]),
            ("tab-youth", ["#btn-sc-hire", "#sc-region", "#btn-sc-assign", "#btn-sc-week", "#btn-sc-fire"]),
            ("tab-stadium", ["#st-rename-btn", "#st-shape-select", "#st-shape-btn", "#st-up-comp"]),
        ]
        app = FootballApp()
        async with app.run_test(size=(width, height)) as pilot:
            await pilot.pause()
            self.assertTrue(await pilot.click("#menu-manager"))
            await pilot.pause()
            self.assertTrue(await pilot.click("#mm-start-btn"))
            await pilot.pause()
            self.assertIsInstance(app.screen, ManagerDashboardScreen)

            for tab_id, selectors in tab_controls:
                self.assertTrue(await pilot.click(f"#--content-tab-{tab_id}"))
                await pilot.pause()

                # Verify every widget in this tab's toolbars fits inside 140x45
                pane = app.screen.query_one(f"#{tab_id}")
                for widget in pane.query(".toolbar > *"):
                    r = widget.region
                    self.assertGreaterEqual(r.x, 0, f"{widget.id} x<0: {r}")
                    self.assertGreaterEqual(r.y, 0, f"{widget.id} y<0: {r}")
                    self.assertLessEqual(r.right, width, f"{widget.id} right>{width}: {r}")
                    self.assertLessEqual(r.bottom, height, f"{widget.id} bottom>{height}: {r}")
                    self.assertGreater(r.width, 1, f"{widget.id} squished width: {r}")
                    self.assertGreater(r.height, 0, f"{widget.id} zero height: {r}")

                # Verify every previously off-screen control is clickable
                for selector in selectors:
                    widget = app.screen.query_one(selector)
                    if isinstance(widget, Select):
                        self.assertTrue(
                            await pilot.click(f"{selector} SelectCurrent"),
                            f"Failed to click {selector}",
                        )
                        await pilot.pause()
                        self.assertTrue(widget.expanded, f"{selector} did not expand on click")
                        await pilot.press("escape")
                        await pilot.pause()
                        self.assertFalse(widget.expanded, f"{selector} did not collapse on escape")
                    else:
                        self.assertTrue(await pilot.click(selector), f"Failed to click {selector}")
                        await pilot.pause()
                        if selector == "#btn-buy-player" and isinstance(app.screen, BuyPlayerModal):
                            self.assertTrue(await pilot.click("#bp-cancel"))
                            await pilot.pause()
                    self.assertIsInstance(app.screen, ManagerDashboardScreen)


if __name__ == "__main__":
    unittest.main()
