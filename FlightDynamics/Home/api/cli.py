"""Console entry point for the loopback-only web backend."""

from __future__ import annotations

import argparse
import secrets
import socket
import threading
import webbrowser
from typing import Sequence


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="启动本地轨迹预测 Web API")
    parser.add_argument(
        "--host",
        default="127.0.0.1",
        choices=["127.0.0.1", "localhost"],
        help="仅允许绑定本机回环地址",
    )
    parser.add_argument("--port", default=0, type=int, help="端口；0 表示自动选择空闲端口")
    parser.add_argument("--open-browser", action=argparse.BooleanOptionalAction, default=True)
    parser.add_argument("--reload", action="store_true")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    import uvicorn

    if args.reload:
        raise SystemExit("--reload 与进程内安全会话不兼容")
    from Home.api.app import create_app

    port = args.port or _available_port(args.host)
    token = secrets.token_urlsafe(32)
    if args.open_browser:
        threading.Timer(0.5, webbrowser.open, args=(f"http://{args.host}:{port}/#session_token={token}",)).start()
    uvicorn.run(create_app(session_token=token), host=args.host, port=port)
    return 0


def _available_port(host: str) -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind((host, 0))
        return int(sock.getsockname()[1])


if __name__ == "__main__":
    raise SystemExit(main())
