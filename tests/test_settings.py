import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from wuwa_account_switcher import mas
from wuwa_account_switcher.cli import parser, resolve
from wuwa_account_switcher.config import Settings, Timing, load, save, settings_path


class SettingsTest(unittest.TestCase):
    def test_precedence_and_leading_zero(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "settings.json"
            self.assertFalse(load(path).enter_game)
            original = Settings(
                enter_game=True, account="1200", accounts={"1200": "示例"}
            )
            save(path, original)
            args = parser().parse_args(["--account", "0123", "--no-enter-game"])
            self.assertFalse(resolve(path, args).enter_game)
            self.assertEqual(resolve(path, args).account, "0123")
            self.assertTrue(resolve(path, parser().parse_args([])).enter_game)
            save(path, Settings())
            self.assertTrue(
                resolve(path, parser().parse_args(["--enter-game"])).enter_game
            )
            self.assertFalse(load(path).enter_game)

    def test_legacy_defaults_and_custom_timings_round_trip(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "settings.json"
            path.write_text('{"account": "0123"}', encoding="utf-8")
            legacy = load(path)
            self.assertEqual(legacy.startup_timeout, 180)
            self.assertEqual(legacy.timing, Timing())
            custom = Settings(startup_timeout=240, timing=Timing(control_wait=1.25))
            save(path, custom)
            self.assertEqual(load(path), custom)
            with self.assertRaises(ValueError):
                Timing(click_delay=float("nan"))
            with self.assertRaises(ValueError):
                Settings(startup_timeout=541)

    def test_renamed_default_path_reads_legacy_settings(self):
        with (
            tempfile.TemporaryDirectory() as temp,
            patch.dict(os.environ, {"LOCALAPPDATA": temp}),
        ):
            legacy = Path(temp) / "WWAccountSwitcher" / "settings.json"
            save(legacy, Settings(account="0123"))
            new = settings_path()
            self.assertEqual(new.parent.name, "WuwaAccountSwitcher")
            self.assertEqual(load(new).account, "0123")
            save(new, Settings(account="7052"))
            self.assertEqual(load(new).account, "7052")
            self.assertEqual(load(legacy).account, "0123")

    def test_export_preserves_exit_code_and_special_path(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "前置脚本.cmd"
            args = [
                r"C:\中文 路径\!100%\switch.exe",
                "--account",
                "0123",
                "--no-enter-game",
            ]
            mas.export(path, args)
            contents = path.read_text(encoding="utf-8")
            self.assertIn('"C:\\中文 路径\\!100%%\\switch.exe"', contents)
            self.assertIn('"0123" "--no-enter-game"', contents)
            self.assertTrue(contents.endswith("exit /b %errorlevel%\n"))

    def test_export_rejects_trailing_backslash(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "bad.cmd"
            with self.assertRaises(ValueError):
                mas.export(path, ["tool.exe", "--config", "C:\\bad\\"])

    def test_backup_corrupted_creates_unique_backup(self):
        from wuwa_account_switcher.config import backup_corrupted

        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "settings.json"
            path.write_text("{broken", encoding="utf-8")
            first = backup_corrupted(path)
            self.assertEqual(first, Path(temp) / "settings.json.bak")
            self.assertFalse(path.exists())
            path.write_text("{broken2", encoding="utf-8")
            second = backup_corrupted(path)
            self.assertEqual(second, Path(temp) / "settings.json.bak.1")
            self.assertEqual(second.read_text(encoding="utf-8"), "{broken2")


if __name__ == "__main__":
    unittest.main()
