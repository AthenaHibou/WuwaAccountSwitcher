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
