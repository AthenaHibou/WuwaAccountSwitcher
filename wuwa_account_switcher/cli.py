import argparse
import logging
import sys
from dataclasses import replace
from pathlib import Path

from .config import load, settings_path, valid_account


def _account(value: str) -> str:
    if not valid_account(value):
        raise argparse.ArgumentTypeError("账号必须是四位数字")
    return value


def parser() -> argparse.ArgumentParser:
    result = argparse.ArgumentParser(description="鸣潮启动及账切")
    result.add_argument("--gui", action="store_true", help="打开配置界面")
    result.add_argument(
        "--config", type=Path, default=settings_path(), help="配置文件路径"
    )
    result.add_argument("--account", type=_account, help="目标手机号尾号")
    result.add_argument("--client", help="本次使用的客户端路径")
    result.add_argument("--launcher", help="本次使用的启动程序路径")
    result.add_argument(
        "--launch-arg", action="append", help="本次启动参数，可重复传入"
    )
    enter = result.add_mutually_exclusive_group()
    enter.add_argument(
        "--enter-game",
        dest="enter_game",
        action="store_true",
        help="登录完成后点击连接进入游戏",
    )
    enter.add_argument(
        "--no-enter-game",
        dest="enter_game",
        action="store_false",
        help="登录完成后停在待连接界面",
    )
    result.set_defaults(enter_game=None)
    return result


def resolve(path: Path, args: argparse.Namespace):
    settings = load(path)
    names = {
        "account": "account",
        "client": "client",
        "launcher": "launcher",
        "launch_arg": "launch_arguments",
        "enter_game": "enter_game",
    }
    return replace(
        settings,
        **{
            field: value
            for argument, field in names.items()
            if (value := getattr(args, argument)) is not None
        },
    )


def main(argv: list[str] | None = None) -> int:
    if argv is None:
        # MAS decodes captured process output as UTF-8 first.
        if sys.stdout is not None:
            sys.stdout.reconfigure(encoding="utf-8")
        if sys.stderr is not None:
            sys.stderr.reconfigure(encoding="utf-8")
    arguments = sys.argv[1:] if argv is None else argv
    args = parser().parse_args(arguments)
    try:
        if args.gui or not arguments:
            from .ui import show

            show(args.config)
        else:
            from .runner import run

            run(
                resolve(args.config, args),
                on_log=lambda message: print(message, flush=True),
            )
    except (KeyboardInterrupt, InterruptedError):
        print("账切已取消", file=sys.stderr)
        return 130
    except Exception as error:
        logging.getLogger(__name__).debug("账切失败", exc_info=True)
        print(f"账切失败：{error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
