"""自动化层：A/B 通道同步、一键开火、设备间联动规则。

设计参考 DG-LAB 安卓 App 的「通道同步」与配件触发玩法：

* **波形同步**：向 A 播放波形时自动把同一组帧（或镜像帧）下发到 B；
* **强度同步**：设置 A 强度时 B 跟随（same 同值 / mirror 互补）；
* **一键开火**：按住输出自定义强度或波形，松开恢复按下前的强度、波形
  甚至程序化模式；带最长按住时间看门狗，防止页面失焦后持续输出；
* **设备联动**：任意事件总线事件（爪印按钮、负鼠按键、灵猫气压、
  游戏事件、App 反馈…）都可作为触发器，动作可作用于任意已连接设备。

所有动作最终都走 DeviceController，因此受 SafetyGuard 与急停约束。
配置持久化在 ``userdata/automation.json``，密钥不落盘。
"""

from __future__ import annotations

import asyncio
import json
import time
import uuid
from pathlib import Path
from typing import Any

from ..config import USERDATA

STATE_PATH = USERDATA / "automation.json"

TRIGGER_PRESETS = [
    {"topic": "sensor.event", "label": "爪印按钮按下",
     "trigger": {"topic": "sensor.event",
                 "match": {"device": "ble_pawprints", "event": "telemetry"},
                 "when": {"field": "pressed", "op": "truthy"}}},
    {"topic": "sensor.event", "label": "爪印按钮松开",
     "trigger": {"topic": "sensor.event",
                 "match": {"device": "ble_pawprints", "event": "telemetry"},
                 "when": {"field": "pressed", "op": "falsy"}}},
    {"topic": "sensor.event", "label": "爪印触发事件",
     "trigger": {"topic": "sensor.event",
                 "match": {"device": "ble_pawprints", "event": "trigger"}}},
    {"topic": "sensor.event", "label": "负鼠按键",
     "trigger": {"topic": "sensor.event",
                 "match": {"device": "ble_opossum", "event": "buttons"},
                 "when": {"field": "pressed", "op": "contains", "value": "A"}}},
    {"topic": "sensor.event", "label": "灵猫气压",
     "trigger": {"topic": "sensor.event",
                 "match": {"device": "ble_civet", "event": "pressure"},
                 "when": {"field": "kpa", "op": "gt", "value": 30}}},
    {"topic": "game.event", "label": "游戏事件",
     "trigger": {"topic": "game.event"}},
    {"topic": "device.state", "label": "设备状态变化",
     "trigger": {"topic": "device.state"}},
    {"topic": "device.report", "label": "设备上报",
     "trigger": {"topic": "device.report"}},
]

ACTION_TYPES = {
    "fire_press": "一键开火（按下）", "fire_release": "一键开火（松开恢复）",
    "set_strength": "设置强度", "add_strength": "增减强度",
    "play_waveform": "播放波形", "clear": "清空通道波形",
    "stop": "全部停止", "estop": "急停",
}

# ---- v0.2.5：官方 App 风格的可视化规则目录 -----------------------
# 触发器按「来源分组」，前端直接渲染成分组下拉；when 可在界面里改字段/运算/值。
TRIGGER_CATALOG: list[dict[str, Any]] = [
    {"id": "paw_press", "label": "爪印 · 按钮按下", "group": "爪印按钮",
     "trigger": {"topic": "sensor.event",
                 "match": {"device": "ble_pawprints", "event": "telemetry"},
                 "when": {"field": "pressed", "op": "truthy"}}},
    {"id": "paw_release", "label": "爪印 · 按钮松开", "group": "爪印按钮",
     "trigger": {"topic": "sensor.event",
                 "match": {"device": "ble_pawprints", "event": "telemetry"},
                 "when": {"field": "pressed", "op": "falsy"}}},
    {"id": "paw_trigger", "label": "爪印 · 随机触发事件", "group": "爪印按钮",
     "trigger": {"topic": "sensor.event",
                 "match": {"device": "ble_pawprints", "event": "trigger"}}},
    {"id": "paw_angle", "label": "爪印 · 姿态/角度变化", "group": "爪印按钮",
     "trigger": {"topic": "sensor.event",
                 "match": {"device": "ble_pawprints", "event": "angle"}}},
    {"id": "opossum_a", "label": "负鼠 · 按下 A 键", "group": "负鼠按键",
     "trigger": {"topic": "sensor.event",
                 "match": {"device": "ble_opossum", "event": "buttons"},
                 "when": {"field": "pressed", "op": "contains", "value": "A"}}},
    {"id": "opossum_b", "label": "负鼠 · 按下 B 键", "group": "负鼠按键",
     "trigger": {"topic": "sensor.event",
                 "match": {"device": "ble_opossum", "event": "buttons"},
                 "when": {"field": "pressed", "op": "contains", "value": "B"}}},
    {"id": "civet_gt", "label": "灵猫 · 气压高于阈值", "group": "灵猫气压",
     "trigger": {"topic": "sensor.event",
                 "match": {"device": "ble_civet", "event": "pressure"},
                 "when": {"field": "kpa", "op": "gt", "value": 30}}},
    {"id": "civet_lt", "label": "灵猫 · 气压低于阈值", "group": "灵猫气压",
     "trigger": {"topic": "sensor.event",
                 "match": {"device": "ble_civet", "event": "pressure"},
                 "when": {"field": "kpa", "op": "lt", "value": 10}}},
    {"id": "game_damage", "label": "游戏 · 受击", "group": "游戏事件",
     "trigger": {"topic": "game.event", "match": {"type": "damage"}}},
    {"id": "game_heal", "label": "游戏 · 治疗", "group": "游戏事件",
     "trigger": {"topic": "game.event", "match": {"type": "heal"}}},
    {"id": "game_combo", "label": "游戏 · 连击", "group": "游戏事件",
     "trigger": {"topic": "game.event", "match": {"type": "combo"}}},
    {"id": "device_state", "label": "设备 · 状态变化", "group": "设备与 App",
     "trigger": {"topic": "device.state"}},
    {"id": "device_report", "label": "设备 · 数据上报", "group": "设备与 App",
     "trigger": {"topic": "device.report"}},
    {"id": "any", "label": "任意事件", "group": "设备与 App",
     "trigger": {"topic": "*"}},
]

# 动作参数 schema，前端据此动态生成表单（type 支持 int/str/select/bool/wave）
ACTION_CATALOG: list[dict[str, Any]] = [
    {"type": "fire_press", "label": "一键开火 · 按下",
     "group": "一键开火", "params": []},
    {"type": "fire_release", "label": "一键开火 · 松开恢复",
     "group": "一键开火", "params": []},
    {"type": "set_strength", "label": "设置强度", "group": "强度控制",
     "params": [
         {"key": "channel", "label": "通道", "type": "select",
          "options": ["A", "B"], "default": "A"},
         {"key": "value", "label": "强度 0-200", "type": "int", "default": 30}]},
    {"type": "add_strength", "label": "增减强度（相对）", "group": "强度控制",
     "params": [
         {"key": "channel", "label": "通道", "type": "select",
          "options": ["A", "B"], "default": "A"},
         {"key": "delta", "label": "变化量（可负）", "type": "int", "default": 5}]},
    {"type": "play_waveform", "label": "播放波形", "group": "波形播放",
     "params": [
         {"key": "key", "label": "波形", "type": "wave", "default": "breath"},
         {"key": "channel", "label": "通道", "type": "select",
          "options": ["A", "B"], "default": "A"},
         {"key": "loop", "label": "循环播放", "type": "bool", "default": False}]},
    {"type": "clear", "label": "清空通道波形", "group": "波形播放",
     "params": [{"key": "channel", "label": "通道", "type": "select",
                 "options": ["A", "B"], "default": "A"}]},
    {"type": "stop", "label": "全部停止", "group": "停止与安全", "params": []},
    {"type": "estop", "label": "急停（强度归零）", "group": "停止与安全", "params": []},
]

# 玩法模板：一次可添加多条规则，对齐官方安卓 App 的「场景」玩法
RULE_TEMPLATES: list[dict[str, Any]] = [
    {"id": "paw_fire", "name": "爪印按住开火 · 松开恢复", "group": "官方推荐",
     "desc": "按住爪印按钮持续输出一键开火，松开自动恢复原来的强度与波形",
     "rules": [
         {"name": "爪印按下 → 开火", "cooldown": 0.4,
          "trigger": TRIGGER_CATALOG[0]["trigger"], "action": {"type": "fire_press"}},
         {"name": "爪印松开 → 恢复", "cooldown": 0.4,
          "trigger": TRIGGER_CATALOG[1]["trigger"], "action": {"type": "fire_release"}}]},
    {"id": "opossum_wave", "name": "负鼠 A 键 → 播放波形", "group": "配件玩法",
     "desc": "按下负鼠 A 键时在 A 通道播放呼吸波形",
     "rules": [
         {"name": "负鼠 A 键 → 呼吸波形", "cooldown": 1.0,
          "trigger": TRIGGER_CATALOG[4]["trigger"],
          "action": {"type": "play_waveform", "key": "breath",
                     "channel": "A", "loop": False}}]},
    {"id": "civet_breath", "name": "灵猫吹气 → 渐强", "group": "配件玩法",
     "desc": "气压超过 30kPa 时给 A 通道小幅加 5，冷却 3 秒防止连发",
     "rules": [
         {"name": "灵猫气压 >30 → A 加 5", "cooldown": 3.0,
          "trigger": TRIGGER_CATALOG[6]["trigger"],
          "action": {"type": "add_strength", "channel": "A", "delta": 5}}]},
    {"id": "game_hit", "name": "游戏受击 → 强度脉冲", "group": "游戏联动",
     "desc": "游戏里受击时把 A 通道设到 25，可与 game_link 插件配合",
     "rules": [
         {"name": "受击 → A 设 25", "cooldown": 1.0,
          "trigger": TRIGGER_CATALOG[8]["trigger"],
          "action": {"type": "set_strength", "channel": "A", "value": 25}}]},
    {"id": "safe_stop", "name": "设备断开 → 自动急停", "group": "安全兜底",
     "desc": "设备状态变化触发急停，适合无人看护时做安全兜底（请按需启用）",
     "rules": [
         {"name": "状态变化 → 急停", "cooldown": 5.0, "enabled": False,
          "trigger": TRIGGER_CATALOG[11]["trigger"], "action": {"type": "estop"}}]},
]

CONDITION_OPS: list[dict[str, Any]] = [
    {"op": "", "label": "无条件（匹配即触发）"},
    {"op": "eq", "label": "等于"}, {"op": "ne", "label": "不等于"},
    {"op": "gt", "label": "大于"}, {"op": "lt", "label": "小于"},
    {"op": "contains", "label": "包含"},
    {"op": "truthy", "label": "为真 / 已按下"},
    {"op": "falsy", "label": "为假 / 已松开"},
]

DEFAULT_SYNC = {"strength": False, "strength_mode": "same",
                "wave": False, "wave_mode": "same"}
DEFAULT_FIRE = {"channel": "A", "target": "strength", "value": 30,
                "waveform": "breath", "loop": True, "max_hold": 30.0}


def _default_rules() -> list[dict[str, Any]]:
    return [
        {"id": "paw_press", "name": "爪印按下 → 一键开火", "enabled": True,
         "cooldown": 0.4,
         "trigger": {"topic": "sensor.event",
                     "match": {"device": "ble_pawprints", "event": "telemetry"},
                     "when": {"field": "pressed", "op": "truthy"}},
         "action": {"type": "fire_press"}},
        {"id": "paw_release", "name": "爪印松开 → 恢复", "enabled": True,
         "cooldown": 0.4,
         "trigger": {"topic": "sensor.event",
                     "match": {"device": "ble_pawprints", "event": "telemetry"},
                     "when": {"field": "pressed", "op": "falsy"}},
         "action": {"type": "fire_release"}},
        {"id": "opossum_a", "name": "负鼠 A 键 → 播放呼吸波形", "enabled": True,
         "cooldown": 1.0,
         "trigger": {"topic": "sensor.event",
                     "match": {"device": "ble_opossum", "event": "buttons"},
                     "when": {"field": "pressed", "op": "contains", "value": "A"}},
         "action": {"type": "play_waveform", "key": "breath", "channel": "A",
                    "loop": False}},
        {"id": "civet_pressure", "name": "灵猫气压 >30kPa → A 加 5", "enabled": False,
         "cooldown": 3.0,
         "trigger": {"topic": "sensor.event",
                     "match": {"device": "ble_civet", "event": "pressure"},
                     "when": {"field": "kpa", "op": "gt", "value": 30}},
         "action": {"type": "add_strength", "channel": "A", "delta": 5}},
    ]


class AutomationManager:
    def __init__(self, controller: Any, bus: Any, config: Any) -> None:
        self.controller = controller
        self.bus = bus
        self.config = config
        self.sync: dict[str, Any] = dict(DEFAULT_SYNC)
        self.fire: dict[str, Any] = dict(DEFAULT_FIRE)
        self.rules: list[dict[str, Any]] = _default_rules()
        self.holding = False
        self._snapshot: dict[str, Any] | None = None
        self._hold_until = 0.0
        self._last_fired: dict[str, float] = {}
        self._unsubscribe = None
        self._watchdog: asyncio.Task | None = None
        self._load()

    # ---- 持久化 ---------------------------------------------------
    def _load(self) -> None:
        try:
            data = json.loads(STATE_PATH.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        if isinstance(data.get("sync"), dict):
            self.sync = {**DEFAULT_SYNC, **data["sync"]}
        if isinstance(data.get("fire"), dict):
            self.fire = {**DEFAULT_FIRE, **data["fire"]}
        if isinstance(data.get("rules"), list):
            self.rules = data["rules"]

    def save(self) -> None:
        USERDATA.mkdir(parents=True, exist_ok=True)
        STATE_PATH.write_text(json.dumps(
            {"sync": self.sync, "fire": self.fire, "rules": self.rules},
            ensure_ascii=False, indent=2), encoding="utf-8")

    async def start(self) -> None:
        self._unsubscribe = self.bus.subscribe("*", self._on_event)
        self._watchdog = asyncio.create_task(self._watch_loop())

    async def stop(self) -> None:
        if self._unsubscribe:
            self._unsubscribe()
            self._unsubscribe = None
        if self._watchdog:
            self._watchdog.cancel()
            self._watchdog = None
        await self.fire_release(force=True)
        self.save()

    # ---- 配置 -----------------------------------------------------
    def as_dict(self) -> dict[str, Any]:
        return {"sync": dict(self.sync), "fire": dict(self.fire),
                "holding": self.holding, "rules": [dict(r) for r in self.rules],
                "trigger_presets": TRIGGER_PRESETS, "action_types": ACTION_TYPES,
                "trigger_catalog": TRIGGER_CATALOG,
                "action_catalog": ACTION_CATALOG,
                "templates": RULE_TEMPLATES,
                "condition_ops": CONDITION_OPS,
                "state_path": str(STATE_PATH)}

    def set_sync(self, patch: dict[str, Any]) -> dict[str, Any]:
        for key in DEFAULT_SYNC:
            if key in patch:
                self.sync[key] = bool(patch[key]) if key in ("strength", "wave") \
                    else str(patch[key])
        self.save()
        return dict(self.sync)

    def set_fire(self, patch: dict[str, Any]) -> dict[str, Any]:
        for key in DEFAULT_FIRE:
            if key not in patch:
                continue
            value = patch[key]
            if key in ("value",):
                value = max(0, min(200, int(value)))
            elif key == "max_hold":
                value = max(1.0, min(300.0, float(value)))
            elif key in ("loop",):
                value = bool(value)
            else:
                value = str(value)
            self.fire[key] = value
        if self.fire.get("channel") not in ("A", "B", "AB"):
            self.fire["channel"] = "A"
        if self.fire.get("target") not in ("strength", "waveform"):
            self.fire["target"] = "strength"
        self.save()
        return dict(self.fire)

    # ---- 规则 -----------------------------------------------------
    def list_rules(self) -> list[dict[str, Any]]:
        return [dict(r) for r in self.rules]

    def add_rule(self, payload: dict[str, Any]) -> dict[str, Any]:
        rule = {
            "id": uuid.uuid4().hex[:8],
            "name": str(payload.get("name") or "新联动规则")[:40],
            "enabled": bool(payload.get("enabled", True)),
            "cooldown": max(0.0, min(60.0, float(payload.get("cooldown", 0.5)))),
            "trigger": payload.get("trigger") or {"topic": "sensor.event"},
            "action": payload.get("action") or {"type": "stop"},
        }
        self.rules.append(rule)
        self.save()
        return rule

    def update_rule(self, rule_id: str, patch: dict[str, Any]) -> dict[str, Any] | None:
        for rule in self.rules:
            if rule["id"] != rule_id:
                continue
            for key in ("name", "enabled", "cooldown", "trigger", "action"):
                if key in patch:
                    rule[key] = patch[key]
            self.save()
            return rule
        return None

    def delete_rule(self, rule_id: str) -> bool:
        before = len(self.rules)
        self.rules = [r for r in self.rules if r["id"] != rule_id]
        if len(self.rules) != before:
            self.save()
            return True
        return False

    def apply_template(self, template_id: str) -> list[dict[str, Any]]:
        """一键套用官方 App 风格的玩法模板（可一次加入多条规则）。"""
        tpl = next((t for t in RULE_TEMPLATES if t["id"] == template_id), None)
        if not tpl:
            raise KeyError(template_id)
        return [self.add_rule(dict(spec)) for spec in tpl["rules"]]

    @staticmethod
    def _match(rule: dict[str, Any], event: dict[str, Any]) -> bool:
        if not rule.get("enabled", True):
            return False
        trigger = rule.get("trigger") or {}
        pattern = str(trigger.get("topic") or "*")
        topic = str(event.get("topic") or "")
        if pattern != "*" and pattern != topic and not (
                pattern.endswith("*") and topic.startswith(pattern[:-1])):
            return False
        data = event.get("data") or {}
        for key, expected in (trigger.get("match") or {}).items():
            if data.get(key) != expected:
                return False
        when = trigger.get("when")
        if when:
            actual = data.get(when.get("field", ""))
            op, expected = when.get("op", "eq"), when.get("value")
            try:
                if op == "eq" and actual != expected:
                    return False
                if op == "ne" and actual == expected:
                    return False
                if op == "gt" and not (float(actual) > float(expected)):
                    return False
                if op == "lt" and not (float(actual) < float(expected)):
                    return False
                if op == "contains" and expected not in (actual or []):
                    return False
                if op == "truthy" and not actual:
                    return False
                if op == "falsy" and actual:
                    return False
            except (TypeError, ValueError):
                return False
        return True

    async def _on_event(self, event: dict[str, Any]) -> None:
        now = time.monotonic()
        for rule in list(self.rules):
            if not self._match(rule, event):
                continue
            if now - self._last_fired.get(rule["id"], 0) < float(rule.get("cooldown", 0.5)):
                continue
            self._last_fired[rule["id"]] = now
            try:
                await self._run_action(rule["action"] or {})
                await self.bus.emit("link.fired",
                                    {"id": rule["id"], "name": rule["name"],
                                     "topic": event.get("topic")}, source="automation")
            except Exception as exc:
                await self.bus.emit("link.error",
                                    {"id": rule["id"], "error": str(exc)}, source="automation")

    async def _run_action(self, action: dict[str, Any]) -> None:
        c = self.controller
        kind = action.get("type")
        device_id = action.get("device_id") or None
        channel = str(action.get("channel") or "A").upper()
        if kind == "fire_press":
            await self.fire_press()
        elif kind == "fire_release":
            await self.fire_release()
        elif kind == "set_strength":
            await c.set_strength(channel, int(action.get("value", 0)), device_id=device_id)
        elif kind == "add_strength":
            await c.add_strength(channel, int(action.get("delta", 1)), device_id=device_id)
        elif kind == "play_waveform":
            await c.play_waveform(str(action.get("key") or "breath"), channel,
                                  bool(action.get("loop", False)), device_id=device_id)
        elif kind == "clear":
            await c.clear_pulse(channel, device_id=device_id)
        elif kind == "stop":
            await c.stop_all(device_id=device_id)
        elif kind == "estop":
            await c.emergency_stop(True)

    async def simulate(self, topic: str, data: dict[str, Any]) -> dict[str, Any]:
        """手动注入一个事件，用于无硬件时验证联动规则。"""
        await self.bus.emit(topic, dict(data), source="simulator")
        return {"ok": True, "topic": topic}

    # ---- 一键开火 -------------------------------------------------
    def _take_snapshot(self) -> dict[str, Any]:
        st = self.controller.status()
        return {
            "a": {k: (st.get("a") or {}).get(k) for k in ("strength", "playing")},
            "b": {k: (st.get("b") or {}).get(k) for k in ("strength", "playing")},
            "program": dict(self.controller.program.as_dict()),
            "waves": dict(getattr(self.controller, "current_wave", {})),
        }

    async def fire_press(self) -> dict[str, Any]:
        if self.holding:
            await self.fire_release()
        if self.controller.safety.estop:
            return {"ok": False, "error": "急停已触发，无法开火"}
        self._snapshot = self._take_snapshot()
        cfg = self.fire
        channels = ["A", "B"] if cfg["channel"] == "AB" else [cfg["channel"]]
        try:
            for ch in channels:
                if cfg["target"] == "waveform":
                    await self.controller.play_waveform(
                        cfg["waveform"], ch, bool(cfg["loop"]), sync=False)
                else:
                    await self.controller.set_strength(
                        ch, int(cfg["value"]), sync=False)
        except Exception as exc:
            self._snapshot = None
            return {"ok": False, "error": str(exc)}
        self.holding = True
        self._hold_until = time.monotonic() + float(cfg["max_hold"])
        await self.bus.emit("fire.pressed", {"config": dict(cfg)}, source="automation")
        return {"ok": True, "holding": True, "config": dict(cfg)}

    async def fire_release(self, force: bool = False) -> dict[str, Any]:
        self._hold_until = 0.0
        if not self.holding:
            return {"ok": True, "holding": False, "restored": False}
        self.holding = False
        snap = self._snapshot or {}
        self._snapshot = None
        if self.controller.safety.estop and not force:
            await self.bus.emit("fire.released", {"restored": False}, source="automation")
            return {"ok": True, "holding": False, "restored": False}
        c = self.controller
        waves = snap.get("waves") or {}
        try:
            for ch in ("A", "B"):
                previous = waves.get(ch)
                if previous and (snap.get(ch.lower(), {}) or {}).get("playing"):
                    await c.play_waveform(previous["key"], ch,
                                          bool(previous.get("loop")), sync=False)
                else:
                    await c.clear_pulse(ch, sync=False)
                strength = int((snap.get(ch.lower(), {}) or {}).get("strength") or 0)
                await c.set_strength(ch, strength, sync=False)
            program = snap.get("program") or {}
            if program.get("running") and program.get("mode"):
                await c.start_program(program["mode"], program.get("params") or {})
        except Exception as exc:
            await self.bus.emit("link.error", {"id": "fire_restore",
                                               "error": str(exc)}, source="automation")
        await self.bus.emit("fire.released", {"restored": True}, source="automation")
        return {"ok": True, "holding": False, "restored": True}

    async def _watch_loop(self) -> None:
        """页面崩溃 / 断网时自动松开，避免强度永久保持。"""
        try:
            while True:
                await asyncio.sleep(0.5)
                if self.holding and self._hold_until and time.monotonic() > self._hold_until:
                    await self.fire_release()
                    await self.bus.emit("fire.timeout", {}, source="automation")
        except asyncio.CancelledError:
            pass
