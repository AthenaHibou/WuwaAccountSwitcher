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

    def test_confirm_selected_field_and_only_login_on_request(self):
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
            patch.object(switch, "_enter_game") as enter,
        ):
            arguments = {"client_path": Path("unused"), "on_log": Mock()}
            switch.switch_account("0123", enter_game=False, **arguments)
            enter.assert_not_called()
            switch.switch_account("0123", enter_game=True, **arguments)
            enter.assert_called_once_with(1, arguments["on_log"])


class EnterGameFailureTest(unittest.TestCase):
    def test_maintenance_after_login_stops_before_entering_world(self):
        login = ("登录", (750, 480, 80, 32))
        maintenance = ("服务器未开放", (760, 500, 190, 32))
        with (
            patch.object(switch, "_read_texts", side_effect=[[login], [maintenance]]),
            patch.object(switch, "_click_box") as click,
            patch.object(switch, "_open_terminal_if_ready") as probe,
            self.assertRaisesRegex(RuntimeError, "服务器未开放"),
        ):
            switch._enter_game(1, Mock())
        click.assert_called_once_with(1, login[1], after_sleep=Timing().transition_wait)
        probe.assert_not_called()

    def test_login_form_disappearing_does_not_count_as_world_ready(self):
        login = ("登录", (750, 480, 80, 32))
        with (
            patch.object(switch, "_read_texts", side_effect=[[login], []]),
            patch.object(switch, "_click_box"),
            patch.object(switch, "_pause"),
            patch.object(switch.time, "monotonic", side_effect=[0, 0, 1, 1, 181]),
            self.assertRaisesRegex(RuntimeError, "等待进入可操作画面超时"),
        ):
            switch._enter_game(1, Mock())


if __name__ == "__main__":
    unittest.main()
