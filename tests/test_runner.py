import tempfile
import unittest
from contextlib import nullcontext
from pathlib import Path
from threading import Event
from unittest.mock import Mock, patch

from wuwa_account_switcher import account_switch, runner
from wuwa_account_switcher.config import Settings, Timing


class RunnerTest(unittest.TestCase):
    def test_cold_start_then_reuses_running_client(self):
        def verify_active_settings(*_args, **_kwargs):
            self.assertEqual(account_switch._startup_timeout.get(), 240)
            self.assertEqual(account_switch._timing.get().control_wait, 1.25)

        with (
            tempfile.TemporaryDirectory() as folder,
            patch.object(runner, "desktop_lock", side_effect=nullcontext),
            patch.object(account_switch, "_probe_game_hwnd", return_value=None),
            patch.object(account_switch, "client_running", side_effect=[False, True]),
            patch.object(
                account_switch, "switch_account", side_effect=verify_active_settings
            ) as switch,
            patch.object(runner, "_launch") as launch,
        ):
            client = Path(folder, "Client-Win64-Shipping.exe")
            client.touch()
            bootstrap = Path(folder, "Wuthering Waves.exe")
            bootstrap.touch()
            settings = Settings(
                client=str(client),
                launcher=str(bootstrap),
                account="0123",
                startup_timeout=240,
                timing=Timing(control_wait=1.25),
            )
            log = Mock()
            runner.run(settings, on_log=log)
            runner.run(settings, on_log=log)
            launch.assert_called_once_with(bootstrap, [])
            self.assertEqual(switch.call_count, 2)
            switch.assert_called_with(
                "0123", client_path=client, enter_game=False, on_log=log
            )

    def test_pre_cancel_does_not_start_game(self):
        with (
            tempfile.TemporaryDirectory() as folder,
            patch.object(runner, "desktop_lock", side_effect=nullcontext),
            patch.object(runner, "_launch") as launch,
        ):
            client = Path(folder, "Client-Win64-Shipping.exe")
            client.touch()
            cancel = Event()
            cancel.set()
            with self.assertRaises(InterruptedError):
                runner.run(
                    Settings(client=str(client), account="0123"),
                    on_log=Mock(),
                    stop=cancel,
                )
            launch.assert_not_called()
            self.assertIsNone(account_switch._stop_event.get())
            self.assertIsNone(account_switch._deadline.get())
            self.assertEqual(account_switch._startup_timeout.get(), 180)
            self.assertEqual(account_switch._timing.get(), Timing())
