import ctypes
import subprocess
import time
from collections.abc import Callable
from contextlib import contextmanager
from pathlib import Path
from threading import Event

from .config import Settings, valid_account


@contextmanager
def desktop_lock():
    """Serialize interactive runs for this Windows session, including UI tests."""
    import win32api
    import win32event

    handle = win32event.CreateMutex(None, False, r"Local\WWAccountSwitcher")
    acquired = False
    try:
        status = win32event.WaitForSingleObject(handle, 0)
        acquired = status in (0, 0x80)
        if not acquired:
            raise RuntimeError("当前桌面已有账切任务")
        yield
    finally:
        if acquired:
            win32event.ReleaseMutex(handle)
        win32api.CloseHandle(handle)


_ALLOWED_LAUNCHERS = frozenset(
    {"launcher.exe", "wuthering waves.exe", "client-win64-shipping.exe"}
)


def _launch(executable: Path, arguments: list[str]) -> None:
    flags = subprocess.CREATE_NEW_PROCESS_GROUP
    kernel = ctypes.windll.kernel32
    in_job = ctypes.c_int()
    use_breakaway = bool(
        kernel.IsProcessInJob(ctypes.c_void_p(-1), None, ctypes.byref(in_job))
        and in_job.value
    )
    popen_kwargs = {
        "cwd": executable.parent,
        "stdin": subprocess.DEVNULL,
        "stdout": subprocess.DEVNULL,
        "stderr": subprocess.DEVNULL,
    }
    if use_breakaway:
        try:
            subprocess.Popen(
                [str(executable), *arguments],
                creationflags=flags | subprocess.CREATE_BREAKAWAY_FROM_JOB,
                **popen_kwargs,
            )
            return
        except PermissionError:
            # The enclosing Job Object may disallow breakaway; retry within the job.
            pass
    try:
        subprocess.Popen(
            [str(executable), *arguments],
            creationflags=flags,
            **popen_kwargs,
        )
    except PermissionError as error:
        raise RuntimeError("无法启动游戏，请检查工具与游戏的权限是否一致") from error


def run(
    settings: Settings,
    *,
    on_log: Callable[[str], None],
    stop: Event | None = None,
) -> None:
    from .account_switch import (
        _deadline,
        _probe_game_hwnd,
        _starting,
        _startup_timeout,
        _stop_event,
        _SwitchStopped,
        _timing,
        client_running,
        pyautogui,
        switch_account,
    )

    if not valid_account(settings.account):
        raise ValueError("请指定目标账号的四位数字尾号")
    if not settings.client:
        raise ValueError("请先在配置界面选择鸣潮客户端程序")
    client = Path(settings.client).resolve(strict=True)
    if not client.is_file() or client.name.casefold() != "client-win64-shipping.exe":
        raise ValueError("客户端路径应指向鸣潮的 Client-Win64-Shipping.exe")

    with desktop_lock():
        timing_token = _timing.set(settings.timing)
        startup_token = _startup_timeout.set(settings.startup_timeout)
        starting_token = _starting.set(False)
        stop_token = _stop_event.set(stop)
        deadline_token = _deadline.set(
            time.monotonic() + max(570, settings.startup_timeout + 390)
        )
        # MAS permits unattended runs with the cursor parked in a screen corner.
        # The UI stop event, CLI interruption and focus checks still cancel input.
        previous_failsafe = pyautogui.FAILSAFE
        pyautogui.FAILSAFE = False
        try:
            if stop is not None and stop.is_set():
                raise InterruptedError("账切已取消")
            window = _probe_game_hwnd(client)
            _starting.set(window is None)
            if window or client_running(client):
                on_log("检测到已运行的鸣潮客户端")
            else:
                executable = (
                    Path(settings.launcher).resolve(strict=True)
                    if settings.launcher
                    else client
                )
                if (
                    not executable.is_file()
                    or executable.name.casefold() not in _ALLOWED_LAUNCHERS
                ):
                    raise ValueError(
                        "启动程序必须为 launcher.exe、Wuthering Waves.exe 或 Client-Win64-Shipping.exe"
                    )
                if executable != client and not client.is_relative_to(
                    executable.parent
                ):
                    raise ValueError("启动程序和客户端必须属于同一鸣潮安装目录")
                on_log("正在启动鸣潮")
                if executable.name.casefold() == "launcher.exe":
                    from .launcher import start_from_launcher

                    start_from_launcher(
                        executable,
                        client,
                        lambda: _launch(executable, settings.launch_arguments),
                        on_log,
                        startup_timeout=settings.startup_timeout,
                    )
                else:
                    _launch(executable, settings.launch_arguments)
            switch_account(
                settings.account,
                client_path=client,
                enter_game=settings.enter_game,
                on_log=on_log,
            )
        except _SwitchStopped as error:
            raise InterruptedError("账切已取消") from error
        finally:
            pyautogui.FAILSAFE = previous_failsafe
            _deadline.reset(deadline_token)
            _stop_event.reset(stop_token)
            _starting.reset(starting_token)
            _startup_timeout.reset(startup_token)
            _timing.reset(timing_token)
