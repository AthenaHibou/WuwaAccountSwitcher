import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PySide6.QtWidgets import QApplication

from wuwa_account_switcher.config import Settings, load
from wuwa_account_switcher.ui import ConfigWindow


class AccountDraftTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication(
            ["test", "-platform", "offscreen"]
        )

    def test_save_adds_and_selects_typed_account(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "settings.json"
            window = ConfigWindow(path, Settings())
            try:
                window.suffix.setText("0123")
                self.assertTrue(window.save())
                self.assertEqual(window.account(), "0123")
                self.assertEqual(load(path).accounts, {"0123": ""})
            finally:
                window.close()

    def test_test_button_targets_typed_account(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "settings.json"
            window = ConfigWindow(
                path, Settings(accounts={"1234": "现有账号"}, account="1234")
            )
            try:
                window.suffix.setText("0456")
                with patch("wuwa_account_switcher.ui.Thread") as worker:
                    window.test()
                self.assertEqual(worker.call_args.kwargs["args"][0].account, "0456")
                self.assertEqual(window.account(), "0456")
                self.assertFalse(path.exists())
            finally:
                window.running = False
                window.close()

    def test_running_locks_controls_and_cancel_updates_status(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "settings.json"
            window = ConfigWindow(
                path, Settings(accounts={"1234": "现有账号"}, account="1234")
            )
            try:
                with patch("wuwa_account_switcher.ui.Thread"):
                    window.test()
                self.assertFalse(window.save_button.isEnabled())
                self.assertFalse(window.account_list.isEnabled())
                self.assertFalse(window.tabs.isEnabled())
                self.assertTrue(window.cancel_button.isEnabled())
                window.cancel_test()
                self.assertTrue(window.stop.is_set())
                self.assertFalse(window.cancel_button.isEnabled())
                self.assertEqual(window.status.text(), "取消中")
            finally:
                window.running = False
                window.close()

    def test_remove_account_requires_confirmation(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "settings.json"
            window = ConfigWindow(
                path, Settings(accounts={"1234": "现有账号"}, account="1234")
            )
            try:
                with patch("wuwa_account_switcher.ui._confirm", return_value=False):
                    window.remove_account()
                self.assertIn("1234", window.accounts)
                with patch("wuwa_account_switcher.ui._confirm", return_value=True):
                    window.remove_account()
                self.assertNotIn("1234", window.accounts)
            finally:
                window.close()

    def test_export_confirms_unsaved_changes_and_suffix_overwrite(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "settings.json"
            existing_cmd = Path(temp) / "script.cmd"
            existing_cmd.write_text("old", encoding="utf-8")
            window = ConfigWindow(
                path, Settings(accounts={"1234": "现有账号"}, account="1234")
            )
            try:
                window.enter_game.setChecked(True)
                with (
                    patch("wuwa_account_switcher.ui._confirm", return_value=False),
                    patch("wuwa_account_switcher.ui.QFileDialog.getSaveFileName") as dlg,
                ):
                    window.export()
                dlg.assert_not_called()
                self.assertFalse(path.exists())

                with (
                    patch(
                        "wuwa_account_switcher.ui._confirm",
                        side_effect=[True, False],
                    ),
                    patch(
                        "wuwa_account_switcher.ui.QFileDialog.getSaveFileName",
                        return_value=(str(Path(temp) / "script.txt"), ""),
                    ),
                ):
                    window.export()
                self.assertEqual(existing_cmd.read_text(encoding="utf-8"), "old")
            finally:
                window.close()
