import json
import math
import os
import re
import tempfile
from dataclasses import asdict, dataclass, field
from pathlib import Path

DEFAULT_STARTUP_TIMEOUT = 180


@dataclass(frozen=True)
class Timing:
    click_delay: float = 0.15
    control_wait: float = 0.65
    transition_wait: float = 1.8
    scene_probe: float = 4.0
    connect_retry: float = 6.0

    def __post_init__(self) -> None:
        for name, value in asdict(self).items():
            minimum = 0.1 if name != "connect_retry" else 2
            if (
                type(value) not in (int, float)
                or not math.isfinite(value)
                or not minimum <= value <= 60
            ):
                raise ValueError(f"高级设置 {name} 需介于 {minimum:g} 和 60 秒之间")


@dataclass(frozen=True)
class Settings:
    client: str = ""
    launcher: str = ""
    launch_arguments: list[str] = field(default_factory=list)
    enter_game: bool = False
    accounts: dict[str, str] = field(default_factory=dict)
    account: str = ""
    startup_timeout: int = DEFAULT_STARTUP_TIMEOUT
    timing: Timing = field(default_factory=Timing)

    def __post_init__(self) -> None:
        if (
            type(self.startup_timeout) is not int
            or not 30 <= self.startup_timeout <= 540
        ):
            raise ValueError("游戏启动超时需介于 30 和 540 秒之间")


def settings_path() -> Path:
    directory = Path(os.environ.get("LOCALAPPDATA", Path.home()))
    return directory / "WuwaAccountSwitcher" / "settings.json"


def valid_account(value: str) -> bool:
    return isinstance(value, str) and re.fullmatch(r"[0-9]{4}", value) is not None


def load(path: Path) -> Settings:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        if path.resolve() != settings_path().resolve():
            return Settings()
        legacy_path = path.parent.with_name("WWAccountSwitcher") / path.name
        try:
            data = json.loads(legacy_path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return Settings()
    if not isinstance(data, dict):
        raise TypeError("配置文件必须包含 JSON 对象")
    if "timing" in data:
        timing = data["timing"]
        if not isinstance(timing, dict):
            raise ValueError("高级设置字段格式错误")
        data["timing"] = Timing(**timing)
    settings = Settings(**data)
    if (
        not all(
            isinstance(value, str)
            for value in (settings.client, settings.launcher, settings.account)
        )
        or not isinstance(settings.enter_game, bool)
        or not isinstance(settings.launch_arguments, list)
        or not all(isinstance(value, str) for value in settings.launch_arguments)
        or not isinstance(settings.accounts, dict)
        or not all(
            valid_account(key) and isinstance(name, str)
            for key, name in settings.accounts.items()
        )
        or (settings.account and not valid_account(settings.account))
    ):
        raise ValueError("配置文件字段格式错误")
    return settings


def save(path: Path, settings: Settings) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        mode="w", encoding="utf-8", dir=path.parent, delete=False
    ) as stream:
        temporary = Path(stream.name)
        try:
            stream.write(
                json.dumps(asdict(settings), ensure_ascii=False, indent=2) + "\n"
            )
            stream.flush()
            os.fsync(stream.fileno())
        except BaseException:
            stream.close()
            temporary.unlink(missing_ok=True)
            raise
    try:
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def backup_corrupted(path: Path) -> Path | None:
    if not path.is_file():
        return None
    backup = path.with_name(f"{path.name}.bak")
    counter = 1
    while backup.exists():
        backup = path.with_name(f"{path.name}.bak.{counter}")
        counter += 1
    path.replace(backup)
    return backup
