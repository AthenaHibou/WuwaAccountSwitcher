# WuwaAccountSwitcher · 鸣潮账号切换

Windows 下独立启动 PC 国服鸣潮，选择已保存的账号并登录，可选自动进入游戏。项目基于插件化后的 [OK-WW 适配器](https://github.com/AUTO-MAS-Project/AUTO-MAS-Okww-Adapter/tree/52f5e56)，沿用 AGPL-3.0-or-later。

## 配置

运行 `wuwa-account-switcher.exe` 打开配置界面。首次使用请在「启动设置」点「选择游戏目录」，选择官方启动器所在目录或游戏安装目录，工具会自动填入客户端和启动程序。也可以手动选择 `Client-Win64-Shipping.exe`，以及官方 `launcher.exe` 或 `Wuthering Waves.exe`。使用官方启动器前请完成游戏安装和更新。新增一个账号时填写登录页已保存的手机号后四位和备注，保存后可以测试切换。

「启动和账号」中的「游戏启动超时」默认 180 秒，供较慢的电脑使用。发现游戏窗口后立即继续。「高级设置」可调整点击前停顿、菜单和选号等待、切换画面等待、场景探测间隔及连接重试间隔，默认分别为 0.15、0.65、1.8、4 和 6 秒。修改后点「保存配置」，MAS 前置脚本会读取保存的设置。

工具选中目标账号后会提交登录。「切换后进入游戏」默认关闭，登录完成后停在待连接界面。开关开启后，工具继续点击连接并等待可操作画面。CLI 参数优先于本地配置，仅影响本次运行。

| 调用 | 交接状态 |
| --- | --- |
| `wuwa-account-switcher.exe --account 0123` | 沿用已保存设置 |
| `wuwa-account-switcher.exe --account 0123 --enter-game` | 进入游戏 |
| `wuwa-account-switcher.exe --account 0123 --no-enter-game` | 登录完成后停在待连接界面 |

本地配置默认位于 `%LOCALAPPDATA%\WuwaAccountSwitcher\settings.json`。旧版配置会在新配置尚未保存时继续读取，保存后使用新路径。重新导出 MAS 前置脚本可更新 EXE 路径。双击 EXE 打开界面，也可使用 `--gui`。调用 `--help` 查看单次覆盖选项。运行时应使用同一个可交互的 Windows 桌面，并保持游戏窗口在前台。

首次打开界面会显示「使用教程」。可以勾选「下次启动不再自动显示」，需要时仍可从右上角打开。

## 接入 MAS

1. 在 MAS 通用脚本的「游戏配置」里关闭「启用游戏相关功能」。
2. 在本工具的「MAS 接入」页选择账号并导出 `.cmd`。默认导出沿用 UI 保存的「切换后进入游戏」设置。
3. 在 MAS 对应账号的编辑页启用「任务前执行脚本」，选择导出的文件。通用脚本保留第三方脚本的主运行入口。

当前 MAS 在前置失败后仍会继续运行主脚本。工具只在对应画面就绪后返回 0。MAS 账号级前置脚本每个账号执行一次。

## 从源码运行与构建

需要 Windows、Python 3.11 至 3.13 和 uv。双击项目根目录的 `start-ui.bat` 即可从源码打开配置界面，首次运行会由 uv 准备依赖。

```powershell
uv sync --group build
uv run wuwa-account-switcher --gui
uv run python -m unittest discover -s tests
uv run python -m PyInstaller --noconfirm --onedir --name wuwa-account-switcher --collect-all rapidocr_onnxruntime wuwa_account_switcher_entry.py
```

运行包位于 `dist\wuwa-account-switcher`，使用时保留 EXE 同目录下的依赖文件。
