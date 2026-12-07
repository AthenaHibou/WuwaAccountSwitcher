"""Qt configuration window for the standalone tool."""

import queue
import subprocess
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from threading import Event, Thread

from PySide6.QtCore import QSettings, Qt, QTimer
from PySide6.QtGui import QCloseEvent, QFont
from PySide6.QtWidgets import (
    QAbstractSpinBox,
    QApplication,
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSpinBox,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from . import game_window, mas
from .config import (
    DEFAULT_STARTUP_TIMEOUT,
    Settings,
    Timing,
    backup_corrupted,
    load,
    save,
    valid_account,
)
from .installation import locate_installation
from .tutorial import TourStep, TutorialOverlay

_STYLE = """
QWidget { color: #222631; font-size: 13px; }
QWidget#workspace { background: #f2f1ee; }
QMessageBox { background-color: #f8f7f4; }
QMessageBox QLabel { color: #222631; }
QFrame#card {
    background: #ffffff; border: 1px solid #deded9; border-radius: 14px;
}
QLabel#title { font-size: 28px; font-weight: 700; color: #1c222f; }
QLabel#section { font-size: 17px; font-weight: 700; }
QLabel#muted { color: #62666e; }
QLabel#status {
    background: #e8f5fa; color: #155f77; border: 1px solid #c6e7f1;
    border-radius: 9px; padding: 6px 12px; font-weight: 600;
}
QPushButton, QLineEdit, QSpinBox, QComboBox {
    background: #fbfaf8; border: 1px solid #ddded9; border-radius: 8px;
    padding: 6px 10px; min-height: 22px;
}
QPushButton { background: white; }
QPushButton:hover { background: #eaf7fc; border-color: #7bc6dd; }
QPushButton:pressed { background: #d9f0f8; }
QPushButton#primary { background: #007eaa; color: white; border-color: #007eaa; font-weight: 700; }
QPushButton#primary:hover { background: #006e96; }
QPushButton:disabled { background: #f3f2ef; color: #777b83; border-color: #e2e2dd; }
QLineEdit:focus, QSpinBox:focus, QComboBox:focus, QPushButton:focus {
    border-color: #008bb6;
}
QListWidget { border: none; background: white; outline: 0; }
QListWidget::item {
    background: #faf9f7; border: 1px solid #e3e3df; border-radius: 10px;
    margin: 0 1px 6px; padding: 10px 12px; min-height: 33px;
}
QListWidget::item:hover { background: #eef8fc; }
QListWidget::item:selected {
    background: #eaf7fc; color: #15556d; border-color: #77c4db; font-weight: 600;
}
QPlainTextEdit {
    background: #faf9f7; border: 1px solid #e1e1dc; border-radius: 9px;
    padding: 7px; selection-background-color: #bce3f1; selection-color: #1a3843;
}
QTabWidget::pane, QTabBar::base { border: none; }
QTabBar::tab {
    background: #f4f3f0; border: 1px solid #e5e3df; border-radius: 8px;
    padding: 7px 10px; margin: 0 4px 6px 0; color: #5d6470;
}
QTabBar::tab:selected { background: #e9f6fb; border-color: #8bcadd; color: #15556d; font-weight: 600; }
QCheckBox { spacing: 7px; }
QCheckBox::indicator:unchecked {
    background: white; border: 1px solid #a6aeba; border-radius: 3px;
}
"""


def _label(text: str, style: str | None = None, *, wrap: bool = False) -> QLabel:
    label = QLabel(text)
    label.setTextFormat(Qt.TextFormat.PlainText)
    label.setWordWrap(wrap)
    if style:
        label.setObjectName(style)
    return label


def _button(text, action, *, primary=False) -> QPushButton:
    button = QPushButton(text)
    button.clicked.connect(action)
    if primary:
        button.setObjectName("primary")
    return button


def _notify(
    parent: QWidget | None, icon: QMessageBox.Icon, title: str, text: str
) -> None:
    dialog = QMessageBox(icon, title, text, QMessageBox.StandardButton.Ok, parent)
    dialog.setOption(QMessageBox.Option.DontUseNativeDialog)
    dialog.setTextFormat(Qt.TextFormat.PlainText)
    dialog.setStyleSheet(_STYLE)
    dialog.exec()


def _confirm(parent: QWidget | None, title: str, text: str) -> bool:
    dialog = QMessageBox(
        QMessageBox.Icon.Question,
        title,
        text,
        QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        parent,
    )
    dialog.setDefaultButton(QMessageBox.StandardButton.No)
    dialog.setOption(QMessageBox.Option.DontUseNativeDialog)
    dialog.setTextFormat(Qt.TextFormat.PlainText)
    dialog.setStyleSheet(_STYLE)
    return dialog.exec() == QMessageBox.StandardButton.Yes


@contextmanager
def _gui_instance_lock():
    import win32api
    import win32event

    handle = win32event.CreateMutex(None, False, r"Local\WuwaAccountSwitcherGUI")
    acquired = False
    try:
        status = win32event.WaitForSingleObject(handle, 0)
        acquired = status in (0, 0x80)
        yield acquired
    finally:
        if acquired:
            win32event.ReleaseMutex(handle)
        win32api.CloseHandle(handle)


def _card() -> tuple[QFrame, QVBoxLayout]:
    frame = QFrame()
    frame.setObjectName("card")
    layout = QVBoxLayout(frame)
    layout.setContentsMargins(16, 15, 16, 15)
    layout.setSpacing(10)
    return frame, layout


class ConfigWindow(QMainWindow):
    def __init__(self, path: Path, settings: Settings) -> None:
        super().__init__()
        self.path = path
        self.saved_settings = settings
        self.accounts = dict(settings.accounts)
        self.stop = Event()
        self.messages = queue.SimpleQueue()
        self.running = False
        self.closing = False

        self.setWindowTitle("WuwaAccountSwitcher · 鸣潮账号切换")
        self.resize(1100, 745)
        self.setMinimumSize(855, 655)

        workspace = QWidget()
        workspace.setObjectName("workspace")
        self.setCentralWidget(workspace)
        page = QVBoxLayout(workspace)
        page.setContentsMargins(24, 20, 24, 16)
        page.setSpacing(16)
        page.addLayout(self._header())
        content = QHBoxLayout()
        content.setSpacing(16)
        page.addLayout(content, 1)

        left = QVBoxLayout()
        left.setSpacing(14)
        content.addLayout(left, 5)
        self._setup_accounts(left)
        self._setup_log(left)

        side, panel = _card()
        side.setMinimumWidth(332)
        content.addWidget(side, 4)
        tabs = QTabWidget()
        self.tabs = tabs
        tabs.setDocumentMode(True)
        tabs.tabBar().setDrawBase(False)
        panel.addWidget(tabs)
        launch_tab = self._setup_launch(settings)
        mas_tab = self._setup_mas()
        tabs.addTab(launch_tab, "启动设置")
        tabs.addTab(self._setup_advanced(settings.timing), "高级设置")
        tabs.addTab(mas_tab, "MAS 接入")
        self.tutorial_preferences = QSettings(
            "WuwaAccountSwitcher", "WuwaAccountSwitcher"
        )
        self.tutorial = TutorialOverlay(
            workspace,
            tabs,
            (
                TourStep(
                    self.installation_button,
                    launch_tab,
                    "选择鸣潮安装目录",
                    "选择 launcher.exe 所在文件夹或游戏安装目录，工具会自动填好客户端和启动程序。",
                ),
                TourStep(
                    self.account_editor,
                    launch_tab,
                    "添加要切换的账号",
                    "输入游戏已保存账号的手机号后四位。输入后可直接保存配置或开始测试，备注选填。",
                ),
                TourStep(
                    self.enter_game,
                    launch_tab,
                    "决定登录后的停留位置",
                    "两种模式都会登录目标账号。默认停在「点击连接」，勾选后才继续进入游戏。",
                ),
                TourStep(
                    self.test_button,
                    launch_tab,
                    "测试启动并切换",
                    "选好账号后点测试，期间保持鸣潮在前台。运行记录会显示启动、切换和交接结果。",
                ),
                TourStep(
                    self.export_button,
                    mas_tab,
                    "导出 MAS 任务前脚本",
                    "导出 .cmd 后，在 MAS 对应账号里启用「任务前执行脚本」。由本工具启动鸣潮时，关闭 MAS 的游戏启动托管。",
                ),
            ),
        )
        self.tutorial.dismissed.connect(self._finish_tutorial)

        footer = _label(f"配置文件  {path}", "muted")
        footer.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        page.addWidget(footer)
        self.setStyleSheet(_STYLE)
        self.suffix.textChanged.connect(self.update_command)
        self.refresh_accounts(settings.account)
        self._record("就绪")
        if not game_window.is_admin():
            self._record(
                "提示：当前未以管理员身份运行。鸣潮启动器与客户端默认需要管理员权限，如点击无响应请以管理员身份启动本工具。"
            )
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.poll)
        self.timer.start(100)

    def _header(self) -> QHBoxLayout:
        top = QHBoxLayout()
        heading = QVBoxLayout()
        heading.setSpacing(3)
        heading.addWidget(_label("鸣潮账号切换", "title"))
        heading.addWidget(
            _label("启动客户端并登录目标账号，交给 MAS 或继续进入游戏。", "muted")
        )
        top.addLayout(heading, 1)

        self.status = _label("空闲", "status")
        self.status.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.status.setMinimumWidth(73)
        self.status.setFixedHeight(36)
        self.cancel_button = _button("取消测试", self.cancel_test)
        self.cancel_button.setEnabled(False)
        self.save_button = _button("保存配置", self.save)
        self.test_button = _button("测试启动并切换", self.test, primary=True)
        self.help_button = _button("使用教程", self.show_tutorial)
        for widget in (
            self.help_button,
            self.status,
            self.save_button,
            self.cancel_button,
            self.test_button,
        ):
            top.addWidget(widget)
        return top

    def _setup_accounts(self, parent: QVBoxLayout) -> None:
        frame, card = _card()
        parent.addWidget(frame, 3)
        card.addWidget(_label("切换账号", "section"))
        card.addWidget(
            _label("填写游戏登录页里已保存账号的手机号后四位。", "muted", wrap=True)
        )

        self.account_list = QListWidget()
        self.account_list.setAccessibleName("切换账号")
        self.account_list.currentItemChanged.connect(self.select_account)
        self.empty_accounts = _label("还没有账号，可以在下方添加。", "muted", wrap=True)
        card.addWidget(self.empty_accounts)
        card.addWidget(self.account_list, 1)

        self.account_editor = QWidget()
        editor = QVBoxLayout(self.account_editor)
        editor.setContentsMargins(0, 0, 0, 0)
        editor.setSpacing(8)
        fields = QHBoxLayout()
        self.suffix = QLineEdit()
        self.suffix.setMaxLength(4)
        self.suffix.setPlaceholderText("手机号后四位")
        self.suffix.setAccessibleName("手机号后四位")
        self.suffix.setMaximumWidth(130)
        self.name = QLineEdit()
        self.name.setPlaceholderText("备注（选填）")
        self.name.setAccessibleName("账号备注")
        self.suffix.returnPressed.connect(self.change_account)
        self.name.returnPressed.connect(self.change_account)
        fields.addWidget(self.suffix)
        fields.addWidget(self.name, 1)
        editor.addLayout(fields)

        controls = QHBoxLayout()
        controls.addWidget(_button("添加 / 更新账号", self.change_account))
        self.remove_button = _button("移除", self.remove_account)
        controls.addWidget(self.remove_button)
        controls.addStretch(1)
        editor.addLayout(controls)
        card.addWidget(self.account_editor)

    def _setup_log(self, parent: QVBoxLayout) -> None:
        frame, card = _card()
        parent.addWidget(frame, 2)
        card.addWidget(_label("运行记录", "section"))
        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setAccessibleName("运行记录")
        self.log.setMaximumBlockCount(300)
        self.log.setMinimumHeight(112)
        card.addWidget(self.log, 1)

    def _setup_launch(self, settings: Settings) -> QWidget:
        tab = QWidget()
        form = QVBoxLayout(tab)
        form.setContentsMargins(0, 11, 0, 0)
        form.setSpacing(10)
        header = QHBoxLayout()
        header.addWidget(_label("游戏启动", "section"), 1)
        self.installation_button = _button("选择游戏目录", self.choose_installation)
        header.addWidget(self.installation_button)
        form.addLayout(header)
        form.addWidget(
            _label("选择安装目录后自动填充下列两个路径。", "muted", wrap=True)
        )
        self.client = self._file_field(form, "客户端", settings.client)
        self.launcher = self._file_field(form, "启动程序", settings.launcher)
        self.arguments = QLineEdit(subprocess.list2cmdline(settings.launch_arguments))
        self.arguments.setPlaceholderText("选填")
        self._field(form, "启动参数", self.arguments)

        self.startup_timeout = QSpinBox()
        self.startup_timeout.setRange(30, 540)
        self.startup_timeout.setButtonSymbols(QAbstractSpinBox.ButtonSymbols.NoButtons)
        self.startup_timeout.setSingleStep(15)
        self.startup_timeout.setSuffix(" 秒")
        self.startup_timeout.setValue(settings.startup_timeout)
        self._field(form, "游戏启动超时", self.startup_timeout)
        form.addWidget(
            _label(
                f"默认 {DEFAULT_STARTUP_TIMEOUT} 秒，游戏就绪后提前继续。",
                "muted",
                wrap=True,
            )
        )

        self.enter_game = QCheckBox("切换后进入游戏")
        self.enter_game.setChecked(settings.enter_game)
        form.addWidget(self.enter_game)
        form.addWidget(_label("关闭时，完成登录后停在待连接界面。", "muted", wrap=True))
        form.addStretch()
        return tab

    def choose_installation(self) -> None:
        current = self.launcher.text().strip() or self.client.text().strip()
        base = Path(current).parent if current else Path.home()
        folder = QFileDialog.getExistingDirectory(self, "选择鸣潮安装目录", str(base))
        if not folder:
            return
        try:
            client, launcher = locate_installation(Path(folder))
        except (OSError, ValueError) as error:
            _notify(self, QMessageBox.Icon.Warning, "未能识别游戏目录", str(error))
            return
        self.client.setText(str(client))
        self.launcher.setText(str(launcher))
        self._record("已填充鸣潮客户端和启动程序，请保存配置。")

    @staticmethod
    def _field(layout: QVBoxLayout, label: str, input_widget: QWidget) -> None:
        caption = _label(label)
        caption.setBuddy(input_widget)
        layout.addWidget(caption)
        input_widget.setAccessibleName(label)
        layout.addWidget(input_widget)

    def _file_field(self, layout: QVBoxLayout, label: str, value: str) -> QLineEdit:
        field = QLineEdit(value)
        field.setAccessibleName(label)
        caption = _label(label)
        caption.setBuddy(field)
        layout.addWidget(caption)
        row = QHBoxLayout()
        row.addWidget(field, 1)

        def choose():
            selected, _ = QFileDialog.getOpenFileName(
                self, label, field.text(), "应用程序 (*.exe)"
            )
            if selected:
                field.setText(selected)

        row.addWidget(_button("浏览", choose))
        layout.addLayout(row)
        return field

    def _setup_advanced(self, timing: Timing) -> QWidget:
        tab = QWidget()
        form = QVBoxLayout(tab)
        form.setContentsMargins(0, 11, 0, 0)
        form.setSpacing(9)
        form.addWidget(_label("操作间隔", "section"))
        self.timing_values = {}
        for key, title in (
            ("click_delay", "点击前停顿"),
            ("control_wait", "菜单和选号等待"),
            ("transition_wait", "切换画面等待"),
            ("scene_probe", "场景探测间隔"),
            ("connect_retry", "连接重试间隔"),
        ):
            field = QLineEdit(f"{getattr(timing, key):g}")
            self.timing_values[key] = field
            self._field(form, f"{title}（秒）", field)
        form.addStretch()
        form.addWidget(_button("恢复默认间隔", self._reset_timing))
        return tab

    def _setup_mas(self) -> QWidget:
        tab = QWidget()
        form = QVBoxLayout(tab)
        form.setContentsMargins(0, 11, 0, 0)
        form.setSpacing(11)
        form.addWidget(_label("任务前脚本", "section"))
        form.addWidget(
            _label(
                "关闭通用脚本「游戏配置」中的「启用游戏相关功能」。在对应账号下开启「任务前执行脚本」，选择导出的 .cmd。",
                "muted",
                wrap=True,
            )
        )
        self.mode = QComboBox()
        self.mode.addItems(list(mas.OVERRIDES))
        self._field(form, "交接方式", self.mode)
        self.mode.currentTextChanged.connect(self.update_command)
        self.command_text = QPlainTextEdit()
        self.command_text.setReadOnly(True)
        self.command_text.setMaximumHeight(114)
        self._field(form, "命令预览", self.command_text)
        actions = QHBoxLayout()
        self.copy_button = _button("复制命令", self.copy_command)
        self.export_button = _button("导出 .cmd", self.export, primary=True)
        actions.addWidget(self.copy_button)
        actions.addWidget(self.export_button)
        form.addLayout(actions)
        form.addWidget(
            _label(
                "显式参数仅覆盖本次运行。MAS 会记录前置脚本失败并继续运行主脚本。",
                "muted",
                wrap=True,
            )
        )
        form.addStretch()
        return tab

    def show_tutorial(self) -> None:
        if not self.running:
            hidden = self.tutorial_preferences.value(
                "tutorial/hidden", False, type=bool
            )
            self.tutorial.start(hidden)

    def show_startup_tutorial(self) -> None:
        if self.isVisible() and not self.tutorial_preferences.value(
            "tutorial/hidden", False, type=bool
        ):
            self.show_tutorial()

    def _finish_tutorial(self, hidden: bool) -> None:
        self.tutorial_preferences.setValue("tutorial/hidden", hidden)
        self.help_button.setFocus()

    def _reset_timing(self):
        defaults = Timing()
        for name, field in self.timing_values.items():
            field.setText(f"{getattr(defaults, name):g}")
        self._record("已恢复默认间隔。保存配置后生效。")

    def _record(self, text: str) -> None:
        self.log.appendPlainText(f"{datetime.now():%H:%M:%S}  {text}")

    def account(self) -> str:
        selected = self.account_list.currentItem()
        return selected.data(Qt.ItemDataRole.UserRole) if selected else ""

    def refresh_accounts(self, current: str = "") -> None:
        self.account_list.blockSignals(True)
        self.account_list.clear()
        selected = 0
        for row, (suffix, name) in enumerate(self.accounts.items()):
            item = QListWidgetItem(f"{name or '未备注账号'}     ·     尾号 {suffix}")
            item.setData(Qt.ItemDataRole.UserRole, suffix)
            self.account_list.addItem(item)
            if suffix == current:
                selected = row
        if self.accounts:
            self.account_list.setCurrentRow(selected)
        self.account_list.blockSignals(False)
        self.empty_accounts.setVisible(not self.accounts)
        self.select_account(self.account_list.currentItem())

    def select_account(self, selected, _previous=None) -> None:
        suffix = selected.data(Qt.ItemDataRole.UserRole) if selected else ""
        self.suffix.setText(suffix)
        self.name.setText(self.accounts.get(suffix, ""))
        self.remove_button.setEnabled(bool(suffix))
        self.update_command()

    def change_account(self):
        suffix = self.suffix.text().strip()
        if not valid_account(suffix):
            _notify(
                self, QMessageBox.Icon.Warning, "账号格式错误", "请输入四位手机号尾号。"
            )
            return
        existed = suffix in self.accounts
        self.accounts[suffix] = self.name.text().strip()
        self.refresh_accounts(suffix)
        action = "更新" if existed else "添加"
        self._record(f"已{action}尾号 {suffix}，保存配置后生效。")

    def remove_account(self):
        suffix = self.account()
        if not suffix:
            return
        remark = self.accounts.get(suffix, "")
        label = f"{remark}（尾号 {suffix}）" if remark else f"尾号 {suffix}"
        if not _confirm(self, "移除账号", f"确定要移除账号 {label} 吗？"):
            return
        del self.accounts[suffix]
        self.refresh_accounts()
        self._record(f"已移除尾号 {suffix}，保存配置后生效。")

    def _has_unsaved_changes(self) -> bool:
        try:
            return self.settings() != self.saved_settings
        except ValueError:
            return True

    def _set_running_ui(self, running: bool) -> None:
        self.test_button.setEnabled(not running)
        self.help_button.setEnabled(not running)
        self.save_button.setEnabled(not running)
        self.account_list.setEnabled(not running)
        self.account_editor.setEnabled(not running)
        self.tabs.setEnabled(not running)
        self.cancel_button.setEnabled(running)

    def cancel_test(self) -> None:
        if self.running and not self.stop.is_set():
            self.stop.set()
            self.cancel_button.setEnabled(False)
            self.status.setText("取消中")
            self._record("正在取消测试...")

    def settings(self) -> Settings:
        try:
            timings = {
                name: float(field.text()) for name, field in self.timing_values.items()
            }
        except ValueError as error:
            raise ValueError("请输入数字形式的操作间隔") from error
        account = self.account()
        accounts = dict(self.accounts)
        draft = self.suffix.text().strip()
        if draft:
            if not valid_account(draft):
                raise ValueError("请输入四位手机号尾号。")
            account = draft
            accounts[account] = self.name.text().strip()
        return Settings(
            startup_timeout=self.startup_timeout.value(),
            timing=Timing(**timings),
            client=self.client.text().strip(),
            launcher=self.launcher.text().strip(),
            launch_arguments=split_windows_arguments(self.arguments.text()),
            enter_game=self.enter_game.isChecked(),
            accounts=accounts,
            account=account,
        )

    def _apply_accounts(self, settings: Settings) -> None:
        if settings.accounts != self.accounts or settings.account != self.account():
            self.accounts = settings.accounts
            self.refresh_accounts(settings.account)

    def save(self) -> bool:
        try:
            settings = self.settings()
            save(self.path, settings)
        except (OSError, ValueError) as error:
            _notify(self, QMessageBox.Icon.Warning, "保存失败", str(error))
            return False
        self.saved_settings = settings
        self._apply_accounts(settings)
        self._record("配置已保存")
        return True

    def update_command(self, *_args):
        account = self.suffix.text().strip() or self.account()
        if not valid_account(account):
            account = ""
        text = (
            mas.preview(mas.command(self.path, account, self.mode.currentText()))
            if account
            else ""
        )
        self.command_text.setPlainText(text)
        self.command_text.setPlaceholderText("选择账号后生成命令")
        self.export_button.setEnabled(bool(account))
        self.copy_button.setEnabled(bool(account))

    def copy_command(self):
        text = self.command_text.toPlainText()
        if text:
            QApplication.clipboard().setText(text)
            self._record("已复制命令")

    def export(self):
        if self.running:
            return
        account = self.suffix.text().strip() or self.account()
        if not valid_account(account):
            return
        if self._has_unsaved_changes():
            if not _confirm(
                self,
                "保存并导出",
                "当前配置有未保存的更改。导出前需要先保存配置，是否保存并继续？",
            ):
                return
            if not self.save():
                return
        selected, _ = QFileDialog.getSaveFileName(
            self,
            "导出任务前脚本",
            f"wuwa-account-{account}.cmd",
            "Windows 批处理 (*.cmd)",
        )
        if not selected:
            return
        target = Path(selected)
        if target.suffix.lower() != ".cmd":
            target = target.with_suffix(".cmd")
            if target.exists() and not _confirm(
                self, "覆盖文件", f"目标文件 {target.name} 已存在，是否覆盖？"
            ):
                return
        try:
            mas.export(target, mas.command(self.path, account, self.mode.currentText()))
        except (OSError, ValueError) as error:
            _notify(self, QMessageBox.Icon.Warning, "导出失败", str(error))
        else:
            self._record(f"已导出 {target.name}")

    def test(self):
        if self.running:
            return
        try:
            settings = self.settings()
        except ValueError as error:
            _notify(self, QMessageBox.Icon.Warning, "配置无效", str(error))
            return
        if not settings.account:
            _notify(
                self,
                QMessageBox.Icon.Information,
                "选择账号",
                "请在左侧输入四位手机号尾号，或选择已保存的账号。",
            )
            return
        self._apply_accounts(settings)
        self.running = True
        self.stop.clear()
        self._set_running_ui(True)
        self.status.setText("测试中")
        self._record(f"开始测试尾号 {settings.account}")
        Thread(target=self.run_test, args=(settings,), daemon=True).start()

    def run_test(self, settings):
        try:
            from .runner import run

            run(
                settings,
                on_log=lambda message: self.messages.put(("log", message)),
                stop=self.stop,
            )
        except InterruptedError:
            self.messages.put(("已取消", "测试已取消"))
        except Exception as error:  # noqa: BLE001  # Always finish the UI job after worker failure.
            self.messages.put(("失败", f"测试结束：{error}"))
        else:
            self.messages.put(("成功", "测试成功，游戏已交接"))

    def poll(self):
        while True:
            try:
                kind, message = self.messages.get_nowait()
            except queue.Empty:
                return
            self._record(message)
            if kind != "log":
                self.running = False
                self.status.setText(kind)
                self._set_running_ui(False)
                if self.closing:
                    self.close()
                    return

    def closeEvent(self, event: QCloseEvent) -> None:
        if self.running:
            self.closing = True
            self.cancel_test()
            event.ignore()
            return
        if self.isVisible() and self._has_unsaved_changes():
            if not _confirm(
                self, "未保存的配置", "当前配置有未保存的更改，确定放弃并关闭吗？"
            ):
                event.ignore()
                return
        event.accept()


def split_windows_arguments(value: str) -> list[str]:
    if not value.strip():
        return []
    import ctypes
    from ctypes import wintypes

    split = ctypes.windll.shell32.CommandLineToArgvW
    split.argtypes = [wintypes.LPCWSTR, ctypes.POINTER(ctypes.c_int)]
    split.restype = ctypes.POINTER(wintypes.LPWSTR)
    count = ctypes.c_int()
    array = split("wuwa-account-switcher " + value, ctypes.byref(count))
    if not array:
        raise ValueError("无法解析启动参数")
    free = ctypes.windll.kernel32.LocalFree
    free.argtypes = [ctypes.c_void_p]
    free.restype = ctypes.c_void_p
    try:
        return [array[index] for index in range(1, count.value)]
    finally:
        free(array)


def show(path: Path):
    app = QApplication([])
    app.setStyle("Fusion")
    app.setFont(QFont("Microsoft YaHei UI", 10))
    with _gui_instance_lock() as acquired:
        if not acquired:
            _notify(
                None,
                QMessageBox.Icon.Information,
                "窗口已打开",
                "鸣潮账号切换配置窗口已在运行中，请直接切换到已打开的窗口。",
            )
            return
        recovered_backup: Path | None = None
        try:
            settings = load(path)
        except (OSError, ValueError, TypeError) as error:
            if _confirm(
                None,
                "配置读取失败",
                f"无法读取配置文件：{error}\n\n是否备份原配置文件并使用默认设置启动？",
            ):
                try:
                    recovered_backup = backup_corrupted(path)
                except OSError as backup_error:
                    _notify(
                        None,
                        QMessageBox.Icon.Critical,
                        "备份失败",
                        f"无法备份损坏的配置文件：{backup_error}",
                    )
                    raise
                settings = Settings()
            else:
                raise
        window = ConfigWindow(path, settings)
        if recovered_backup is not None:
            window._record(f"已将损坏的配置备份至 {recovered_backup.name} 并恢复默认设置")
        window.show()
        QTimer.singleShot(250, window.show_startup_tutorial)
        app.exec()
