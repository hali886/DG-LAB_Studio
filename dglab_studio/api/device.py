"""设备与连接相关 API。"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body, HTTPException

from ..core.scheduler import MODES
from ..protocols.base import TransportError
from .deps import context

router = APIRouter(prefix="/api/device", tags=["device"])


def _c():
    return context().controller


@router.get("/status")
async def status() -> dict[str, Any]:
    return _c().status()


@router.get("/transports")
async def transports() -> dict[str, Any]:
    return {"transports": _c().catalog(), "program_modes": MODES}


@router.get("/pair")
async def pair_info() -> dict[str, Any]:
    return _c().pair_info()


@router.get("/relay")
async def relay_stats() -> dict[str, Any]:
    return context().relay.stats()


@router.post("/connect")
async def connect(body: dict[str, Any] = Body(...)) -> dict[str, Any]:
    key = body.get("transport") or body.get("key")
    if not key:
        raise HTTPException(400, "缺少 transport")
    kwargs = {k: body[k] for k in ("address", "url", "mock", "timeout") if k in body}
    try:
        return await _c().connect(key, **kwargs)
    except TransportError as exc:
        raise HTTPException(400, str(exc)) from exc


@router.post("/disconnect")
async def disconnect(body: dict[str, Any] = Body(default={})) -> dict[str, Any]:
    # 不传 device_id 时断开全部（兼容旧版「断开」按钮）
    await _c().disconnect(body.get("device_id") or None)
    return {"ok": True}


@router.post("/scan")
async def scan(body: dict[str, Any] = Body(default={})) -> dict[str, Any]:
    try:
        return {"devices": await _c().scan(float(body.get("timeout", 5)))}
    except TransportError as exc:
        return {"devices": [], "error": str(exc)}


@router.post("/strength")
async def set_strength(body: dict[str, Any] = Body(...)) -> dict[str, Any]:
    await _c().set_strength(str(body.get("channel", "A")), int(body.get("value", 0)))
    return _c().status()


@router.post("/add")
async def add_strength(body: dict[str, Any] = Body(...)) -> dict[str, Any]:
    await _c().add_strength(str(body.get("channel", "A")), int(body.get("delta", 1)))
    return _c().status()


@router.post("/clear")
async def clear_pulse(body: dict[str, Any] = Body(...)) -> dict[str, Any]:
    await _c().clear_pulse(str(body.get("channel", "A")))
    return {"ok": True}


@router.post("/play")
async def play_waveform(body: dict[str, Any] = Body(...)) -> dict[str, Any]:
    await _c().play_waveform(
        str(body.get("key", "breath")), str(body.get("channel", "A")),
        bool(body.get("loop", False)), float(body.get("duration", 0) or 0))
    return _c().status()


@router.post("/frames")
async def send_frames(body: dict[str, Any] = Body(...)) -> dict[str, Any]:
    await _c().send_frames(
        list(body.get("frames") or []), str(body.get("channel", "A")),
        bool(body.get("loop", False)), float(body.get("duration", 0) or 0))
    return {"ok": True}


@router.post("/stop")
async def stop_all() -> dict[str, Any]:
    await _c().stop_all()
    return _c().status()


@router.post("/estop")
async def emergency_stop(body: dict[str, Any] = Body(default={})) -> dict[str, Any]:
    await _c().emergency_stop(bool(body.get("engage", True)))
    return _c().status()


@router.post("/program/start")
async def program_start(body: dict[str, Any] = Body(...)) -> dict[str, Any]:
    await _c().start_program(str(body.get("mode", "ramp")), body.get("params") or {})
    return _c().status()


@router.post("/program/stop")
async def program_stop() -> dict[str, Any]:
    await _c().stop_program()
    return _c().status()


@router.post("/soft-limit")
async def soft_limit(body: dict[str, Any] = Body(...)) -> dict[str, Any]:
    try:
        await _c().set_soft_limit(int(body.get("a", 100)), int(body.get("b", 100)))
    except TransportError as exc:
        raise HTTPException(400, str(exc)) from exc
    return {"ok": True}


@router.post("/sensor-command")
async def sensor_command(body: dict[str, Any] = Body(...)) -> dict[str, Any]:
    try:
        await _c().sensor_command(str(body["name"]), **(body.get("args") or {}))
    except (TransportError, KeyError) as exc:
        raise HTTPException(400, str(exc)) from exc
    return {"ok": True}
