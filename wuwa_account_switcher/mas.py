import os
import shutil
import subprocess
import sys
from pathlib import Path

OVERRIDES = {
    "沿用已保存设置": (),
    "本次进入游戏": ("--enter-game",),
    "本次登录后停在待连接界面": ("--no-enter-game",),
}


def command(config: Path, account: str, mode: str) -> list[str]:
    installed = shutil.which("wuwa-account-switcher")
    if getattr(sys, "frozen", False):
        entry = [sys.executable]
    elif installed:
        entry = [installed]
    else:
        entry = [sys.executable, "-m", "wuwa_account_switcher.cli"]
    return [
        *entry,
        "--config",
        str(config.resolve()),
        "--account",
        account,
        *OVERRIDES[mode],
    ]


def preview(arguments: list[str]) -> str:
    return subprocess.list2cmdline(arguments)


def export(path: Path, arguments: list[str]) -> None:
    # Paths are quoted before percent expansion. Delayed expansion stays off for ! in paths.
    if any(
        '"' in argument
        or "\n" in argument
        or "\r" in argument
        or "\x00" in argument
        or argument.endswith("\\")
        for argument in arguments
    ):
        raise ValueError("启动参数包含批处理文件无法表示的字符")
    line = " ".join(f'"{argument.replace("%", "%%")}"' for argument in arguments)
    path.write_text(
        f"@echo off\nsetlocal DisableDelayedExpansion\nchcp 65001 >nul\n"
        f"{line}\nexit /b %errorlevel%\n",
        encoding="utf-8",
        newline="\r\n" if os.name == "nt" else "\n",
    )
