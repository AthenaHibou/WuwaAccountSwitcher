#   AUTO-MAS: A Multi-Script, Multi-Config Management and Automation Software
#   Copyright © 2025-2026 AUTO-MAS Team
#
#   This file is part of AUTO-MAS.
#
#   AUTO-MAS is free software: you can redistribute it and/or modify
#   it under the terms of the GNU Affero General Public License as
#   published by the Free Software Foundation, either version 3 of
#   the License, or (at your option) any later version.
#
#   AUTO-MAS is distributed in the hope that it will be useful,
#   but WITHOUT ANY WARRANTY; without even the implied warranty
#   of MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See
#   the GNU Affero General Public License for more details.
#
#   You should have received a copy of the GNU Affero General Public License
#   along with AUTO-MAS. If not, see <https://www.gnu.org/licenses/>.

"""Select a saved Wuthering Waves account on the game desktop."""

import ctypes
import logging
import re
import time
from collections.abc import Callable
from contextvars import ContextVar
from ctypes import wintypes
from pathlib import Path
from threading import Event

import numpy as np
import psutil
import pyautogui
import win32con
import win32gui
import win32process

from . import game_window as _game_window
from . import ocr as _tool_ocr
from .config import DEFAULT_STARTUP_TIMEOUT, Timing
from .dpi import per_monitor_dpi
from .maintenance import GameMaintenanceDetected, find_game_maintenance_text

logger = logging.getLogger(__name__)

_stop_event: ContextVar[Event | None] = ContextVar("okww_switch_stop", default=None)


_DEFAULT_TIMING = Timing()
_timing = ContextVar("switch_timing", default=_DEFAULT_TIMING)
_startup_timeout = ContextVar("startup_timeout", default=DEFAULT_STARTUP_TIMEOUT)
_starting = ContextVar("waiting_for_game_start", default=False)
_deadline: ContextVar[float | None] = ContextVar("switch_deadline", default=None)


class _SwitchStopped(Exception):
    """停止时退出账号切换线程，之后才能归还游戏窗口。"""


def _extend_deadline(target: float) -> None:
    current = _deadline.get()
    if current is not None and target > current:
        _deadline.set(target)


def _pause(seconds: float) -> None:
    deadline = _deadline.get()
    if deadline is not None:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise RuntimeError("启动或账切超时")
        seconds = min(seconds, remaining)
    stop = _stop_event.get()
    if stop is None:
        time.sleep(seconds)
    elif stop.wait(seconds):
        raise _SwitchStopped()


# ── 鸣潮客户端窗口识别（与 Okww/AutoProxy 的 _WUWA_CLIENT_PROCESS 一致）──
_WUWA_CLASS = "UnrealWindow"
_WUWA_PROCESS = "Client-Win64-Shipping.exe"

# 游戏窗口就绪宽限期：进程拉起到 UnrealWindow 窗口可见通常存在启动延迟，且设备
# 性能越差窗口创建/亮相越慢。账号切换紧随脚本配置的定长 WaitTime 之后立即执行，
# 须在宽限期内轮询等待窗口就绪，否则慢设备会误报「未找到鸣潮游戏窗口」。
# 窗口轮询间隔。
_WINDOW_POLL_INTERVAL = 1.0
# 切号入口的进程消失宽限期：游戏自更新/启动交接会「旧进程退出→数秒后新进程
# 出现」（_wait_game_restart 等旧窗口退出最长 120s，交接是真实且可达分钟级的
# 流程），进程消失后不得立即判死。持续消失超过该宽限期仍无进程也无窗口，才判
# 永久退出快速失败；长交接（>宽限期）原本也会因窗口宽限超时而失败，报错更准确。
_PROCESS_GONE_GRACE_SECONDS = 30.0
# 启动界面稳定等待：窗口已出现但尚未进入可执行登录态（仍停在警告/加载/游戏内更新
# 过渡帧）时，在硬上限内轮询等待「登录页」或「已登录主菜单」出现。鸣潮更新由 MAS
# 启动前预更新，游戏内更新概率较低，但仍以「进展续延」应答长加载：界面仍在变化时
# 持续顺延，长时间无进展才判失败并交由返回登录流程兜底。
_IN_GAME_UPDATE_TIMEOUT = 1800.0
# 长时间无进展判定：界面静止达到该时长仍未进入登录态则视为卡死，提前交还兜底流程。
_IN_GAME_STALL_SECONDS = 60.0
# 游戏内更新/加载等待的轮询间隔（比窗口等待更宽松，降低长等待期 OCR 负载）。
_IN_GAME_POLL_INTERVAL = 3.0
# 游戏内更新完成提示重启：弹窗正文「更新完成，游戏即将重启。」。判据只认
# 高区分度的「游戏即将重启」——「更新完成」较通用（公告正文可能含），两短语
# 同屏 AND 又会因 OCR 切分/截断漏触发，单选高区分度短语兼顾两侧。
_RESTART_PROMPT_TEXTS = ("游戏即将重启",)
# 点「确认」后等旧窗口退出的时限。
_RESTART_WINDOW_WAIT_SECONDS = 120.0
# 游戏内公告弹窗特征：弹窗顶部「推荐/公告/资讯」页签中的「资讯」——标题画面
# 右侧竖排仅「公告」按钮，不会与之混淆；已实测 ESC 可关闭该弹窗。
_ANNOUNCEMENT_POPUP_TEXTS = ("资讯",)
# 公告弹窗 ESC 尝试次数上限：正常关闭 1-2 次即消失，反复命中说明关不掉
_ANNOUNCEMENT_ESCAPE_LIMIT = 5
# 游戏内忙碌态：内部下载与编译着色器的底部进度行（「正在下载： x/x」「正在编译
# 着色器 xx%」）。识别后跳过静止卡死判定（进度会动但速度可能长时间接近 0），
# 改用自该态首见起 60 分钟硬上限防意外；阶段切换（下载→编译着色器）时重新计时。
_IN_GAME_BUSY_TEXTS = ("正在下载", "正在编译着色器")
_IN_GAME_BUSY_LIMIT_SECONDS = 3600.0
# 忙碌态阶段切换次数上限：正常「下载→编译着色器」只切换一次，反复横跳说明
# 识别不稳或环境异常，超过后按未知状态走兜底
_BUSY_PHASE_SWITCH_LIMIT = 6
# 跟随游戏自重启的次数上限：正常「游戏内更新→重启」只发生一次，超出视为异常。
_MAX_GAME_RESTARTS = 3
# 点击标题「进入游戏」后等待可执行登录态的时限：已登录时游戏会直接进入主场景
# （非登录态），超时后交由返回登录流程兜底登出，不等满 30 分钟。
_TITLE_FOLLOW_SECONDS = 90.0

# 截图基准分辨率（16:9），OCR 与点击均在此坐标空间计算后再映射回真实窗口
_FRAME_WIDTH = _game_window.FRAME_WIDTH
_FRAME_HEIGHT = _game_window.FRAME_HEIGHT

# 异常与日志里的窗口称呼
_WINDOW_LABEL = "鸣潮游戏窗口"

# 登录表单判定区域（相对 1080p 帧，对齐 ok-ww box_of_screen(0.3, 0.3, 0.7, 0.8)）
_LOGIN_ROI: _tool_ocr.Box = (576, 324, 1344, 864)
# 仅在登录页出现的文本，用于判定「已处于登录界面 / 登录成功」
_LOGIN_PAGE_TEXTS = ("其他登录方式",)
# 已登录主菜单判定文本（登录界面但无输入框：退出/公告/工具/账号/设置 + 登录状态）
_LOGGED_IN_MENU_TEXTS = ("登录状态", "点击连接")

# 掩码账号形如 123****5678，OCR 可能识别为半角、全角或混合星号。
_MASKED_ACCOUNT = re.compile(r"\d{3}[*＊]+\d{4}")
_MASKED_SUFFIX = re.compile(r"\d+[*＊]+(\d{4})")


# ── 窗口定位 ────────────────────────────────────────────────────────────


def _probe_game_hwnd(client_path: Path) -> int | None:
    """单次枚举鸣潮主窗口；重启交接期间没有窗口是合法状态。"""
    return _game_window.find_window(_WUWA_PROCESS, _WUWA_CLASS, exe_path=client_path)


def _find_game_hwnd(
    *, client_path: Path, wait: bool = True, fail_on_exit: bool = False
) -> int:
    """按客户端可执行文件、进程名和窗口类定位这一安装的鸣潮主窗口。

    用 ``EnumWindows + psutil.Process(pid).name()`` 而非 process_iter 的 name 属性，
    规避提权进程 name 读取被拒导致的漏判；同进程存在多个窗口时取面积最大者。

    Args:
        client_path: 切号开始时确定的客户端路径，同名的其他安装不参与匹配。
        wait: 为 True 时在宽限期 ``_startup_timeout.get()`` 内轮询等待窗口就绪，
            以吸收进程拉起后窗口延迟亮相的启动阶段；为 False 时单次枚举立即返回。
        fail_on_exit: 切号入口专用。为 True 时，等待期间观察到鸣潮进程先出现后
            全部消失，且持续 ``_PROCESS_GONE_GRACE_SECONDS`` 仍无进程也无窗口
            （窗口不会再出现）才抛错；消失宽限期容忍游戏自更新/启动交接的短暂
            缺席。从未观察到进程（启动延迟）不触发，保持宽限轮询。默认 False：
            重启换新窗口等进程缺席属预期的调用方维持原语义。

    Raises:
        RuntimeError: 宽限期结束仍未定位到鸣潮游戏窗口；或 ``fail_on_exit`` 且
            鸣潮进程先出现后持续消失超过宽限期。
    """
    if not wait:
        hwnd = _probe_game_hwnd(client_path)
        if hwnd is None:
            raise RuntimeError(
                f"未找到鸣潮游戏窗口（进程 {_WUWA_PROCESS}，窗口类 {_WUWA_CLASS}）"
            )
        return hwnd
    return _game_window.wait_window(
        _WUWA_PROCESS,
        _WUWA_CLASS,
        exe_path=client_path,
        alive=lambda: client_running(client_path),
        timeout=_startup_timeout.get(),
        label="鸣潮游戏",
        poll_interval=_WINDOW_POLL_INTERVAL,
        gone_grace=_PROCESS_GONE_GRACE_SECONDS if fail_on_exit else None,
        pause=_pause,
    )


# ── 截图 / 交互（前台 pyautogui + DPI 适配）─────────────────────────────


def _activate_window(hwnd: int) -> None:
    if not _owns_window(hwnd, win32gui.GetForegroundWindow()):
        _game_window.activate_window(hwnd, label=_WINDOW_LABEL, pause=_pause)


def _client_size(hwnd: int, *, label: str = _WINDOW_LABEL) -> tuple[int, int]:
    width, height = _game_window.client_size(hwnd, label=label)
    if label == _WINDOW_LABEL:
        _game_window.warn_non_16_9(width, height, label=label)
    return width, height


def _capture_window(hwnd: int, *, activate: bool = True) -> np.ndarray:
    _pause(0)
    # Startup can briefly bring a modal dialog or the login SDK to the foreground.
    # Wait for the game to regain focus before reading the screen again.
    deadline = time.monotonic() + 12
    while win32gui.IsWindow(hwnd) and not _owns_window(
        hwnd, win32gui.GetForegroundWindow()
    ):
        if time.monotonic() >= deadline:
            break
        _pause(0.25)
    _require_foreground(hwnd)
    return _game_window.capture_window(hwnd, label=_WINDOW_LABEL, activate=activate)


def _read_texts(hwnd: int, roi: _tool_ocr.Box | None = None) -> list[_tool_ocr.OCRItem]:
    frame = _capture_window(hwnd, activate=False)
    return _tool_ocr.ocr_image(frame, roi)


def _screen_center(
    hwnd: int, box: _tool_ocr.Box, *, label: str = _WINDOW_LABEL
) -> tuple[int, int]:
    width, height = _client_size(hwnd, label=label)
    x, y, box_width, box_height = box
    return win32gui.ClientToScreen(
        hwnd,
        (
            round((x + box_width / 2) * width / _FRAME_WIDTH),
            round((y + box_height / 2) * height / _FRAME_HEIGHT),
        ),
    )


def _click_box(
    hwnd: int,
    box: _tool_ocr.Box,
    *,
    activate: bool = False,
    after_sleep: float | None = None,
    owned_popup: int | None = None,
    label: str = _WINDOW_LABEL,
) -> None:
    """点击 1080p 坐标空间中的一个文字框中心。"""
    with per_monitor_dpi():
        if activate:
            _activate_window(hwnd)
        _require_foreground(hwnd)
        _game_window.require_input_access(hwnd, label=label)
        screen_x, screen_y = _screen_center(hwnd, box, label=label)
        original_position = pyautogui.position()
        clicked = False
        try:
            pyautogui.moveTo(screen_x, screen_y)
            _pause(_timing.get().click_delay)
            _require_foreground(hwnd)
            target = win32gui.WindowFromPoint((screen_x, screen_y))
            if target != owned_popup and not _owns_window(hwnd, target):
                raise RuntimeError("点击位置被其他窗口遮挡")
            pyautogui.click(screen_x, screen_y)
            clicked = True
            _pause(_timing.get().control_wait if after_sleep is None else after_sleep)
        finally:
            if clicked:
                pyautogui.moveTo(*original_position)


def _click_point(
    hwnd: int, px: int, py: int, *, after_sleep: float | None = None
) -> None:
    _click_box(hwnd, (px, py, 1, 1), after_sleep=after_sleep)


def _press_escape(hwnd: int) -> None:
    _activate_window(hwnd)
    _pause(0)
    _require_foreground(hwnd)
    _game_window.require_input_access(hwnd, label=_WINDOW_LABEL)
    pyautogui.press("esc")
    _pause(_timing.get().control_wait)


# ── OCR 文本判定辅助 ─────────────────────────────────────────────────────


def _find_text(
    items: list[_tool_ocr.OCRItem], keywords: tuple[str, ...]
) -> _tool_ocr.Box | None:
    for text, box in items:
        if any(keyword in text for keyword in keywords):
            return box
    return None


def _wait_ocr_text(
    hwnd: int,
    keywords: tuple[str, ...],
    *,
    roi: _tool_ocr.Box | None = None,
    timeout: int,
) -> _tool_ocr.Box | None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        box = _find_text(_read_texts(hwnd, roi), keywords)
        if box is not None:
            return box
        _pause(1)
    return None


def _on_login_page(hwnd: int) -> bool:
    return _find_text(_read_texts(hwnd, _LOGIN_ROI), _LOGIN_PAGE_TEXTS) is not None


def _on_logged_in_menu(hwnd: int) -> bool:
    """已登录主菜单（登录界面但无输入框）：出现 登录状态/点击连接。"""
    return _find_text(_read_texts(hwnd), _LOGGED_IN_MENU_TEXTS) is not None


def _find_confirm_logout_box(items: list[_tool_ocr.OCRItem]) -> _tool_ocr.Box | None:
    """在 OCR 条目中定位弹窗中的「确认登出」按钮。

    只认「登出」，不认裸「退出」——主菜单右侧有「退出」（退出游戏）按钮，
    弹窗未打开时绝不能误点；弹窗说明文本「确认登出账号？」含问号需排除，
    按钮文本恰为「确认登出」。
    """
    candidates = [(text, box) for text, box in items if "登出" in text]
    if not candidates:
        return None
    # 精确等于按钮文本
    for text, box in candidates:
        if text == "确认登出":
            logger.info("OK-WW 登出按钮精确命中「确认登出」")
            return box
    # 排除说明文本（含问号）后取含「登出」的候选，多个命中取最右（按钮在弹窗右侧）
    filtered = [(t, b) for t, b in candidates if "？" not in t and "?" not in t]
    if filtered:
        _, box = max(filtered, key=lambda item: item[1][0] + item[1][2])
        logger.debug("已识别登出按钮")
        return box
    logger.debug("未识别到登出按钮")
    return None


def _post_logout(hwnd: int, on_log: Callable[[str], None]) -> None:
    """点击确认登出后：点一下画面中央触发输入框，识别到「登录」再返回。"""
    on_log("已点击确认登出，正在等待登录输入框")
    if _on_login_page(hwnd):
        return
    _click_point(
        hwnd,
        _FRAME_WIDTH // 2,
        _FRAME_HEIGHT // 2,
        after_sleep=_timing.get().transition_wait,
    )
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        if _on_login_page(hwnd):
            on_log("已识别登录页")
            return
        _pause(1)
    on_log("等待登录输入框超时（30s 未识别到「登录」）")
    raise RuntimeError("等待登录输入框超时（30s 未识别到「登录」）")


def _logout_from_menu(hwnd: int, on_log: Callable[[str], None]) -> None:
    """已登录主菜单 -> 打开账号菜单 -> 点「确认登出」-> 弹登录输入框。

    右侧竖排按钮（1080p）：退出193 公告317 工具450 账号576 设置709。
    账号按钮候选点击后，优先按 OCR「确认登出」文本定位按钮。
    """
    on_log("检测到已登录主菜单，正在登出当前账号")
    for label, y in (("账号", 576), ("账号上方", 505), ("工具", 450)):
        confirm = _find_confirm_logout_box(_read_texts(hwnd))
        if confirm is not None:
            _click_box(hwnd, confirm, after_sleep=_timing.get().control_wait)
            _post_logout(hwnd, on_log)
            return
        on_log(f"尝试点击右侧{label}按钮区域打开账号菜单")
        _click_point(
            hwnd, round(0.93 * _FRAME_WIDTH), y, after_sleep=_timing.get().control_wait
        )
        confirm = _find_confirm_logout_box(_read_texts(hwnd))
        if confirm is not None:
            _click_box(hwnd, confirm, after_sleep=_timing.get().control_wait)
            _post_logout(hwnd, on_log)
            return
    raise RuntimeError("未找到「确认登出」入口，请人工确认主菜单登出按钮位置")


def _frame_signature(frame: np.ndarray) -> int:
    """对下采样的帧做哈希，用于判断界面是否仍在变化（有更新/加载进展）。"""
    small = frame[::40, ::40]
    return hash(small.tobytes())


def _find_busy_keyword(items: list[_tool_ocr.OCRItem]) -> str | None:
    """识别游戏内忙碌态（内部下载/编译着色器）的关键词；未识别返回 None。"""
    for text, _ in items:
        for keyword in _IN_GAME_BUSY_TEXTS:
            if keyword in text:
                return keyword
    return None


def _find_title_enter_box(items: list[_tool_ocr.OCRItem]) -> _tool_ocr.Box | None:
    """定位标题界面的「进入游戏」入口（重启后游戏会停在标题界面）。

    登录态标题顶部栏为「账号掩码 + 进入游戏」（OCR 可能合并成一条，如
    ``130****6220进入游戏``，也可能拆开），以「画面中出现掩码账号」为标题
    上下文判据，避免把调度台日志里的「进入游戏」字样误认成标题界面。
    """
    if not any(_MASKED_ACCOUNT.search(text) for text, _ in items):
        return None
    return _find_text(items, ("进入游戏",))


def _has_restart_prompt(items: list[_tool_ocr.OCRItem]) -> bool:
    """重启提示判定：只认高区分度短语「游戏即将重启」，避免误报与漏报。"""
    return _find_text(items, _RESTART_PROMPT_TEXTS) is not None


def _wait_game_restart(
    hwnd: int, on_log: Callable[[str], None], *, client_path: Path
) -> int:
    """点「确认」重启后：等旧窗口退出，再等一个**不同**的新窗口出现并返回。

    旧窗口等待超时（游戏卡在自重启中，或确认未真正触发重启）时不接受旧窗口
    冒充新窗口：明确抛错交由调度重试，避免继续操作一个语义上已「即将重启」的
    旧进程。
    """
    exit_deadline = time.monotonic() + _RESTART_WINDOW_WAIT_SECONDS
    while time.monotonic() < exit_deadline and win32gui.IsWindow(hwnd):
        _pause(1)
    if win32gui.IsWindow(hwnd):
        raise RuntimeError(
            f"点击确认重启后游戏窗口在 {_RESTART_WINDOW_WAIT_SECONDS:g}s 内"
            "仍未退出，重启可能未生效，请人工确认游戏状态"
        )
    on_log("游戏窗口已退出，正在等待游戏重启...")
    # 复用窗口宽限轮询等新窗口亮相；句柄必须不同于旧窗口，防止把尚未退出的
    # 旧窗口（或其残影）当成重启后的新窗口
    restart_deadline = time.monotonic() + _startup_timeout.get()
    while True:
        new_hwnd = _probe_game_hwnd(client_path)
        if new_hwnd is not None and new_hwnd != hwnd:
            break
        if time.monotonic() >= restart_deadline:
            raise RuntimeError(
                f"游戏重启后 {_startup_timeout.get():g}s 内未出现新的游戏窗口，"
                "请人工确认游戏状态"
            )
        logger.info(f"游戏重启后新窗口暂未出现，{_WINDOW_POLL_INTERVAL:g} 秒后重试...")
        _pause(_WINDOW_POLL_INTERVAL)
    # 后续截图与点击均不激活窗口，先置前一次保证落点正确
    _activate_window(new_hwnd)
    return new_hwnd


def _wait_for_actionable_state(
    hwnd: int, on_log: Callable[[str], None], *, client_path: Path
) -> int:
    """等待进入可执行的登录态（登录页或已登录主菜单），返回（可能重启后的）窗口句柄。

    游戏窗口刚出现时可能仍停在启动过渡帧（警告弹窗、加载条、游戏内更新、自动登录等），
    此时登录页与主菜单两态都不命中。故按以下优先级处理过渡态：

    - 命中任意态 → 返回，由调用方按对应态执行（登录页→选择登录，主菜单→登出）；
    - 「更新完成，游戏即将重启」提示 → 点「确认」，等游戏自重启后换新窗口，
      **继续留在本循环等待**（重启后还要经过启动画面/标题界面，提前返回会让
      返回登录兜底的盲点点击落在标题画面上，把游戏点进主场景跳过切号）；
    - 游戏内忙碌态（内部下载/编译着色器）→ 跳过静止卡死判定持续等待，
      自该态首见起最多 ``_IN_GAME_BUSY_LIMIT_SECONDS``（防意外硬上限）；
    - 公告弹窗（「资讯」页签特征）→ ESC 关闭后继续等待；
    - 标题「进入游戏」界面（顶部栏含账号掩码）→ 点击进入游戏：已登录时游戏
      直接进主场景，短等待内未出现登录态即交由返回登录流程兜底登出；
    - 界面持续 ``_IN_GAME_STALL_SECONDS`` 无任何进展且仍非登录态 → 判卡死，交还调用方
      走「ESC→终端→返回登录」兜底（覆盖已直接进入游戏主场景的情形）。

    进度日志按约 5 条/轮询节流，避免向调度台频繁刷屏。
    """
    deadline = time.monotonic() + _IN_GAME_UPDATE_TIMEOUT
    last_progress = time.monotonic()
    stall_limit = _startup_timeout.get() if _starting.get() else _IN_GAME_STALL_SECONDS
    last_sig: int | None = None
    items_full: list[_tool_ocr.OCRItem] = []
    on_login_page = False
    busy_seen: tuple[str, float] | None = None
    busy_switches = 0
    restart_count = 0
    announcement_escapes = 0
    title_clicked_at: float | None = None
    iter_count = 0
    next_world_probe = time.monotonic() + _timing.get().scene_probe
    while time.monotonic() < deadline:
        iter_count += 1
        frame = _capture_window(hwnd, activate=False)
        sig = _frame_signature(frame)
        if sig != last_sig:
            # 画面有变化才跑 OCR；帧哈希未变时沿用上次识别结果
            items_full = _tool_ocr.ocr_image(frame)
            on_login_page = (
                _find_text(_tool_ocr.ocr_image(frame, _LOGIN_ROI), _LOGIN_PAGE_TEXTS)
                is not None
            )
            last_sig = sig
            last_progress = time.monotonic()
        maintenance_text = find_game_maintenance_text(text for text, _ in items_full)
        if maintenance_text is not None:
            raise GameMaintenanceDetected("鸣潮服务器未开放")
        if on_login_page or _find_text(items_full, _LOGGED_IN_MENU_TEXTS) is not None:
            return hwnd
        # 游戏内更新完成提示重启：点「确认」后游戏自行重启，换新窗口后继续在
        # 本循环等待可执行登录态
        if _has_restart_prompt(items_full):
            confirm_box = _find_text(items_full, ("确认",))
            if confirm_box is not None:
                if restart_count >= _MAX_GAME_RESTARTS:
                    on_log(
                        "游戏重启次数超出预期，停止跟随重启，按未知状态走返回登录流程"
                    )
                    break
                restart_count += 1
                on_log("检测到「更新完成，游戏即将重启」提示，点击确认重启游戏...")
                _click_box(hwnd, confirm_box, after_sleep=_timing.get().transition_wait)
                hwnd = _wait_game_restart(hwnd, on_log, client_path=client_path)
                # 新窗口从头走启动画面：重置判定基准并重新给足等待窗口
                last_sig = None
                items_full = []
                on_login_page = False
                busy_seen = None
                busy_switches = 0
                announcement_escapes = 0
                title_clicked_at = None
                next_world_probe = time.monotonic() + _timing.get().scene_probe
                last_progress = time.monotonic()
                deadline = max(deadline, time.monotonic() + _IN_GAME_UPDATE_TIMEOUT)
                _extend_deadline(deadline + 180)
                continue
        # 游戏内忙碌态：内部下载/编译着色器进行中，跳过静止卡死判定持续等待；
        # 优先级高于公告弹窗（弹窗背后的下载条仍可见，此时不能误按 ESC）
        busy_keyword = _find_busy_keyword(items_full)
        if busy_keyword is not None:
            now = time.monotonic()
            if busy_seen is None:
                busy_seen = (busy_keyword, now)
                deadline = max(deadline, now + _IN_GAME_BUSY_LIMIT_SECONDS)
                _extend_deadline(deadline + 180)
                on_log(f"检测到游戏内「{busy_keyword}」，等待游戏处理完成...")
            elif busy_seen[0] != busy_keyword:
                # 阶段切换（下载→编译着色器）重新计时；次数设上限防反复横跳
                # 绕过硬上限
                busy_switches += 1
                if busy_switches > _BUSY_PHASE_SWITCH_LIMIT:
                    on_log(
                        "游戏内忙碌态阶段反复切换，停止等待，按未知状态走返回登录流程"
                    )
                    break
                busy_seen = (busy_keyword, now)
                deadline = max(deadline, now + _IN_GAME_BUSY_LIMIT_SECONDS)
                _extend_deadline(deadline + 180)
                on_log(f"游戏内进入「{busy_keyword}」阶段，重新计时...")
            elif now - busy_seen[1] >= _IN_GAME_BUSY_LIMIT_SECONDS:
                on_log(
                    f"游戏内「{busy_keyword}」超过 "
                    f"{_IN_GAME_BUSY_LIMIT_SECONDS / 60:g} 分钟仍未完成，按卡死处理"
                )
                break
            if iter_count % 5 == 0:
                on_log(f"游戏内「{busy_keyword}」进行中，等待完成...")
            _pause(_IN_GAME_POLL_INTERVAL)
            continue
        busy_seen = None
        # 公告弹窗：已实测 ESC 可关闭，关掉后继续等待登录态；但要设次数上限——
        # 本分支在 stall 判定之前 continue，若 ESC 关不掉会绕过静止卡死保护
        if _find_text(items_full, _ANNOUNCEMENT_POPUP_TEXTS) is not None:
            announcement_escapes += 1
            if announcement_escapes > _ANNOUNCEMENT_ESCAPE_LIMIT:
                on_log("公告弹窗多次 ESC 未能关闭，停止等待，按未知状态走返回登录流程")
                break
            on_log("检测到游戏内公告弹窗，按 ESC 关闭后继续等待...")
            _press_escape(hwnd)
            _pause(1)
            continue
        # 标题「进入游戏」界面：重启后必经。合并条目「130****6220进入游戏」中
        # 按钮在右半段，偏右点击避开账号文本；已登录时点击后直接进主场景
        title_box = _find_title_enter_box(items_full)
        if title_box is not None:
            # 只记首次点击时刻并自带上限：反复点击仍停在标题时停止，不让本分支
            # 的 continue 绕过下面的标题超时判定
            if title_clicked_at is None:
                title_clicked_at = time.monotonic()
            elif time.monotonic() - title_clicked_at >= _TITLE_FOLLOW_SECONDS:
                on_log("标题「进入游戏」多次点击未推进，按未知状态走返回登录流程")
                break
            on_log("检测到标题「进入游戏」界面，点击进入游戏...")
            x, y, width, height = title_box
            _click_point(
                hwnd,
                x + round(width * 0.8),
                y + height // 2,
                after_sleep=_timing.get().transition_wait,
            )
            last_sig = None
            last_progress = time.monotonic()
            continue
        # 点「进入游戏」后既非登录页也非已登录主菜单（多半已进入主场景），
        # 交由返回登录流程兜底登出，不再等满 30 分钟
        if (
            title_clicked_at is not None
            and time.monotonic() - title_clicked_at >= _TITLE_FOLLOW_SECONDS
        ):
            break
        if items_full and time.monotonic() >= next_world_probe:
            if _open_terminal_if_ready(hwnd, items_full):
                return hwnd
            next_world_probe = time.monotonic() + _timing.get().scene_probe
        if time.monotonic() - last_progress >= stall_limit:
            break
        if iter_count % 5 == 0:
            on_log(
                "鸣潮仍在启动/游戏内更新或加载过渡帧中，等待进入登录页或已登录主菜单..."
            )
        _pause(1)
    on_log("等待进入可执行登录态超时或长时间无进展，按未知状态走返回登录流程")
    return hwnd


def _switch_to_login(
    hwnd: int, on_log: Callable[[str], None], *, client_path: Path
) -> int:
    """回到登录界面；已处于登录页直接返回，主菜单走登出，其余（含游戏主场景）走游戏内返回。

    窗口可能在等待期间被游戏自重启替换，返回最新窗口句柄。
    """
    hwnd = _wait_for_actionable_state(hwnd, on_log, client_path=client_path)

    if _on_login_page(hwnd):
        on_log("已处于登录界面，跳过返回登录")
        return hwnd
    if _on_logged_in_menu(hwnd):
        _logout_from_menu(hwnd, on_log)
        if _on_login_page(hwnd):
            return hwnd
        on_log("登出后仍未出现登录输入框，继续走游戏内返回登录流程")

    on_log("正在返回登录界面")
    _press_escape(hwnd)
    if _wait_ocr_text(hwnd, ("终端",), timeout=30) is None:
        raise RuntimeError("未能打开游戏内终端菜单，请人工确认游戏画面后重试")
    _click_point(
        hwnd,
        round(0.04 * _FRAME_WIDTH),
        round(0.96 * _FRAME_HEIGHT),
        after_sleep=_timing.get().control_wait,
    )
    back_box = _wait_ocr_text(hwnd, ("返回登录",), timeout=30)
    if back_box is None:
        raise RuntimeError("未在终端菜单中识别到「返回登录」入口，请人工确认后重试")
    _click_box(hwnd, back_box, after_sleep=_timing.get().transition_wait)
    if (
        _wait_ocr_text(
            hwnd,
            _LOGIN_PAGE_TEXTS,
            roi=_LOGIN_ROI,
            timeout=60,
        )
        is None
    ):
        # 不能在等待超时后假报「已返回登录界面」：盲点可能误触登录进入游戏，
        # 此时画面无掩码账号，继续选号必然失败且更难排查，必须显式失败留证。
        raise RuntimeError(
            "返回登录流程结束但未识别到登录界面（60s 未出现「其他登录方式」），"
            "可能误入了游戏内画面，请人工确认后重试"
        )
    on_log("已返回登录界面")
    return hwnd


def _owns_window(hwnd: int, candidate: int) -> bool:
    if candidate == hwnd:
        return True
    if not candidate:
        return False
    # The real login form is an owned Win32 dialog, even though the Unreal
    # window still supplies the capture bounds and position for clicks.
    try:
        if win32gui.IsChild(hwnd, candidate):
            return True
        return (
            win32gui.GetAncestor(candidate, win32con.GA_ROOTOWNER) == hwnd
            and win32process.GetWindowThreadProcessId(candidate)[1]
            == win32process.GetWindowThreadProcessId(hwnd)[1]
        )
    except win32gui.error:
        return False


def _require_foreground(hwnd: int) -> None:
    if not _owns_window(hwnd, win32gui.GetForegroundWindow()):
        raise RuntimeError("鸣潮窗口已失去焦点，请保持窗口在前台")


def client_running(client_path: Path) -> bool:
    try:
        wanted = client_path.resolve()
    except OSError:
        wanted = client_path
    access_denied = False
    for process in psutil.process_iter(["name"]):
        name = process.info.get("name")
        if not name or name.casefold() != _WUWA_PROCESS.casefold():
            continue
        try:
            exe = process.exe()
        except psutil.AccessDenied:
            access_denied = True
            continue
        except (psutil.NoSuchProcess, psutil.ZombieProcess):
            continue
        if exe:
            try:
                resolved = Path(exe).resolve()
            except OSError:
                resolved = Path(exe)
            if resolved == wanted:
                return True
    if access_denied:
        raise RuntimeError(
            "检测到鸣潮客户端可能以管理员权限运行，请以管理员身份运行本工具后重试"
        )
    return False


def _visible_accounts(
    items: list[_tool_ocr.OCRItem],
) -> list[tuple[str, _tool_ocr.Box]]:
    return [
        (match.group(1), box)
        for text, box in items
        if (match := _MASKED_SUFFIX.search(text))
    ]


def _displayed_account(hwnd: int) -> str | None:
    items = _read_texts(hwnd, _LOGIN_ROI)
    accounts = _visible_accounts(items)
    if len(accounts) == 1 and _find_text(items, _LOGIN_PAGE_TEXTS) is not None:
        return accounts[0][0]
    return None


class _ComboBoxInfo(ctypes.Structure):
    _fields_ = [
        ("size", wintypes.DWORD),
        ("item", wintypes.RECT),
        ("button", wintypes.RECT),
        ("button_state", wintypes.DWORD),
        ("combo", wintypes.HWND),
        ("edit", wintypes.HWND),
        ("listbox", wintypes.HWND),
    ]


def _account_popup(hwnd: int, field: _tool_ocr.Box) -> int | None:
    with per_monitor_dpi():
        control = win32gui.WindowFromPoint(_screen_center(hwnd, field))
    if not _owns_window(hwnd, control) or win32gui.GetClassName(control) != "ComboBox":
        return None
    info = _ComboBoxInfo()
    info.size = ctypes.sizeof(info)
    get_info = ctypes.windll.user32.GetComboBoxInfo
    get_info.argtypes = (wintypes.HWND, ctypes.POINTER(_ComboBoxInfo))
    get_info.restype = wintypes.BOOL
    if get_info(control, ctypes.byref(info)):
        return info.listbox
    return None


def _list_message(popup: int, message: int, index: int = 0, pointer: int = 0) -> int:
    send = ctypes.windll.user32.SendMessageTimeoutW
    send.argtypes = (
        wintypes.HWND,
        wintypes.UINT,
        wintypes.WPARAM,
        wintypes.LPARAM,
        wintypes.UINT,
        wintypes.UINT,
        ctypes.POINTER(ctypes.c_size_t),
    )
    send.restype = wintypes.LPARAM
    result = ctypes.c_size_t()
    if not send(
        popup,
        message,
        index,
        pointer,
        win32con.SMTO_ABORTIFHUNG,
        500,
        ctypes.byref(result),
    ):
        raise RuntimeError("未能读取鸣潮登录账号列表")
    return ctypes.c_ssize_t(result.value).value


def _native_option_index(popup: int, suffix: str) -> int:
    # The Win32 ComboBox exposes the same masked labels it displays. Counting the
    # entire list also catches a duplicate suffix on a different scroll page.
    count = _list_message(popup, win32con.LB_GETCOUNT)
    if count < 0:
        raise RuntimeError("未能读取鸣潮登录账号列表")
    matches = []
    for index in range(count):
        size = _list_message(popup, win32con.LB_GETTEXTLEN, index)
        if not 0 < size <= 256:
            continue
        label = ctypes.create_unicode_buffer(512)
        if (
            _list_message(popup, win32con.LB_GETTEXT, index, ctypes.addressof(label))
            != size
        ):
            raise RuntimeError("读取账号列表时列表发生变化")
        masked = _MASKED_SUFFIX.fullmatch(label.value)
        if masked is not None and masked.group(1) == suffix:
            matches.append(index)
    if len(matches) > 1:
        raise RuntimeError("登录列表有多个相同尾号的账号")
    if not matches:
        raise RuntimeError("鸣潮登录列表中没有该账号，请先在游戏中保存对应账号")
    return matches[0]


def _visible_popup_options(
    hwnd: int, field: _tool_ocr.Box, popup: int | None
) -> list[tuple[str, _tool_ocr.Box]]:
    if popup:
        items = _visible_accounts(_read_texts(hwnd))
        with per_monitor_dpi():
            return [
                (suffix, box)
                for suffix, box in items
                if win32gui.WindowFromPoint(_screen_center(hwnd, box)) == popup
            ]
    return [
        (suffix, box)
        for suffix, box in _visible_accounts(_read_texts(hwnd, _LOGIN_ROI))
        if box[1] > field[1] + field[3] / 2
    ]


def _choose_account(hwnd: int, suffix: str) -> None:
    for _ in range(3):
        items = _read_texts(hwnd, _LOGIN_ROI)
        current = _visible_accounts(items)
        if not current:
            _pause(1)
            continue
        current_suffix, field = min(current, key=lambda account: account[1][1])
        popup = _account_popup(hwnd, field)
        native_index = _native_option_index(popup, suffix) if popup else None
        popup_open = bool(popup and win32gui.IsWindowVisible(popup))
        if (
            popup
            and not popup_open
            and len(current) == 1
            and current_suffix == suffix
            and _find_text(items, _LOGIN_PAGE_TEXTS) is not None
        ):
            return
        if not popup_open:
            _click_box(hwnd, field, after_sleep=_timing.get().control_wait)
        if popup and native_index is not None and win32gui.IsWindowVisible(popup):
            _list_message(popup, win32con.LB_SETTOPINDEX, native_index)
            _pause(_timing.get().click_delay)
        options = [
            box
            for candidate, box in _visible_popup_options(hwnd, field, popup)
            if candidate == suffix
        ]
        if len(options) > 1:
            raise RuntimeError("登录列表有多个相同尾号的账号")
        if options:
            _click_box(
                hwnd,
                options[0],
                after_sleep=_timing.get().control_wait,
                owned_popup=popup,
            )
        elif not popup or win32gui.IsWindowVisible(popup):
            _click_box(hwnd, field, after_sleep=_timing.get().control_wait)
        if (options or current_suffix == suffix) and _displayed_account(hwnd) == suffix:
            return
    raise RuntimeError("未能在登录页确认目标账号，请检查游戏中是否已保存该账号")


def _check_login_blockers(items: list[_tool_ocr.OCRItem]) -> None:
    if find_game_maintenance_text(text for text, _ in items):
        raise GameMaintenanceDetected("鸣潮服务器未开放")
    if _find_text(items, ("安全验证", "滑块验证", "短信验证", "验证码")):
        raise RuntimeError("游戏要求人工验证")


def _entry_button(items: list[_tool_ocr.OCRItem]) -> _tool_ocr.Box | None:
    return _find_title_enter_box(items) or _find_text(items, ("点击连接",))


def _submit_login(hwnd: int, suffix: str, *, timeout: int = 90) -> None:
    deadline = time.monotonic() + timeout
    next_click = 0.0
    attempts = 0
    ready_frames = 0
    while time.monotonic() < deadline:
        items = _read_texts(hwnd)
        _check_login_blockers(items)
        form_visible = _find_text(items, _LOGIN_PAGE_TEXTS) is not None
        if not form_visible and _entry_button(items):
            ready_frames += 1
            if ready_frames >= 2:
                return
        else:
            ready_frames = 0
        if form_visible and attempts < 3 and time.monotonic() >= next_click:
            form = _read_texts(hwnd, _LOGIN_ROI)
            accounts = _visible_accounts(form)
            login = next((box for text, box in form if text == "登录"), None)
            if len(accounts) == 1 and accounts[0][0] == suffix and login:
                _click_box(hwnd, login, after_sleep=_timing.get().transition_wait)
                attempts += 1
                next_click = time.monotonic() + 4
        _pause(1)
    if not attempts:
        raise RuntimeError("未能在目标账号的登录页识别并提交登录")
    raise RuntimeError("等待登录后待连接画面超时")


def _enter_game(
    hwnd: int, on_log: Callable[[str], None], *, timeout: int = 180
) -> None:
    deadline = time.monotonic() + timeout
    next_entry_click = 0.0
    entry_attempts = 0
    next_ready_probe = time.monotonic() + _timing.get().scene_probe
    waiting_for_reward = False
    while time.monotonic() < deadline:
        items = _read_texts(hwnd)
        _check_login_blockers(items)
        reward = _find_text(items, ("观测卡奖励", "点击领取今日"))
        if reward:
            if not waiting_for_reward:
                on_log("游戏已加载，请先处理屏幕上的奖励弹窗")
            waiting_for_reward = True
            _pause(2)
            continue
        waiting_for_reward = False
        # These labels identify controls in the in-game Terminal menu.
        if time.monotonic() >= next_ready_probe and not _on_login_page(hwnd):
            if _open_terminal_if_ready(hwnd, items):
                return
            next_ready_probe = time.monotonic() + _timing.get().scene_probe
        entry = _entry_button(items)
        if entry and entry_attempts < 6 and time.monotonic() >= next_entry_click:
            _click_box(hwnd, entry, after_sleep=_timing.get().transition_wait)
            entry_attempts += 1
            next_entry_click = time.monotonic() + _timing.get().connect_retry
        _pause(1)
    if waiting_for_reward:
        raise RuntimeError("已进入场景，但奖励弹窗仍待处理")
    raise RuntimeError("等待进入可操作画面超时")


def _terminal_is_open(items: list[_tool_ocr.OCRItem]) -> bool:
    # The in-game Terminal heading is an exact, large top-left label.
    return any(text == "终端" and x < 360 and y < 150 for text, (x, y, _, _) in items)


def _open_terminal_if_ready(hwnd: int, items: list[_tool_ocr.OCRItem]) -> bool:
    if _terminal_is_open(items):
        _press_escape(hwnd)
        return True
    if _find_text(items, ("其他登录方式", "点击连接", "登录状态")):
        return False
    _press_escape(hwnd)
    if _terminal_is_open(_read_texts(hwnd)):
        _press_escape(hwnd)
        return True
    return False


def switch_account(
    suffix: str,
    *,
    client_path: Path,
    enter_game: bool,
    on_log: Callable[[str], None],
) -> None:
    hwnd = _find_game_hwnd(client_path=client_path, fail_on_exit=True)
    _activate_window(hwnd)
    hwnd = _switch_to_login(hwnd, on_log, client_path=client_path)
    _choose_account(hwnd, suffix)
    on_log("已在登录页确认目标账号")
    _submit_login(hwnd, suffix)
    on_log("已完成登录，游戏处于待连接界面")
    if enter_game:
        _enter_game(hwnd, on_log)
        on_log("已进入可操作画面")
