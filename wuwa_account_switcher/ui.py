import queue
import subprocess
import tkinter as tk
from pathlib import Path
from threading import Event, Thread
from tkinter import filedialog, messagebox, ttk

from . import mas
from .config import Settings, Timing, load, save, valid_account


class ConfigWindow:
    def __init__(self, root: tk.Tk, path: Path, settings: Settings) -> None:
        self.root = root
        self.path = path
        self.accounts = dict(settings.accounts)
        self.client = tk.StringVar(value=settings.client)
        self.launcher = tk.StringVar(value=settings.launcher)
        self.arguments = tk.StringVar(
            value=subprocess.list2cmdline(settings.launch_arguments)
        )
        self.startup_timeout = tk.StringVar(value=str(settings.startup_timeout))
        self.timing_values = {}
        self.enter_game = tk.BooleanVar(value=settings.enter_game)
        self.account = tk.StringVar(value=settings.account)
        self.suffix = tk.StringVar()
        self.name = tk.StringVar()
        self.mode = tk.StringVar(value=next(iter(mas.OVERRIDES)))
        self.command_text = tk.StringVar()
        self.status = tk.StringVar(value=f"配置文件  {path}")
        self.stop = Event()
        self.messages = queue.SimpleQueue()
        self.running = False
        self.closing = False

        root.title("鸣潮账号切换")
        root.geometry("760x655")
        root.minsize(620, 605)
        root.protocol("WM_DELETE_WINDOW", self.close)
        root.columnconfigure(0, weight=1)
        root.rowconfigure(0, weight=1)
        notebook = ttk.Notebook(root, padding=12)
        notebook.grid(row=0, column=0, sticky="nsew")
        setup = ttk.Frame(notebook, padding=16)
        integration = ttk.Frame(notebook, padding=16)
        notebook.add(setup, text="启动和账号")
        notebook.add(integration, text="MAS 接入")
        advanced = ttk.Frame(notebook, padding=16)
        notebook.add(advanced, text="高级设置")
        self._setup_advanced(advanced, settings.timing)

        setup.columnconfigure(1, weight=1)
        self._file_field(setup, 0, "客户端", self.client)
        self._file_field(setup, 2, "启动程序", self.launcher)
        ttk.Label(
            setup, text="用于定位游戏窗口，请选择 Client-Win64-Shipping.exe。"
        ).grid(row=1, column=1, sticky="w", pady=(0, 8))
        ttk.Label(
            setup, text="可选游戏目录的 Wuthering Waves.exe 或官方 launcher.exe。"
        ).grid(row=3, column=1, sticky="w", pady=(0, 8))
        ttk.Label(setup, text="启动参数").grid(
            row=4, column=0, sticky="w", padx=(0, 12)
        )
        ttk.Entry(setup, textvariable=self.arguments).grid(
            row=4, column=1, columnspan=2, sticky="ew", pady=4
        )
        ttk.Label(setup, text="游戏启动超时（秒）").grid(
            row=5, column=0, sticky="w", padx=(0, 12)
        )
        ttk.Spinbox(
            setup,
            from_=30,
            to=540,
            increment=15,
            textvariable=self.startup_timeout,
            width=8,
        ).grid(row=5, column=1, sticky="w", pady=4)
        ttk.Label(setup, text="默认 180 秒。检测到游戏就绪后立即继续。").grid(
            row=6, column=1, sticky="w", pady=(0, 6)
        )
        ttk.Checkbutton(setup, text="切换后进入游戏", variable=self.enter_game).grid(
            row=7, column=1, sticky="w", pady=(6, 12)
        )

        accounts = ttk.LabelFrame(setup, text="已保存的账号尾号", padding=12)
        accounts.grid(row=8, column=0, columnspan=3, sticky="nsew")
        setup.rowconfigure(8, weight=1)
        accounts.rowconfigure(0, weight=1)
        accounts.columnconfigure(1, weight=1)
        self.account_list = ttk.Treeview(
            accounts, columns=("suffix", "name"), show="headings", height=5
        )
        self.account_list.heading("suffix", text="手机号后四位")
        self.account_list.heading("name", text="备注")
        self.account_list.column("suffix", width=112, stretch=False)
        self.account_list.grid(
            row=0, column=0, columnspan=4, sticky="nsew", pady=(0, 8)
        )
        self.account_list.bind("<<TreeviewSelect>>", self.select_account)
        ttk.Entry(accounts, textvariable=self.suffix, width=12).grid(
            row=1, column=0, sticky="w"
        )
        ttk.Entry(accounts, textvariable=self.name).grid(
            row=1, column=1, sticky="ew", padx=8
        )
        ttk.Button(accounts, text="添加 / 更新", command=self.change_account).grid(
            row=1, column=2
        )
        ttk.Button(accounts, text="移除", command=self.remove_account).grid(
            row=1, column=3, padx=(8, 0)
        )

        bar = ttk.Frame(setup)
        bar.grid(row=9, column=0, columnspan=3, sticky="ew", pady=(12, 0))
        ttk.Button(bar, text="保存配置", command=self.save).pack(side="left")
        self.test_button = ttk.Button(bar, text="测试启动并切换", command=self.test)
        self.test_button.pack(side="left", padx=8)
        self.cancel_button = ttk.Button(
            bar, text="取消测试", command=self.stop.set, state="disabled"
        )
        self.cancel_button.pack(side="left")

        integration.columnconfigure(0, weight=1)
        guide = (
            "1. 在 MAS 的通用脚本编辑页，关闭「游戏配置」里的「启用游戏相关功能」。\n\n"
            "2. 保留第三方脚本的运行入口。到该脚本的账号编辑页，开启「任务前执行脚本」，"
            "选择下面导出的 .cmd 文件。每个账号使用自己的文件。\n\n"
            "3. 命令行显式传入 --enter-game 或 --no-enter-game 时，只覆盖本次运行。"
            "省略时沿用界面保存的开关。\n\n"
            "MAS 会记录前置脚本失败并继续运行第三方脚本。"
        )
        ttk.Label(integration, text=guide, wraplength=540, justify="left").grid(
            row=0, column=0, sticky="w", pady=(0, 14)
        )
        self.account_choices = ttk.Combobox(
            integration, textvariable=self.account, state="readonly"
        )
        self.account_choices.grid(row=1, column=0, sticky="ew", pady=4)
        ttk.Combobox(
            integration,
            textvariable=self.mode,
            values=tuple(mas.OVERRIDES),
            state="readonly",
        ).grid(row=2, column=0, sticky="ew", pady=4)
        ttk.Entry(integration, textvariable=self.command_text, state="readonly").grid(
            row=3, column=0, sticky="ew", pady=(8, 4)
        )
        output = ttk.Frame(integration)
        output.grid(row=4, column=0, sticky="ew")
        ttk.Button(output, text="复制命令", command=self.copy_command).pack(side="left")
        ttk.Button(output, text="导出 .cmd", command=self.export).pack(
            side="left", padx=8
        )
        ttk.Label(
            root, textvariable=self.status, padding=(16, 4, 16, 10), wraplength=610
        ).grid(row=1, column=0, sticky="ew")
        self.account.trace_add("write", self.update_command)
        self.mode.trace_add("write", self.update_command)
        self.refresh_accounts()
        self.root.after(100, self.poll)

    def _setup_advanced(self, parent: ttk.Frame, timing: Timing) -> None:
        fields = (
            ("click_delay", "点击前停顿", "光标移到目标后，等多久再点击。"),
            (
                "control_wait",
                "菜单和选号等待",
                "按 Esc、打开下拉或选择账号后，等多久再识别。",
            ),
            (
                "transition_wait",
                "切换画面等待",
                "提交登录、点击连接或返回登录页后，先等多久。",
            ),
            (
                "scene_probe",
                "场景探测间隔",
                "画面状态未知时，隔多久检查一次是否已进入场景。",
            ),
            (
                "connect_retry",
                "连接重试间隔",
                "仍停留在连接入口时，两次尝试之间额外等待的时间。",
            ),
        )
        for index, (key, title, hint) in enumerate(fields):
            row = index * 2
            variable = tk.StringVar(value=f"{getattr(timing, key):g}")
            self.timing_values[key] = variable
            ttk.Label(parent, text=f"{title}（秒）").grid(
                row=row, column=0, sticky="w", padx=(0, 12)
            )
            ttk.Entry(parent, textvariable=variable, width=10).grid(
                row=row, column=1, sticky="w", pady=(6, 2)
            )
            ttk.Label(parent, text=hint).grid(
                row=row + 1, column=1, sticky="w", pady=(0, 8)
            )
        ttk.Button(parent, text="恢复默认间隔", command=self._reset_timing).grid(
            row=10, column=0, sticky="w", pady=(12, 0)
        )
        ttk.Button(parent, text="保存配置", command=self.save).grid(
            row=10, column=1, sticky="w", pady=(12, 0)
        )

    def _reset_timing(self) -> None:
        defaults = Timing()
        for name, variable in self.timing_values.items():
            variable.set(f"{getattr(defaults, name):g}")

    def _file_field(self, parent, row, label, variable):
        ttk.Label(parent, text=label).grid(row=row, column=0, sticky="w", padx=(0, 12))
        ttk.Entry(parent, textvariable=variable).grid(
            row=row, column=1, sticky="ew", pady=4
        )

        def choose():
            selected = filedialog.askopenfilename(
                parent=self.root, filetypes=[("应用程序", "*.exe")]
            )
            if selected:
                variable.set(selected)

        ttk.Button(parent, text="浏览", command=choose).grid(
            row=row, column=2, padx=(8, 0)
        )

    def refresh_accounts(self):
        self.account_list.delete(*self.account_list.get_children())
        for account, name in self.accounts.items():
            self.account_list.insert("", "end", iid=account, values=(account, name))
        self.account_choices.configure(values=tuple(self.accounts))
        if self.account.get() not in self.accounts:
            self.account.set(next(iter(self.accounts), ""))
        if self.account.get():
            self.account_list.selection_set(self.account.get())
        self.update_command()

    def select_account(self, _event):
        selection = self.account_list.selection()
        if selection:
            self.account.set(selection[0])
            self.suffix.set(selection[0])
            self.name.set(self.accounts.get(selection[0], ""))

    def change_account(self):
        suffix = self.suffix.get().strip()
        if not valid_account(suffix):
            messagebox.showerror(
                "账号格式错误", "请输入四位手机号尾号。", parent=self.root
            )
            return
        self.accounts[suffix] = self.name.get().strip()
        self.account.set(suffix)
        self.refresh_accounts()

    def remove_account(self):
        selection = self.account_list.selection()
        if selection:
            self.accounts.pop(selection[0])
            self.refresh_accounts()

    def settings(self) -> Settings:
        try:
            startup_timeout = int(self.startup_timeout.get())
            values = {
                name: float(variable.get())
                for name, variable in self.timing_values.items()
            }
        except ValueError as error:
            raise ValueError("请输入数字形式的启动超时和操作间隔") from error
        return Settings(
            startup_timeout=startup_timeout,
            timing=Timing(**values),
            client=self.client.get().strip(),
            launcher=self.launcher.get().strip(),
            launch_arguments=split_windows_arguments(self.arguments.get()),
            enter_game=self.enter_game.get(),
            accounts=dict(self.accounts),
            account=self.account.get(),
        )

    def save(self) -> bool:
        try:
            save(self.path, self.settings())
        except (OSError, ValueError) as error:
            messagebox.showerror("保存失败", str(error), parent=self.root)
            return False
        self.status.set("配置已保存")
        return True

    def update_command(self, *_args):
        account = self.account.get()
        self.command_text.set(
            mas.preview(mas.command(self.path, account, self.mode.get()))
            if account
            else ""
        )

    def copy_command(self):
        if self.command_text.get():
            self.root.clipboard_clear()
            self.root.clipboard_append(self.command_text.get())
            self.status.set("已复制命令")

    def export(self):
        account = self.account.get()
        if not account:
            messagebox.showinfo(
                "选择账号", "请先在「启动和账号」页添加账号。", parent=self.root
            )
            return
        selected = filedialog.asksaveasfilename(
            parent=self.root,
            initialfile=f"wuwa-account-{account}.cmd",
            defaultextension=".cmd",
            filetypes=[("Windows 批处理", "*.cmd")],
        )
        if not selected or not self.save():
            return
        try:
            mas.export(Path(selected), mas.command(self.path, account, self.mode.get()))
        except (OSError, ValueError) as error:
            messagebox.showerror("导出失败", str(error), parent=self.root)
        else:
            self.status.set(f"已导出 {selected}")

    def test(self):
        if not self.account.get():
            messagebox.showinfo("选择账号", "请先添加并选择账号。", parent=self.root)
            return
        try:
            settings = self.settings()
        except ValueError as error:
            messagebox.showerror("配置无效", str(error), parent=self.root)
            return
        self.running = True
        self.stop.clear()
        self.test_button.configure(state="disabled")
        self.cancel_button.configure(state="normal")
        self.status.set("正在测试当前配置")
        Thread(target=self.run_test, args=(settings,), daemon=True).start()

    def run_test(self, settings):
        try:
            from .runner import run

            run(
                settings,
                on_log=lambda message: self.messages.put(("status", message)),
                stop=self.stop,
            )
        except Exception as error:  # noqa: BLE001  # Always finish the UI job after worker failure.
            self.messages.put(("done", f"测试结束：{error}"))
        else:
            self.messages.put(("done", "测试成功，游戏已交接"))

    def poll(self):
        while True:
            try:
                kind, message = self.messages.get_nowait()
            except queue.Empty:
                break
            self.status.set(message)
            if kind == "done":
                self.running = False
                if self.closing:
                    self.root.destroy()
                    return
                self.test_button.configure(state="normal")
                self.cancel_button.configure(state="disabled")
        self.root.after(100, self.poll)

    def close(self):
        if self.running:
            self.closing = True
            self.stop.set()
        else:
            self.root.destroy()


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
    root = tk.Tk()
    try:
        settings = load(path)
    except (OSError, ValueError, TypeError) as error:
        root.withdraw()
        messagebox.showerror("配置读取失败", str(error), parent=root)
        root.destroy()
        raise
    ConfigWindow(root, path, settings)
    root.mainloop()
