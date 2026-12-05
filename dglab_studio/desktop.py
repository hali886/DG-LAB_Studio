"""Windows EXE / 桌面版启动入口。

与 ``python -m dglab_studio`` 的区别：

* 打包后不再依赖 ``__file__`` 定位资源，统一走 :mod:`dglab_studio.config`
  的资源根 / 可写数据根；
* 首次运行在 exe 同目录生成 ``userdata/``、``plugins/``、``.env.example``，
  用户数据与程序本体分离，升级时直接替换 exe 即可；
* 端口被占用时自动顺延，避免双击后「启动失败但窗口一闪而过」；
* 无控制台构建（sys.stdout 为 None）时把输出落到 ``userdata/launcher.log``。

保留控制台窗口版：关闭窗口 = 退出程序。
"""

from __future__ import annotations

import argparse
import os
import shutil
import socket
import sys
import threading
import webbrowser
from pathlib import Path

from . import __app_name__, __version__
from .config import (APP_DIR, BUNDLE_ROOT, IS_FROZEN, USER_PLUGIN_DIR,
                     USERDATA, ensure_utf8_console, load_dotenv, store)


def _prepare_layout() -> None:
    """创建可写目录并放置使用提示；所有写入失败都静默降级。"""
    # 必须最先执行：Windows 默认代码页可能是 cp1252，中文输出会直接抛异常
    ensure_utf8_console()
    for directory in (USERDATA, USERDATA / "backgrounds",
                      USERDATA / "waveforms", USER_PLUGIN_DIR):
        try:
            directory.mkdir(parents=True, exist_ok=True)
        except OSError:
            pass

    if not IS_FROZEN:
        return

    # 无控制台构建时 stdout/stderr 为 None，logging / print 会踩空
    if sys.stdout is None or sys.stderr is None:
        try:
            handle = open(USERDATA / "launcher.log", "a", encoding="utf-8", buffering=1)
            if sys.stdout is None:
                sys.stdout = handle
            if sys.stderr is None:
                sys.stderr = handle
        except OSError:
            pass

    try:
        src = BUNDLE_ROOT / ".env.example"
        dst = APP_DIR / ".env.example"
        if src.is_file() and not dst.exists():
            shutil.copyfile(src, dst)
    except OSError:
        pass

    try:
        hint = USER_PLUGIN_DIR / "把插件放这里.txt"
        if not hint.exists():
            hint.write_text(
                "把单个 .py 插件文件放在本目录，重启软件后在「插件」页启用。\n"
                "插件需继承 dglab_studio.plugins.base.Plugin，"
                "可参考仓库 plugins/ 与内置插件源码。\n",
                encoding="utf-8")
        notice = APP_DIR / "使用说明.txt"
        if not notice.exists():
            notice.write_text(
                f"{__app_name__} {__version__} — Windows 便携版\n"
                "========================================\n"
                "1. 双击 exe 启动，稍后会自动打开浏览器；界面地址 http://127.0.0.1:8765/\n"
                "2. 黑色控制台窗口是服务进程，关闭它即退出程序。\n"
                "3. 配置、主题背景、自制波形保存在 userdata/ 目录，升级时请勿删除。\n"
                "4. 自定义 AI API：把 .env.example 复制为 .env 并填写 "
                "DG_STUDIO_AI_API_KEY / DG_STUDIO_AI_BASE_URL / DG_STUDIO_AI_MODEL，重启生效。\n"
                "5. 蓝牙直连需要额外安装 bleak（本 EXE 默认使用 App 中继 / 模拟后端）。\n"
                "6. 更多说明见项目 README 与 GitHub Releases 页面。\n",
                encoding="utf-8")
    except OSError:
        pass


def _free_port(preferred: int, host: str) -> int:
    """端口占用时向后顺延，最多探测 20 个。"""
    bind_host = "0.0.0.0" if host in ("0.0.0.0", "::", "") else host
    for port in range(preferred, preferred + 20):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            try:
                sock.bind((bind_host, port))
                return port
            except OSError:
                continue
    return preferred


def main() -> None:
    _prepare_layout()
    load_dotenv()

    parser = argparse.ArgumentParser(
        prog="DG-LAB_Studio",
        description=f"{__app_name__} {__version__} —— Windows 便携版")
    parser.add_argument("--host", default=os.environ.get("DG_STUDIO_HOST", "127.0.0.1"))
    parser.add_argument("--port", "--http-port", type=int, dest="port",
                        default=int(os.environ.get("DG_STUDIO_HTTP_PORT", "8765")))
    parser.add_argument("--no-browser", action="store_true", help="不自动打开浏览器")
    parser.add_argument("--demo", action="store_true", help="连接模拟设备（演示）")
    parser.add_argument("--v3-port", type=int, default=None, help="旧 SOCKET 中继端口")
    parser.add_argument("--v4-port", type=int, default=None, help="新 SOCKET 中继端口")
    args = parser.parse_args()

    if args.demo:
        os.environ["DG_STUDIO_DEMO"] = "1"
    if args.v3_port:
        os.environ["DG_STUDIO_V3_PORT"] = str(args.v3_port)
    if args.v4_port:
        os.environ["DG_STUDIO_V4_PORT"] = str(args.v4_port)
    store.reload_env()  # store 在模块导入时已初始化，需重新注入端口参数

    port = _free_port(args.port, args.host)
    shown_host = "127.0.0.1" if args.host in ("0.0.0.0", "::") else args.host
    url = f"http://{shown_host}:{port}/"

    print("=" * 58)
    print(f"  {__app_name__} {__version__}  (Windows 便携版)")
    print(f"  界面地址   : {url}")
    print(f"  数据目录   : {USERDATA}")
    print(f"  插件目录   : {USER_PLUGIN_DIR}")
    print(f"  更新策略   : 默认不检查更新（设置页可手动检查）")
    print("  关闭本窗口 = 退出程序")
    print("=" * 58, flush=True)

    if not args.no_browser and os.environ.get("DG_STUDIO_NO_BROWSER") != "1":
        threading.Timer(1.5, lambda: webbrowser.open(url)).start()

    # 传 app 对象而非 "dglab_studio.app:app" 字符串：PyInstaller 的 PYZ
    # 里模块可正常导入，但直接传对象能避开 frozen 下的动态导入差异。
    import uvicorn
    from .app import app
    uvicorn.run(app, host=args.host, port=port, log_level="info")


if __name__ == "__main__":
    main()
