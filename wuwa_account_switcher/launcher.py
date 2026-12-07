import time
from collections.abc import Callable
from pathlib import Path

from . import game_window, ocr
from .account_switch import _click_box, _pause, _probe_game_hwnd, client_running


def start_from_launcher(
    launcher: Path,
    client: Path,
    launch: Callable[[], None],
    on_log: Callable[[str], None],
    *,
    startup_timeout: int,
) -> None:
    root = launcher.parent
    if not client.is_relative_to(root):
        raise ValueError("官方启动器和客户端必须属于同一鸣潮安装目录")

    def owns_window(pid: int) -> bool:
        exe = game_window.process_exe(pid)
        if not exe:
            return False
        path = Path(exe)
        return path.name.casefold() in {
            "launcher.exe",
            "launcher_main.exe",
        } and path.is_relative_to(root)

    def find_launcher():
        return game_window.find_window(owner=owns_window)

    if find_launcher() is None:
        launch()
    deadline = time.monotonic() + startup_timeout
    clicked_at = None
    while time.monotonic() < deadline:
        if _probe_game_hwnd(client) or client_running(client):
            return
        hwnd = find_launcher()
        if hwnd is not None and (
            clicked_at is None or time.monotonic() - clicked_at >= 12
        ):
            frame = game_window.capture_window(hwnd, label="鸣潮启动器", pause=_pause)
            actions = ocr.ocr_image(frame, (1240, 820, 1920, 1080))
            play = next(
                (box for text, box in actions if text in {"进入游戏", "启动游戏"}), None
            )
            if play is not None:
                _click_box(hwnd, play, label="鸣潮启动器")
                if clicked_at is None:
                    deadline = time.monotonic() + startup_timeout
                clicked_at = time.monotonic()
                on_log("已请求官方启动器进入游戏")
            elif any(
                keyword in text
                for text, _ in actions
                for keyword in ("更新", "下载", "安装")
            ):
                raise RuntimeError("请先在官方启动器完成更新或安装")
        _pause(2)
    raise RuntimeError("官方启动器未能拉起已配置的鸣潮客户端")
