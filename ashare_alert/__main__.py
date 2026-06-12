from __future__ import annotations

import argparse
import sys

from .config import load_settings
from .pipeline import run_daily


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="ashare-alert", description="A股盘前智能预警日报生成器")
    sub = parser.add_subparsers(dest="command", required=True)
    daily = sub.add_parser("daily", help="生成指定日期的盘前日报")
    daily.add_argument("--date", dest="date", default=None, help="报告日期，格式 YYYY-MM-DD；默认今天")
    daily.add_argument("--config", dest="config", default="config/settings.toml", help="配置文件路径")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command == "daily":
        settings = load_settings(args.config)
        result = run_daily(args.date, settings)
        sources = result.get("data_sources", {})
        if any("sample" in str(value) or "fallback" in str(value) for value in sources.values()):
            print("WARNING: 当前报告使用了样例/降级数据，不是实时行情。")
        print(f"Markdown: {result['outputs']['markdown']}")
        print(f"HTML: {result['outputs']['html']}")
        print(f"Run JSON: {result['outputs']['run_json']}")
        return 0
    parser.print_help()
    return 1


if __name__ == "__main__":
    sys.exit(main())
