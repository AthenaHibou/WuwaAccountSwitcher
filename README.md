# WuwaAccountSwitcher · 鸣潮账号切换

Windows 下独立启动 PC 国服鸣潮，选择已保存的账号并登录，可选自动进入游戏。项目基于插件化后的 [OK-WW 适配器](https://github.com/AUTO-MAS-Project/AUTO-MAS-Okww-Adapter/tree/52f5e56)，沿用 AGPL-3.0-or-later。

## 快速使用（Release 成品包）

1. 前往本仓库的 [Releases](https://github.com/AthenaHibou/WuwaAccountSwitcher/releases) 页面，下载最新版的 `wuwa-account-switcher-*-win64.zip`。
2. **解压完整压缩包**到任意本地目录（不要直接在压缩包内双击运行，并保留 `wuwa-account-switcher.exe` 同目录下的所有依赖文件）。
3. **右键 `wuwa-account-switcher.exe` →「以管理员身份运行」**打开配置界面。
   > **为什么需要管理员权限？** 官方启动器（`launcher_main.exe`）与鸣潮客户端（`Client-Win64-Shipping.exe`）默认以管理员权限运行。如果本工具以普通权限启动，Windows UIPI 会拦截模拟点击；工具检测到权限不足时会直接提示并中止。
4. 首次打开会显示交互式「使用教程」（可勾选「下次启动不再自动显示」，随时可从右上角重新打开）。

## 配置步骤

1. **选择游戏目录**：在右侧「启动设置」点击「选择游戏目录」，选择官方启动器目录或游戏安装目录，工具会自动填入 `Client-Win64-Shipping.exe` 与官方 `launcher.exe`（或 `Wuthering Waves.exe`）。
   - 启动程序仅允许官方 `launcher.exe`、`Wuthering Waves.exe` 或 `Client-Win64-Shipping.exe`，且必须与客户端属于同一安装目录。
   - 使用官方启动器前请先完成游戏安装与更新。
2. **添加账号**：在左侧「切换账号」输入游戏登录页已保存账号的**手机号后四位**（备注选填），点击「添加 / 更新账号」。
   - 请确保目标账号已在鸣潮客户端登录页保存，且列表中不存在多个相同尾号的账号。
3. **选择交接方式**：
   - 默认关闭「切换后进入游戏」：提交登录后停在「点击连接」界面。
   - 勾选「切换后进入游戏」：登录完成后继续点击连接，直到进入可操作主场景。
4. **超时与高级间隔（可选）**：
   - 「游戏启动超时」默认 180 秒（可调 30–540 秒），检测到窗口后会提前继续；遇到游戏内更新或编译着色器时会自动顺延等待。
   - 「高级设置」可按设备性能微调点击前停顿、菜单/选号等待、切换画面等待、场景探测间隔与连接重试间隔（默认 `0.15 / 0.65 / 1.8 / 4 / 6` 秒）。
5. **保存并测试**：点击右上角「保存配置」，然后点击「测试启动并切换」。测试期间请保持鸣潮窗口在前台，勿遮挡或抢占焦点；如需中止，可点击「取消测试」或切换窗口焦点。

## 命令行调用

双击 EXE 默认打开配置界面，也可通过命令行（同样需在管理员终端或管理员权限的调度器中运行）直接触发账切。CLI 参数优先于本地配置，仅对本次运行生效：

| 调用示例 | 行为说明 |
| --- | --- |
| `wuwa-account-switcher.exe --gui` | 打开配置界面 |
| `wuwa-account-switcher.exe --account 0123` | 沿用已保存的「切换后进入游戏」设置 |
| `wuwa-account-switcher.exe --account 0123 --enter-game` | 本次登录后继续进入游戏 |
| `wuwa-account-switcher.exe --account 0123 --no-enter-game` | 本次登录后停在「点击连接」界面 |
| `wuwa-account-switcher.exe --help` | 查看全部单次覆盖参数 |

本地配置默认保存在 `%LOCALAPPDATA%\WuwaAccountSwitcher\settings.json`。若配置文件损坏，启动界面时会提示是否备份原文件为 `.bak` 并恢复默认设置。

## 接入 MAS

1. 在 MAS 通用脚本的「游戏配置」中关闭「启用游戏相关功能」。
2. 在本工具的「MAS 接入」页选中目标账号，选择交接方式后点击「导出 `.cmd`」（若有未保存更改会提示先保存）。
3. 在 MAS 对应账号的编辑页启用「任务前执行脚本」，选择导出的 `.cmd` 文件。
4. 请确保 MAS 以管理员身份运行（与鸣潮客户端权限一致），并运行在同一个可交互的 Windows 桌面。

> 当前 MAS 在前置脚本失败后仍会继续运行主脚本。本工具仅在目标画面就绪后返回退出码 `0`。重新移动或更新 EXE 路径后，请重新导出 `.cmd`。

## 从源码运行与构建

需要 Windows、Python 3.11 至 3.13 和 `uv`。右键项目根目录的 `start-ui.bat` →「以管理员身份运行」即可从源码打开配置界面（首次运行由 `uv` 自动准备依赖）。

```powershell
uv sync --group build
uv run wuwa-account-switcher --gui
uv run python -m unittest discover -s tests -v
uv run python -m PyInstaller --noconfirm --onedir --name wuwa-account-switcher --collect-all rapidocr_onnxruntime wuwa_account_switcher_entry.py
```

构建产物位于 `dist\wuwa-account-switcher`，分发时请打包整个目录并保留 EXE 同目录下的依赖文件。
