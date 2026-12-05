"""更新渠道 API（默认不检查，仅手动触发）。"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body

from .deps import context

router = APIRouter(prefix="/api/update", tags=["update"])


@router.get("/info")
async def info() -> dict[str, Any]:
    data = context().updater.info()
    data["startup_policy"] = context().updater.startup_check()
    return data


@router.post("/check")
async def check() -> dict[str, Any]:
    """用户手动点击「检查更新」时才会访问 GitHub。"""
    return await context().updater.check(force=True)


@router.post("/apply")
async def apply(body: dict[str, Any] = Body(default={})) -> dict[str, Any]:
    return await context().updater.apply(str(body.get("mode", "git")))


@router.post("/config")
async def configure(body: dict[str, Any] = Body(...)) -> dict[str, Any]:
    patch = {k: body[k] for k in ("repo", "channel", "check_on_startup")
             if k in body}
    token = body.get("token")
    if token and token != "***":
        context().config.data.update.token = token  # 仅内存，不落盘
    context().config.update({"update": patch})
    return context().updater.info()
