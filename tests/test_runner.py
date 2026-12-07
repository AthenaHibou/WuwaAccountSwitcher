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

    def test_launch_retries_without_breakaway_when_job_denies_it(self):
        with (
            tempfile.TemporaryDirectory() as folder,
            patch.object(runner.ctypes, "windll") as windll,
            patch.object(
                runner.subprocess,
                "Popen",
                side_effect=[PermissionError("denied"), Mock()],
            ) as popen,
        ):
            def fake_in_job(_handle, _job, out_ptr):
                out_ptr._obj.value = 1
                return 1

            windll.kernel32.IsProcessInJob.side_effect = fake_in_job
            exe = Path(folder, "Wuthering Waves.exe")
            exe.touch()
            runner._launch(exe, ["--flag"])
            self.assertEqual(popen.call_count, 2)
            first_flags = popen.call_args_list[0].kwargs["creationflags"]
            second_flags = popen.call_args_list[1].kwargs["creationflags"]
            self.assertTrue(first_flags & runner.subprocess.CREATE_BREAKAWAY_FROM_JOB)
            self.assertFalse(second_flags & runner.subprocess.CREATE_BREAKAWAY_FROM_JOB)

    def test_rejects_disallowed_or_external_launcher(self):
        with (
            tempfile.TemporaryDirectory() as folder,
            tempfile.TemporaryDirectory() as other,
            patch.object(runner, "desktop_lock", side_effect=nullcontext),
            patch.object(account_switch, "_probe_game_hwnd", return_value=None),
            patch.object(account_switch, "client_running", return_value=False),
            patch.object(runner, "_launch") as launch,
        ):
            client = Path(folder, "Client-Win64-Shipping.exe")
            client.touch()
            arbitrary = Path(folder, "powershell.exe")
            arbitrary.touch()
            with self.assertRaisesRegex(ValueError, "启动程序必须为"):
                runner.run(
                    Settings(client=str(client), launcher=str(arbitrary), account="0123"),
                    on_log=Mock(),
                )
            external_launcher = Path(other, "Wuthering Waves.exe")
            external_launcher.touch()
            with self.assertRaisesRegex(ValueError, "同一鸣潮安装目录"):
                runner.run(
                    Settings(
                        client=str(client),
                        launcher=str(external_launcher),
                        account="0123",
                    ),
                    on_log=Mock(),
                )
            launch.assert_not_called()

    def test_deadline_scales_with_large_startup_timeout(self):
        observed_remaining = []

        def capture_deadline(*_args, **_kwargs):
            observed_remaining.append(
                account_switch._deadline.get() - runner.time.monotonic()
            )

        with (
            tempfile.TemporaryDirectory() as folder,
            patch.object(runner, "desktop_lock", side_effect=nullcontext),
            patch.object(account_switch, "_probe_game_hwnd", return_value=1),
            patch.object(
                account_switch, "switch_account", side_effect=capture_deadline
            ),
        ):
            client = Path(folder, "Client-Win64-Shipping.exe")
            client.touch()
            runner.run(
                Settings(client=str(client), account="0123", startup_timeout=540),
                on_log=Mock(),
            )
            self.assertEqual(len(observed_remaining), 1)
            self.assertGreater(observed_remaining[0], 900)
