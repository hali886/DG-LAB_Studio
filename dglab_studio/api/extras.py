"""v0.2.4 新增 API：多设备、AB 同步、一键开火、设备联动、配件控制、关于赞助。

v0.2.5：联动规则升级为官方 App 风格可视化目录（分组触发器 / 动作参数 /
条件运算 / 玩法模板），并新增 ``POST /api/links/template`` 一键套用模板。
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body, HTTPException

from ..about import about
from ..protocols.base import TransportError
from .deps import context

router = APIRouter(prefix="/api", tags=["extras"])


def _c():
    return context().controller


def _auto():
    return _c().automation


# ---- 多设备 -------------------------------------------------------
@router.get("/devices")
async def devices() -> dict[str, Any]:
    c = _c()
    return {"devices": c.list_devices(), "active_id": c.active_id,
            "count": len(c.sessions),
            "transports": c.catalog(),
            "accessories": ACCESSORIES}


@router.post("/devices/active")
async def set_active(body: dict[str, Any] = Body(...)) -> dict[str, Any]:
    try:
        return _c().set_active(str(body.get("device_id", "")))
    except TransportError as exc:
        raise HTTPException(400, str(exc)) from exc


@router.delete("/devices/{device_id}")
async def disconnect_device(device_id: str) -> dict[str, Any]:
    try:
        await _c().disconnect(device_id)
    except TransportError as exc:
        raise HTTPException(400, str(exc)) from exc
    return {"ok": True, "devices": _c().list_devices()}


# ---- AB 通道同步 --------------------------------------------------
@router.get("/sync")
async def get_sync() -> dict[str, Any]:
    return {"sync": _auto().sync, "modes": ["same", "mirror", "offset"],
            "status": _c().status()}


@router.post("/sync")
async def set_sync(body: dict[str, Any] = Body(...)) -> dict[str, Any]:
    return {"sync": _auto().set_sync(body), "status": _c().status()}


# ---- 一键开火 -----------------------------------------------------
@router.get("/fire")
async def get_fire() -> dict[str, Any]:
    a = _auto()
    return {"fire": a.fire, "holding": a.holding,
            "waves": [w["key"] for w in _c().waveform_list()],
            "status": _c().status()}


@router.post("/fire/config")
async def set_fire(body: dict[str, Any] = Body(...)) -> dict[str, Any]:
    return {"fire": _auto().set_fire(body)}


@router.post("/fire/press")
async def fire_press() -> dict[str, Any]:
    try:
        return await _auto().fire_press()
    except TransportError as exc:
        raise HTTPException(400, str(exc)) from exc


@router.post("/fire/release")
async def fire_release() -> dict[str, Any]:
    return await _auto().fire_release()


# ---- 设备联动规则 -------------------------------------------------
@router.get("/links")
async def list_links() -> dict[str, Any]:
    a = _auto()
    meta = a.as_dict()
    return {"rules": a.list_rules(),
            "trigger_presets": meta["trigger_presets"],
            "action_types": meta["action_types"],
            "trigger_catalog": meta["trigger_catalog"],
            "action_catalog": meta["action_catalog"],
            "templates": meta["templates"],
            "condition_ops": meta["condition_ops"],
            "waves": [w["key"] for w in _c().waveform_list()],
            "devices": _c().list_devices(),
            "simulate_events": SIM_EVENTS}


@router.post("/links")
async def add_link(body: dict[str, Any] = Body(...)) -> dict[str, Any]:
    if not isinstance(body.get("action"), dict):
        raise HTTPException(400, "缺少 action")
    return {"rule": _auto().add_rule(body)}


@router.post("/links/template")
async def apply_link_template(body: dict[str, Any] = Body(...)) -> dict[str, Any]:
    """一键套用官方 App 风格玩法模板（可一次加入多条规则）。"""
    tid = str(body.get("template_id") or "")
    try:
        rules = _auto().apply_template(tid)
    except KeyError as exc:
        raise HTTPException(404, "模板不存在") from exc
    return {"ok": True, "rules": rules, "count": len(rules)}


@router.put("/links/{rule_id}")
async def update_link(rule_id: str, body: dict[str, Any] = Body(...)) -> dict[str, Any]:
    rule = _auto().update_rule(rule_id, body)
    if not rule:
        raise HTTPException(404, "规则不存在")
    return {"rule": rule}


@router.delete("/links/{rule_id}")
async def delete_link(rule_id: str) -> dict[str, Any]:
    if not _auto().delete_rule(rule_id):
        raise HTTPException(404, "规则不存在")
    return {"ok": True}


@router.post("/links/simulate")
async def simulate(body: dict[str, Any] = Body(...)) -> dict[str, Any]:
    topic = str(body.get("topic") or "sensor.event")
    data = body.get("data") or {}
    if not isinstance(data, dict):
        raise HTTPException(400, "data 必须是对象")
    await _auto().simulate(topic, data)
    return {"ok": True, "topic": topic, "data": data}


# ---- 配件控制 -----------------------------------------------------
ACCESSORIES = {
    "ble_pawprints": {
        "name": "爪印按钮传感器 V1.1", "type": "input",
        "desc": "按钮 / 加速度 / 角度 / 外部电压事件，可作为联动触发器",
        "commands": [
            {"name": "enable_data_stream", "label": "开启数据直传", "args": []},
            {"name": "disable_triggers", "label": "关闭自动触发", "args": []},
            {"name": "set_led", "label": "设置肩灯", "args": [
                {"key": "color", "label": "颜色 0-7", "type": "int", "default": 1},
                {"key": "blink_color", "label": "闪烁色(留空=常亮)", "type": "int", "optional": True},
                {"key": "speed", "label": "闪烁速度", "type": "int", "default": 3}]},
            {"name": "set_random_trigger", "label": "随机反应触发", "args": [
                {"key": "event_id", "label": "事件 ID", "type": "int", "default": 7},
                {"key": "min_s", "label": "最短秒", "type": "int", "default": 30},
                {"key": "max_s", "label": "最长秒", "type": "int", "default": 50},
                {"key": "reaction_s", "label": "反应秒", "type": "int", "default": 10}]},
            {"name": "reset_parameters", "label": "重置参数", "args": []},
            {"name": "calibrate_angles", "label": "校准角度", "args": []},
        ],
    },
    "ble_civet": {
        "name": "灵猫边缘控制传感器 V1", "type": "input",
        "desc": "气压值每 100ms 上报，可映射到强度",
        "commands": [
            {"name": "start_pressure_stream", "label": "开启气压上报", "args": []},
            {"name": "stop_pressure_stream", "label": "停止气压上报", "args": []},
            {"name": "reset_pressure", "label": "重置气压读值", "args": []},
            {"name": "flip_screen", "label": "翻转屏幕", "args": [
                {"key": "direction", "label": "方向 0/1", "type": "int", "default": 1}]},
        ],
    },
    "ble_opossum": {
        "name": "负鼠振动控制器 V1", "type": "output",
        "desc": "A/B 双通道振动，按键状态可上报并触发联动",
        "commands": [
            {"name": "set_strength", "label": "设置振动强度", "args": [
                {"key": "channel", "label": "通道", "type": "str", "default": "A"},
                {"key": "value", "label": "强度 0-200", "type": "int", "default": 30}]},
            {"name": "clear_pulse", "label": "清空振动波形", "args": [
                {"key": "channel", "label": "通道", "type": "str", "default": "A"}]},
            {"name": "stop_all", "label": "全部停止", "args": []},
        ],
    },
}

SIM_EVENTS = [
    {"label": "爪印 · 按下按钮", "topic": "sensor.event",
     "data": {"device": "ble_pawprints", "event": "telemetry", "pressed": True}},
    {"label": "爪印 · 松开按钮", "topic": "sensor.event",
     "data": {"device": "ble_pawprints", "event": "telemetry", "pressed": False}},
    {"label": "爪印 · 触发事件", "topic": "sensor.event",
     "data": {"device": "ble_pawprints", "event": "trigger", "event_id": 7}},
    {"label": "负鼠 · 按下 A 键", "topic": "sensor.event",
     "data": {"device": "ble_opossum", "event": "buttons", "pressed": ["A"]}},
    {"label": "灵猫 · 气压 35kPa", "topic": "sensor.event",
     "data": {"device": "ble_civet", "event": "pressure", "kpa": 35}},
    {"label": "游戏 · 受击", "topic": "game.event",
     "data": {"type": "damage", "amount": 30}},
]


@router.get("/accessories")
async def accessories() -> dict[str, Any]:
    return {"accessories": ACCESSORIES, "simulate_events": SIM_EVENTS,
            "connected": [d for d in _c().list_devices()
                          if d["key"] in ACCESSORIES]}


@router.post("/accessories/command")
async def accessory_command(body: dict[str, Any] = Body(...)) -> dict[str, Any]:
    device_id = str(body.get("device_id") or "")
    session = _c().sessions.get(device_id)
    if not session:
        raise HTTPException(400, "请先连接该配件设备")
    key = session["key"]
    spec = ACCESSORIES.get(key)
    if not spec:
        raise HTTPException(400, "该设备不是配件")
    name = str(body.get("command") or "")
    allowed = {c["name"] for c in spec["commands"]}
    if name not in allowed:
        raise HTTPException(400, f"不允许的指令: {name}")
    args: dict[str, Any] = {}
    for arg in next(c for c in spec["commands"] if c["name"] == name)["args"]:
        raw = (body.get("args") or {}).get(arg["key"])
        if raw in (None, "") and arg.get("optional"):
            continue
        if raw is None:
            raw = arg.get("default")
        try:
            args[arg["key"]] = int(raw) if arg["type"] == "int" else str(raw)
        except (TypeError, ValueError) as exc:
            raise HTTPException(400, f"参数 {arg['key']} 无效") from exc
    try:
        await _c().sensor_command(name, device_id, **args)
    except (TransportError, TypeError) as exc:
        raise HTTPException(400, str(exc)) from exc
    return {"ok": True, "command": name, "args": args, "status": _c().status()}


# ---- 关于 / 赞助 --------------------------------------------------
@router.get("/about")
async def about_info() -> dict[str, Any]:
    data = about()
    data["runtime"] = {
        "device_count": len(_c().sessions),
        "wave_count": len(_c().waveform_list()),
        "category_count": len(_c().waveform_categories()),
        "link_count": len(_auto().list_rules()),
    }
    return data
