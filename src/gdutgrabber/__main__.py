"""命令行入口：python -m gdutgrabber / gdutgrabber。"""

from __future__ import annotations

import argparse
from collections.abc import Sequence

from gdutgrabber import APP_NAME, __version__


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog=APP_NAME, description="广工选课桌面小助手")
    parser.add_argument("--version", action="version", version=f"{APP_NAME} {__version__}")
    parser.add_argument("--debug", action="store_true", help="开发调试：打开 WebView 调试工具")
    args = parser.parse_args(argv)

    # 必须在任何 httpx 客户端创建之前清理 NO_PROXY 里的方括号 IPv6 写法
    from gdutgrabber.proxy import normalize_proxy_env

    normalize_proxy_env()

    from gdutgrabber.app import run

    run(debug=args.debug)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
