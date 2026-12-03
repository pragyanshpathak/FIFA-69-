import os
import tempfile
import unittest

from textual.widgets import DataTable, Static

from tui.app import FootballApp
from tui.manager_career import ManagerDashboardScreen, ManagerSetupScreen
from tui.player_career import PlayerCareerScreen, PlayerCareerSetupScreen, QuickMatchScreen


class TextualPilotTests(unittest.IsolatedAsyncioTestCase):
    async def test_main_menu_and_quick_match(self):
        app = FootballApp()
        async with app.run_test() as pilot:
            await pilot.pause()
            await pilot.click("#menu-quick")
            await pilot.pause()
            self.assertIsInstance(app.screen, QuickMatchScreen)
            result_text = str(app.screen.query_one("#qm-result", Static).render())
            self.assertIn("Player 1", result_text)
            await pilot.click("#qm-play")
            await pilot.pause()
            await pilot.click("#qm-back")
            await pilot.pause()

    async def test_player_career_flow(self):
        app = FootballApp()
        with tempfile.TemporaryDirectory() as tmpdir:
            save_path = os.path.join(tmpdir, "test_pc.json")
            async with app.run_test(size=(120, 40)) as pilot:
                await pilot.pause()
                await pilot.click("#menu-player")
                await pilot.pause()
                self.assertIsInstance(app.screen, PlayerCareerSetupScreen)
                app.screen.query_one("#pc-save-name").value = save_path
                await pilot.click("#pc-start-btn")
                await pilot.pause()
                self.assertIsInstance(app.screen, PlayerCareerScreen)
                await pilot.click("#pc-sim-season")
                await pilot.pause()
                self.assertTrue(os.path.exists(save_path))
                self.assertEqual(len(app.screen.log1), 1)
                await pilot.click("#pc-h2h")
                await pilot.pause()
                await pilot.click("#pc-exit")
                await pilot.pause()

    async def test_manager_career_flow(self):
        app = FootballApp()
        async with app.run_test(size=(140, 45)) as pilot:
            await pilot.pause()
            await pilot.click("#menu-manager")
            await pilot.pause()
            self.assertIsInstance(app.screen, ManagerSetupScreen)
            await pilot.click("#mm-start-btn")
            await pilot.pause()
            self.assertIsInstance(app.screen, ManagerDashboardScreen)

            # Advance to next match and quick-simulate it
            await pilot.click("#btn-adv-next")
            await pilot.pause()
            await pilot.click("#btn-play-quick")
            await pilot.pause()

            # Verify squad, youth, and stadium tabs & actions
            app.screen.query_one("#md-tabs").active = "tab-squad"
            await pilot.pause()
            sq_table = app.screen.query_one("#sq-table", DataTable)
            self.assertGreater(sq_table.row_count, 10)

            app.screen.query_one("#md-tabs").active = "tab-youth"
            await pilot.pause()
            await pilot.click("#btn-ya-intake")
            await pilot.pause()
            ya_table = app.screen.query_one("#ya-prospects-table", DataTable)
            self.assertGreater(ya_table.row_count, 0)

            app.screen.query_one("#md-tabs").active = "tab-stadium"
            await pilot.pause()
            await pilot.click("#st-up-pitch")
            await pilot.pause()

            await pilot.click("#btn-exit")
            await pilot.pause()


if __name__ == "__main__":
    unittest.main()
