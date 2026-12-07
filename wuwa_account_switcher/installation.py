from pathlib import Path

CLIENT_RELATIVE = Path("Client/Binaries/Win64/Client-Win64-Shipping.exe")
LAUNCHER_NAME = "launcher.exe"
DIRECT_START_NAME = "Wuthering Waves.exe"


def locate_installation(directory: Path) -> tuple[Path, Path]:
    """Find both executables near the selected launcher or game directory."""
    directory = directory.resolve()
    if not directory.is_dir():
        raise ValueError("请选择有效的鸣潮安装目录")

    # Look for the game's fixed client layout, with up to two enclosing folders.
    for pattern in (
        str(CLIENT_RELATIVE),
        f"*/{CLIENT_RELATIVE.as_posix()}",
        f"*/*/{CLIENT_RELATIVE.as_posix()}",
    ):
        clients = sorted(
            {
                candidate.resolve()
                for candidate in directory.glob(pattern)
                if candidate.is_file()
            }
        )
        if len(clients) > 1:
            raise ValueError("此目录中找到多个鸣潮客户端，请选择具体的游戏目录")
        if clients:
            break
    if not clients:
        raise ValueError("未找到鸣潮客户端，请选择官方启动器目录或游戏安装目录")

    client = clients[0]
    game_root = client.parents[3]
    launcher_dirs = [game_root]
    if game_root.is_relative_to(directory):
        for parent in game_root.parents:
            if not parent.is_relative_to(directory):
                break
            launcher_dirs.append(parent)
    if (
        game_root.name.casefold() == "wuthering waves game"
        and game_root.parent not in launcher_dirs
    ):
        launcher_dirs.append(game_root.parent)

    candidates = [root / LAUNCHER_NAME for root in launcher_dirs]
    candidates.append(game_root / DIRECT_START_NAME)
    for candidate in candidates:
        if candidate.is_file():
            return client, candidate.resolve()
    raise ValueError(
        "已找到客户端，但未找到 launcher.exe 或 Wuthering Waves.exe。可在下方手动选择。"
    )
