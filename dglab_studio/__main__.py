"""命令行入口：``python -m dglab_studio`` / ``dglab-studio``。"""

from __future__ import annotations

import argparse
import os
import threading
import webbrowser

import uvicorn

from . import __app_name__, __version__
from .config import ensure_utf8_console, load_dotenv, store


def main() -> None:
    # Windows cmd 默认代码页可能不支持中文，先切到 UTF-8
    ensure_utf8_console()
    # 在解析命令行默认值之前加载 .env，使 DG_STUDIO_HOST / DG_STUDIO_HTTP_PORT
    # 以及 AI / 更新渠道配置都能通过 .env 生效（真实环境变量始终优先）。
    load_dotenv()
    parser = argparse.ArgumentParser(
        prog="dglab-studio",
        description=f"{__app_name__} {__version__} —— 模块化 DG-LAB 设备控制工作台")
    parser.add_argument("--host", default=os.environ.get("DG_STUDIO_HOST", "127.0.0.1"))
    parser.add_argument("--http-port", type=int,
                        default=int(os.environ.get("DG_STUDIO_HTTP_PORT", "8765")))
    parser.add_argument("--no-browser", action="store_true", help="不自动打开浏览器")
    parser.add_argument("--demo", action="store_true",
                        help="启动时连接模拟设备（仅用于演示/开发）")
    parser.add_argument("--v3-port", type=int, default=None, help="旧 SOCKET 中继端口")
    parser.add_argument("--v4-port", type=int, default=None, help="新 SOCKET 中继端口")
    args = parser.parse_args()

    if args.demo:
        os.environ["DG_STUDIO_DEMO"] = "1"
    if args.v3_port:
        os.environ["DG_STUDIO_V3_PORT"] = str(args.v3_port)
    if args.v4_port:
        os.environ["DG_STUDIO_V4_PORT"] = str(args.v4_port)
    store.reload_env()  # 让 --v3-port / --v4-port 对已初始化的配置单例生效

    url = f"http://{'127.0.0.1' if args.host in ('0.0.0.0', '::') else args.host}:{args.http_port}"
    print(f"\n  {__app_name__} {__version__}")
    print(f"  界面:      {url}")
    print(f"  中继 V4:   ws://{args.host}:{args.v4_port or os.environ.get('DG_STUDIO_V4_PORT', 9998)}")
    print(f"  中继 V3:   ws://{args.host}:{args.v3_port or os.environ.get('DG_STUDIO_V3_PORT', 9999)}")
    print("  更新策略:  默认不检查更新（设置页可手动检查）\n")

    if not args.no_browser:
        threading.Timer(1.5, lambda: webbrowser.open(url)).start()
    uvicorn.run("dglab_studio.app:app", host=args.host, port=args.http_port,
                log_level="info")


if __name__ == "__main__":
    main()
