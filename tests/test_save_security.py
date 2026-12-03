import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

from rich.markup import escape as escape_markup
from rich.text import Text

from prag_game import football as fb
from prag_game import manager_mode_career_3 as mm
from prag_game import safe_io
from prag_game.paths import ASSETS_DIR
from prag_game.tui import helpers


class SaveNameSanitizationTests(unittest.TestCase):
    def test_valid_save_names_and_optional_json_suffix(self):
        self.assertEqual(safe_io.sanitize_save_name("career"), "career")
        self.assertEqual(safe_io.sanitize_save_name("career.json"), "career")
        self.assertEqual(safe_io.sanitize_save_name("My_Save-2026.JSON"), "My_Save-2026")
        self.assertEqual(safe_io.sanitize_save_name("a" * 64), "a" * 64)

    def test_rejects_path_traversal_and_absolute_paths(self):
        unsafe_inputs = [
            "../../evil.json",
            "..\\..\\evil.json",
            "/etc/passwd",
            r"C:\Windows\evil.json",
            "sub/dir.json",
            "sub\\dir.json",
            "..",
            ".",
            "a..b",
            "foo.bar.json",
        ]
        for bad in unsafe_inputs:
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError):
                    safe_io.sanitize_save_name(bad)

    def test_rejects_windows_reserved_names(self):
        reserved = [
            "CON",
            "con",
            "CON.json",
            "PRN",
            "AUX",
            "NUL",
            "nul.json",
            "COM1",
            "com9.json",
            "LPT1",
            "LPT9",
        ]
        for name in reserved:
            with self.subTest(name=name):
                with self.assertRaises(ValueError):
                    safe_io.sanitize_save_name(name)

    def test_rejects_invalid_windows_chars_empty_and_overlong(self):
        invalid = [
            "",
            "   ",
            ".json",
            "bad:name*.json",
            "bad?name",
            'bad"name',
            "bad<name>",
            "bad|name",
            "a" * 65,
            "name with spaces",
            "Atlético",
            "null\x00byte",
        ]
        for bad in invalid:
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError):
                    safe_io.sanitize_save_name(bad)

    def test_slugify_safe_name_handles_traversal_unicode_and_reserved(self):
        self.assertEqual(safe_io.slugify_safe_name("../../pwn"), "pwn")
        self.assertEqual(safe_io.slugify_safe_name("../../../", default="player"), "player")
        self.assertEqual(safe_io.slugify_safe_name("Atlético Madrid"), "Atletico_Madrid")
        self.assertEqual(safe_io.slugify_safe_name("Bayern München"), "Bayern_Munchen")
        con_slug = safe_io.slugify_safe_name("CON")
        self.assertNotEqual(con_slug.upper(), "CON")
        self.assertEqual(safe_io.sanitize_save_name(con_slug), con_slug)

    def test_resolve_safe_save_path_confines_inside_base_dir(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            base = Path(tmpdir)
            resolved = safe_io.resolve_safe_save_path(base, "career_1.json")
            self.assertTrue(resolved.is_relative_to(base.resolve()))
            self.assertEqual(resolved.name, "career_1.json")

            for bad in ("../../evil.json", "/etc/passwd", r"C:\Windows\evil.json", "CON"):
                with self.subTest(bad=bad):
                    with self.assertRaises(ValueError):
                        safe_io.resolve_safe_save_path(base, bad)

            with self.assertRaises(ValueError):
                safe_io.resolve_safe_save_path(base, "good", suffix="/../evil.json")


class AtomicWriteAndIntegrityTests(unittest.TestCase):
    def test_atomic_write_creates_backup_and_preserves_target_on_serialization_error(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            target = Path(tmpdir) / "nested" / "career.json"
            safe_io.atomic_write_json(target, {"version": 1, "club": "Atlético"})
            self.assertTrue(target.exists())
            self.assertFalse(target.with_name("career.json.bak").exists())

            # Second write creates .bak containing previous version
            safe_io.atomic_write_json(target, {"version": 2, "club": "Bayern München"})
            backup = target.with_name("career.json.bak")
            self.assertTrue(backup.exists())
            with open(backup, "r", encoding="utf-8") as f:
                self.assertEqual(json.load(f)["version"], 1)
            with open(target, "r", encoding="utf-8") as f:
                self.assertEqual(json.load(f)["version"], 2)

            # Unserializable payload fails in memory before touching target or backup
            with self.assertRaises(TypeError):
                safe_io.atomic_write_json(target, {"bad": object()})
            with open(target, "r", encoding="utf-8") as f:
                self.assertEqual(json.load(f)["version"], 2)
            # No leftover temp files
            leftover = [p for p in target.parent.iterdir() if p.suffix == ".tmp"]
            self.assertEqual(leftover, [])

    def test_atomic_write_with_json_backup_suffix_uses_with_name(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            # Directory itself contains ".json" to prove we do not use naive str.replace
            tricky_dir = Path(tmpdir) / "my.json.saves"
            target = tricky_dir / "slot1.json"
            safe_io.atomic_write_json(target, {"v": 1}, backup_suffix="_backup.json")
            safe_io.atomic_write_json(target, {"v": 2}, backup_suffix="_backup.json")
            backup = tricky_dir / "slot1_backup.json"
            self.assertTrue(backup.exists())
            with open(backup, "r", encoding="utf-8") as f:
                self.assertEqual(json.load(f)["v"], 1)

    def test_integrity_hash_pass_legacy_and_tamper_detection(self):
        payload = {"managed_team": "Bayern München", "budget": 100, "league": "Česká Liga"}
        payload["integrity_hash"] = safe_io.compute_integrity_hash(payload)

        ok, status = safe_io.verify_integrity_hash(payload)
        self.assertTrue(ok)
        self.assertEqual(status, "ok")

        # Tamper with payload
        tampered = dict(payload)
        tampered["budget"] = 999999
        ok_tampered, msg = safe_io.verify_integrity_hash(tampered)
        self.assertFalse(ok_tampered)
        self.assertIn("integrity", msg.lower())

        # Legacy save without integrity_hash is accepted
        legacy = {"managed_team": "Atlético", "budget": 50}
        ok_legacy, legacy_status = safe_io.verify_integrity_hash(legacy)
        self.assertTrue(ok_legacy)
        self.assertEqual(legacy_status, "legacy")

        # Empty/non-string integrity_hash rejected
        bad_hash = {"managed_team": "Atlético", "integrity_hash": ""}
        self.assertFalse(safe_io.verify_integrity_hash(bad_hash)[0])


class FootballAndManagerSaveSecurityTests(unittest.TestCase):
    def test_auto_save_log_confines_malicious_player_name(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            save_dir = Path(tmpdir) / "saves"
            save_dir.mkdir()
            with mock.patch.dict(os.environ, {"PRAG_GAME_SAVE_DIR": str(save_dir)}):
                p = fb.Player("../../pwn")
                buf = io.StringIO()
                with redirect_stdout(buf):
                    written = fb.auto_save_log(p, [{"club": "Atlético", "goals": 12}])
                self.assertIsNotNone(written)
                written_path = Path(written).resolve()
                self.assertTrue(written_path.is_relative_to(save_dir.resolve()))
                self.assertTrue(written_path.exists())
                # Ensure nothing leaked to parent directory
                self.assertFalse((Path(tmpdir) / "pwn_career_log.json").exists())
                with open(written_path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                self.assertEqual(data[0]["club"], "Atlético")

    def test_football_save_and_load_utf8_roundtrip_and_bounds_check(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            with mock.patch.dict(os.environ, {"PRAG_GAME_SAVE_DIR": tmpdir}):
                p1 = fb.Player("Atlético Striker")
                p1.club = "Bayern München"
                p2 = fb.Player("Česká Liga Star")
                p2.club = "Česká Liga"

                with self.assertRaises(ValueError):
                    fb.save_game(p1, p2, [], [], "../../escape.json")
                with self.assertRaises(ValueError):
                    fb.save_game(p1, p2, [], [], "CON")

                saved_name = fb.save_game(p1, p2, [{"club": "Bayern München"}], [{"club": "Česká Liga"}], "utf8_save")
                self.assertEqual(saved_name, "utf8_save.json")

                # Choice 0 must be rejected (no negative index wrap-around)
                with mock.patch("builtins.input", return_value="0"), redirect_stdout(io.StringIO()):
                    res = fb.load_game()
                self.assertEqual(res, (None, None, None, None, None))

                # Valid choice 1 loads UTF-8 players intact
                with mock.patch("builtins.input", return_value="1"), redirect_stdout(io.StringIO()):
                    lp1, lp2, llog1, llog2, lfile = fb.load_game()
                self.assertEqual(lfile, "utf8_save.json")
                self.assertEqual(lp1.name, "Atlético Striker")
                self.assertEqual(lp1.club, "Bayern München")
                self.assertEqual(lp2.name, "Česká Liga Star")
                self.assertEqual(llog2[0]["club"], "Česká Liga")

    def test_ensure_local_logo_copy_is_readonly_and_does_not_create_cwd_assets(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            orig_cwd = os.getcwd()
            try:
                os.chdir(tmpdir)
                logo = fb.ensure_local_logo_copy()
                self.assertFalse((Path(tmpdir) / "assets").exists())
                if logo is not None:
                    self.assertTrue(Path(logo).resolve().is_relative_to(ASSETS_DIR.resolve()))
            finally:
                os.chdir(orig_cwd)

    def test_manager_save_load_utf8_traversal_and_tamper_rejection(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            with mock.patch.dict(os.environ, {"PRAG_GAME_SAVE_DIR": tmpdir}):
                # Path traversal & reserved names rejected cleanly
                for bad in ("../../evil.json", "/etc/passwd", r"C:\Windows\evil.json", "CON", "bad:name*.json"):
                    with self.subTest(bad=bad), redirect_stdout(io.StringIO()):
                        ok, err = mm.save_game({"managed_team": "Atlético"}, save_name=bad, auto_save=True)
                        self.assertFalse(ok)
                        self.assertIsNotNone(err)

                # UTF-8 save roundtrip via manager_mode_career_3 and tui.helpers
                payload = {
                    "managed_team": "Atlético",
                    "league": "Česká Liga",
                    "budget": 75,
                    "formation": "4-3-3",
                    "career_state": {"season_label": "2026/27", "current_date": "2026-08-01", "fixtures": [], "table": {}, "processed_days": [], "match_history": []},
                }
                with redirect_stdout(io.StringIO()):
                    ok, err = mm.save_game(payload, save_name="euro_career", auto_save=True, user_note="Bayern München")
                self.assertTrue(ok, err)

                loaded = helpers.load_manager_save_file("euro_career.json")
                self.assertEqual(loaded["managed_team"], "Atlético")
                self.assertEqual(loaded["league"], "Česká Liga")
                self.assertEqual(loaded["metadata"]["user_note"], "Bayern München")

                # Tamper with file on disk -> rejected by both helpers and mm.load_game
                save_file = Path(tmpdir) / "euro_career.json"
                raw = json.loads(save_file.read_text(encoding="utf-8"))
                raw["budget"] = 999999
                save_file.write_text(json.dumps(raw, ensure_ascii=False), encoding="utf-8")

                with self.assertRaises(ValueError):
                    helpers.load_manager_save_file("euro_career.json")

                with mock.patch("builtins.input", return_value="1"), redirect_stdout(io.StringIO()):
                    self.assertIsNone(mm.load_game())

    def test_manager_save_game_menu_handles_missing_save_dir(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            missing_dir = Path(tmpdir) / "does_not_exist_yet"
            with mock.patch.dict(os.environ, {"PRAG_GAME_SAVE_DIR": str(missing_dir)}):
                with mock.patch("builtins.input", side_effect=["2", "3"]), redirect_stdout(io.StringIO()) as buf:
                    mm.save_game_menu({"managed_team": "Arsenal"})
                self.assertIn("No existing saves to overwrite", buf.getvalue())

    def test_tui_player_helpers_reject_traversal_and_support_utf8(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            with mock.patch.dict(os.environ, {"PRAG_GAME_SAVE_DIR": tmpdir}):
                p1 = fb.Player("Atlético [/] Star")
                p2 = fb.Player("Bayern München [Errno 2]")
                with self.assertRaises(ValueError):
                    helpers.save_player_career(p1, p2, [], [], "../../evil.json")
                with self.assertRaises(ValueError):
                    helpers.load_player_career("../../evil.json")

                saved_name = helpers.save_player_career(p1, p2, [], [], "safe_tui_save")
                self.assertEqual(saved_name, "safe_tui_save.json")
                lp1, lp2, _, _, loaded_name = helpers.load_player_career("safe_tui_save.json")
                self.assertEqual(loaded_name, "safe_tui_save.json")
                self.assertEqual(lp1.name, "Atlético [/] Star")
                self.assertEqual(lp2.name, "Bayern München [Errno 2]")


class RichMarkupEscapingTests(unittest.TestCase):
    def test_rich_markup_escape_handles_closing_tags_and_errno_text(self):
        payloads = ["[/]", "[Errno 2] No such file", "[bold red]INJECT[/]", "Club [1] / [2]"]
        for raw in payloads:
            with self.subTest(raw=raw):
                rendered = Text.from_markup(f"[bold cyan]{escape_markup(raw)}[/]")
                self.assertEqual(rendered.plain, raw)

    def test_simulate_player_season_step_escapes_malicious_names(self):
        p = fb.Player("[/] [Errno 2] [bold red]Hax")
        p.club = "[/cyan] Evil FC"
        res = helpers.simulate_player_season_step(p, "1")
        for line in res["events"]:
            # Must parse cleanly as Rich markup without MarkupError
            parsed = Text.from_markup(line)
            self.assertIsInstance(parsed.plain, str)
        self.assertIn("[/] [Errno 2] [bold red]Hax", Text.from_markup(res["events"][0]).plain)


class FootballMainImportNarrowingTests(unittest.TestCase):
    def test_main_reraises_non_textual_module_not_found(self):
        orig_import = __import__

        def fake_import(name, globals=None, locals=None, fromlist=(), level=0):
            if name == "prag_game.tui.app":
                err = ModuleNotFoundError("No module named 'some_other_dep'")
                err.name = "some_other_dep"
                raise err
            return orig_import(name, globals, locals, fromlist, level)

        with mock.patch("builtins.__import__", side_effect=fake_import):
            with self.assertRaises(ModuleNotFoundError) as ctx:
                fb.main(cli_only=False)
            self.assertEqual(ctx.exception.name, "some_other_dep")


class TuiSecurityPilotTests(unittest.IsolatedAsyncioTestCase):
    async def test_tui_rejects_traversal_save_and_renders_markup_injection_safely(self):
        from textual.widgets import Static
        from prag_game.tui.app import FootballApp
        from prag_game.tui.player_career import PlayerCareerScreen, PlayerCareerSetupScreen

        with tempfile.TemporaryDirectory() as tmpdir:
            with mock.patch.dict(os.environ, {"PRAG_GAME_SAVE_DIR": tmpdir}):
                app = FootballApp()
                async with app.run_test(size=(120, 40)) as pilot:
                    await pilot.pause()
                    await pilot.click("#menu-player")
                    await pilot.pause()
                    self.assertIsInstance(app.screen, PlayerCareerSetupScreen)

                    # Inject Rich closing tags and path traversal save name
                    app.screen.query_one("#pc-p1-name").value = "[/] Evil [Errno 2]"
                    app.screen.query_one("#pc-p2-name").value = "[bold red]P2[/]"
                    app.screen.query_one("#pc-save-name").value = "../../evil.json"
                    await pilot.click("#pc-start-btn")
                    await pilot.pause()

                    # Must remain on setup screen with error message, no crash, no file outside tmpdir
                    self.assertIsInstance(app.screen, PlayerCareerSetupScreen)
                    err_text = str(app.screen.query_one("#pc-new-error", Static).render())
                    self.assertIn("Save failed", err_text)

                    # Now provide a valid save name and verify markup-injection player names render safely
                    app.screen.query_one("#pc-save-name").value = "safe_markup_test.json"
                    await pilot.click("#pc-start-btn")
                    await pilot.pause()
                    self.assertIsInstance(app.screen, PlayerCareerScreen)
                    self.assertTrue((Path(tmpdir) / "safe_markup_test.json").exists())
                    await pilot.click("#pc-h2h")
                    await pilot.pause()


if __name__ == "__main__":
    unittest.main()
