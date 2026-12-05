"""FastAPI 应用组装：依赖注入、生命周期、静态资源。"""

from __future__ import annotations

import logging
import os
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from . import __app_name__, __version__
from .ai import AIAgent, AITools
from .api import ROUTERS
from .api.deps import AppContext, set_context
from .config import BUNDLE_ROOT, ROOT, USERDATA, store
from .core import DeviceController, SafetyGuard
from .events import bus
from .plugins import PluginManager
from .protocols import registry
from .protocols.socket import RelayServer
from .updater import Updater

logging.basicConfig(level=logging.INFO,
                    format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logger = logging.getLogger("dglab_studio")

# 打包后 __file__ 落在 _MEIPASS 内，显式从资源根解析，避免依赖 .pyc 虚拟路径。
WEB_DIR = BUNDLE_ROOT / "dglab_studio" / "web"


@asynccontextmanager
async def lifespan(app: FastAPI):
    safety = SafetyGuard(store)
    relay = RelayServer(bus, store)
    controller = DeviceController(bus, store, safety, registry, relay)
    await relay.start()

    plugins = PluginManager(controller, bus, store)
    await plugins.start()
    await controller.start_automation()

    tools = AITools(controller, bus, store)
    agent = AIAgent(tools, store, bus)
    updater = Updater(store, bus)
    set_context(AppContext(bus=bus, config=store, safety=safety, registry=registry,
                           relay=relay, controller=controller, plugins=plugins,
                           tools=tools, agent=agent, updater=updater))

    # 默认不检查更新：这里只读取策略，不会发出任何网络请求
    updater.startup_check()
    logger.info("更新策略：%s", "启动时检查" if store.data.update.check_on_startup
                else "默认不检查（手动触发）")

    if os.environ.get("DG_STUDIO_DEMO") == "1":
        await controller.connect("mock")
        logger.info("演示模式：已连接模拟设备")

    logger.info("%s %s 已就绪，中继 V3=%s V4=%s，插件 %d 个",
                __app_name__, __version__, store.data.relay.v3_port,
                store.data.relay.v4_port, len(plugins.list()))
    yield

    await controller.stop_automation()
    await plugins.stop()
    await controller.disconnect()
    await relay.stop()
    logger.info("已停止")


app = FastAPI(title=__app_name__, version=__version__,
              description="模块化 DG-LAB 设备控制工作台", lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"],
                   allow_headers=["*"])

for router in ROUTERS:
    app.include_router(router)

(USERDATA / "backgrounds").mkdir(parents=True, exist_ok=True)
app.mount("/static/user", StaticFiles(directory=USERDATA / "backgrounds"), name="user")
app.mount("/static", StaticFiles(directory=WEB_DIR), name="static")


@app.get("/")
async def index() -> FileResponse:
    return FileResponse(WEB_DIR / "index.html")


@app.get("/health")
async def health() -> dict:
    return {"ok": True, "app": __app_name__, "version": __version__,
            "protocols": registry.keys()}
