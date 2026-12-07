import ctypes
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import win32con

from wuwa_account_switcher import account_switch as switch
from wuwa_account_switcher.config import Timing


class AccountSelectionTest(unittest.TestCase):
    def test_duplicate_visible_suffix_does_not_click_an_option(self):
        field = ("138****0123", (700, 450, 110, 26))
        options = [
            field,
            ("137****0123", (700, 490, 110, 26)),
            ("136****0123", (700, 530, 110, 26)),
        ]
        with (
            patch.object(switch, "_account_popup", return_value=None),
            patch.object(switch, "_read_texts", side_effect=[[field], options]),
            patch.object(switch, "_click_box") as click,
            self.assertRaisesRegex(RuntimeError, "多个相同尾号"),
        ):
            switch._choose_account(1, "0123")
        click.assert_called_once_with(1, field[1], after_sleep=Timing().control_wait)

    def test_native_lookup_checks_all_saved_entries(self):
        labels = ["138****1234", "137****5678", "136****0123"]

        def list_message(_popup, message, index=0, pointer=0):
            if message == win32con.LB_GETCOUNT:
                return len(labels)
            if message == win32con.LB_GETTEXTLEN:
                return len(labels[index])
            label = ctypes.create_unicode_buffer(labels[index])
            ctypes.memmove(pointer, label, ctypes.sizeof(label))
            return len(labels[index])

        with patch.object(switch, "_list_message", side_effect=list_message):
            self.assertEqual(switch._native_option_index(1, "0123"), 2)
            with self.assertRaisesRegex(RuntimeError, "没有该账号"):
                switch._native_option_index(1, "9999")
            labels.insert(0, "135****0123")
            with self.assertRaisesRegex(RuntimeError, "多个相同尾号"):
                switch._native_option_index(1, "0123")

    def test_native_lookup_rejects_negative_lb_err(self):
        with (
            patch.object(switch, "_list_message", return_value=-1),
            self.assertRaisesRegex(RuntimeError, "未能读取鸣潮登录账号列表"),
        ):
            switch._native_option_index(1, "0123")

    def test_switch_to_login_fails_instead_of_blind_clicking_when_terminal_missing(self):
        with (
            patch.object(switch, "_wait_for_actionable_state", return_value=1),
            patch.object(switch, "_on_login_page", return_value=False),
            patch.object(switch, "_on_logged_in_menu", return_value=False),
            patch.object(switch, "_press_escape"),
            patch.object(switch, "_wait_ocr_text", return_value=None),
            patch.object(switch, "_click_point") as click_point,
            self.assertRaisesRegex(RuntimeError, "未能打开游戏内终端菜单"),
        ):
            switch._switch_to_login(1, Mock(), client_path=Path("unused"))
        click_point.assert_not_called()

    def test_click_box_uses_target_coords_and_skips_restore_on_abort(self):
        from contextlib import nullcontext

        with (
            patch.object(switch, "per_monitor_dpi", side_effect=nullcontext),
            patch.object(switch, "_require_foreground"),
            patch.object(switch, "_screen_center", return_value=(100, 200)),
            patch.object(switch, "_pause"),
            patch.object(switch.win32gui, "WindowFromPoint", return_value=1),
            patch.object(switch, "_owns_window", return_value=True),
            patch.object(switch.pyautogui, "position", return_value=(10, 20)),
            patch.object(switch.pyautogui, "moveTo") as move_to,
            patch.object(switch.pyautogui, "click") as click,
        ):
            switch._click_box(1, (0, 0, 10, 10))
            click.assert_called_once_with(100, 200)
            self.assertEqual(move_to.call_count, 2)

        with (
            patch.object(switch, "per_monitor_dpi", side_effect=nullcontext),
            patch.object(switch, "_require_foreground"),
            patch.object(switch, "_screen_center", return_value=(100, 200)),
            patch.object(switch, "_pause", side_effect=switch._SwitchStopped()),
            patch.object(switch.pyautogui, "position", return_value=(10, 20)),
            patch.object(switch.pyautogui, "moveTo") as move_to,
            patch.object(switch.pyautogui, "click") as click,
            self.assertRaises(switch._SwitchStopped),
        ):
            switch._click_box(1, (0, 0, 10, 10))
        click.assert_not_called()
        move_to.assert_called_once_with(100, 200)

    def test_client_running_reports_elevation_mismatch_on_access_denied(self):
        import psutil

        proc = Mock()
        proc.info = {"name": "Client-Win64-Shipping.exe"}
        proc.exe.side_effect = psutil.AccessDenied(pid=1234)
        with (
            patch.object(switch.psutil, "process_iter", return_value=[proc]),
            self.assertRaisesRegex(RuntimeError, "管理员权限"),
        ):
            switch.client_running(Path(r"C:\Game\Client-Win64-Shipping.exe"))

    def test_extend_deadline_updates_contextvar(self):
        token = switch._deadline.set(100.0)
        try:
            switch._extend_deadline(500.0)
            self.assertEqual(switch._deadline.get(), 500.0)
            switch._extend_deadline(200.0)
            self.assertEqual(switch._deadline.get(), 500.0)
        finally:
            switch._deadline.reset(token)

    def test_require_input_access_detects_elevated_window_for_non_admin(self):
        from wuwa_account_switcher import game_window

        win32proc = Mock()
        win32proc.GetWindowThreadProcessId.return_value = (1, 4321)
        fake_kernel32 = Mock()
        fake_kernel32.OpenProcess.return_value = 0
        with (
            patch.object(game_window, "is_admin", return_value=False),
            patch.object(
                game_window, "_win32", return_value=(Mock(), Mock(), Mock(), win32proc)
            ),
            patch.object(game_window.ctypes, "WinDLL", return_value=fake_kernel32),
            patch.object(game_window.ctypes, "get_last_error", return_value=5),
            self.assertRaisesRegex(RuntimeError, "管理员权限"),
        ):
            game_window.require_input_access(123, label="鸣潮启动器")

    def test_both_modes_submit_login_and_only_one_enters_world(self):
        field = ("138****0100", (700, 450, 110, 26))
        target = ("136****0123", (700, 530, 110, 26))
        selected = [("136****0123", field[1]), ("其他登录方式", (700, 700, 120, 32))]
        with (
            patch.object(switch, "_find_game_hwnd", return_value=1),
            patch.object(switch, "_activate_window"),
            patch.object(switch, "_switch_to_login", return_value=1),
            patch.object(switch, "_account_popup", return_value=None),
            patch.object(
                switch,
                "_read_texts",
                side_effect=[[field], [field, target], selected] * 2,
            ),
            patch.object(switch, "_click_box"),
            patch.object(switch, "_submit_login") as login,
            patch.object(switch, "_enter_game") as enter,
        ):
            arguments = {"client_path": Path("unused"), "on_log": Mock()}
            switch.switch_account("0123", enter_game=False, **arguments)
            login.assert_called_once_with(1, "0123")
            enter.assert_not_called()
            switch.switch_account("0123", enter_game=True, **arguments)
            self.assertEqual(login.call_count, 2)
            enter.assert_called_once_with(1, arguments["on_log"])


class LoginHandoffTest(unittest.TestCase):
    login = ("登录", (750, 480, 80, 32))
    form = (
        login,
        ("其他登录方式", (750, 570, 180, 32)),
        ("138****0123", (750, 400, 130, 32)),
    )
    connect = ("点击连接", (850, 955, 160, 32))

    def test_submits_login_and_waits_for_connection_without_clicking_it(self):
        with (
            patch.object(
                switch,
                "_read_texts",
                side_effect=[self.form, self.form, [], [self.connect], [self.connect]],
            ),
            patch.object(switch, "_click_box") as click,
            patch.object(switch, "_pause"),
        ):
            switch._submit_login(1, "0123")
        click.assert_called_once_with(
            1, self.login[1], after_sleep=Timing().transition_wait
        )

    def test_maintenance_after_login_stops_before_entering_world(self):
        maintenance = ("服务器未开放", (760, 500, 190, 32))
        with (
            patch.object(
                switch, "_read_texts", side_effect=[self.form, self.form, [maintenance]]
            ),
            patch.object(switch, "_click_box") as click,
            patch.object(switch, "_pause"),
            self.assertRaisesRegex(RuntimeError, "服务器未开放"),
        ):
            switch._submit_login(1, "0123")
        click.assert_called_once_with(
            1, self.login[1], after_sleep=Timing().transition_wait
        )

    def test_missing_login_form_alone_does_not_confirm_login(self):
        with (
            patch.object(switch, "_read_texts", side_effect=[self.form, self.form, []]),
            patch.object(switch, "_click_box"),
            patch.object(switch, "_pause"),
            patch.object(switch.time, "monotonic", side_effect=[0, 0, 0, 0, 1, 91]),
            self.assertRaisesRegex(RuntimeError, "等待登录后待连接画面超时"),
        ):
            switch._submit_login(1, "0123")

    def test_enter_game_clicks_connection_and_does_not_resubmit_login(self):
        with (
            patch.object(switch, "_read_texts", side_effect=[[self.connect], []]),
            patch.object(switch, "_click_box") as click,
            patch.object(switch, "_pause"),
            patch.object(switch, "_on_login_page", return_value=False),
            patch.object(switch, "_open_terminal_if_ready", return_value=True),
            patch.object(
                switch.time, "monotonic", side_effect=[0, 0, 0, 0, 0, 0, 6, 6]
            ),
        ):
            switch._enter_game(1, Mock())
        click.assert_called_once_with(
            1, self.connect[1], after_sleep=Timing().transition_wait
        )


if __name__ == "__main__":
    unittest.main()
