"""插件管理 API。"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body, HTTPException
from fastapi.responses import HTMLResponse

from .deps import context

router = APIRouter(prefix="/api/plugins", tags=["plugins"])


def _m():
    return context().plugins


@router.get("")
async def list_plugins() -> dict[str, Any]:
    return {"plugins": _m().list()}


@router.get("/{ident}")
async def get_plugin(ident: str) -> dict[str, Any]:
    data = _m().get(ident)
    if not data:
        raise HTTPException(404, "插件不存在")
    return data


@router.post("/rescan")
async def rescan() -> dict[str, Any]:
    _m().scan()
    return {"plugins": _m().list()}


@router.post("/{ident}/enable")
async def enable(ident: str) -> dict[str, Any]:
    try:
        return await _m().enable(ident)
    except (KeyError, RuntimeError) as exc:
        raise HTTPException(400, str(exc)) from exc


@router.post("/{ident}/disable")
async def disable(ident: str) -> dict[str, Any]:
    try:
        return await _m().disable(ident)
    except KeyError as exc:
        raise HTTPException(404, str(exc)) from exc


@router.post("/{ident}/reload")
async def reload(ident: str) -> dict[str, Any]:
    try:
        return await _m().reload(ident)
    except (KeyError, RuntimeError) as exc:
        raise HTTPException(400, str(exc)) from exc


@router.post("/{ident}/configure")
async def configure(ident: str, body: dict[str, Any] = Body(...)) -> dict[str, Any]:
    try:
        return _m().configure(ident, body.get("settings") or body)
    except KeyError as exc:
        raise HTTPException(404, str(exc)) from exc


@router.post("/{ident}/command/{command}")
async def command(ident: str, command: str,
                  body: dict[str, Any] = Body(default={})) -> dict[str, Any]:
    try:
        result = await _m().execute(ident, command, body)
        return {"ok": True, "result": result}
    except (KeyError, RuntimeError) as exc:
        raise HTTPException(400, str(exc)) from exc


@router.get("/{ident}/panel")
async def panel(ident: str) -> HTMLResponse:
    return HTMLResponse(_m().panel(ident))
