"""内置插件：传感器联动。

把爪印按钮、灵猫气压、负鼠按键、App 反馈按钮等输入事件，
映射成主机的强度 / 波形动作，让「所有协议」真正串起来用。
"""

from __future__ import annotations

from typing import Any

from dglab_studio.plugins.base import Plugin, PluginManifest

DEFAULT_RULES = [
    {"topic": "sensor.ble_pawprints.trigger", "action": "waveform",
     "waveform": "tap", "channel": "A", "label": "爪印触发 → 敲击波形"},
    {"topic": "sensor.ble_civet.pressure", "action": "pressure",
     "channel": "A", "max_kpa": 20, "max_strength": 40,
     "label": "灵猫气压 → A 通道强度"},
    {"topic": "sensor.opossum.buttons", "action": "add",
     "channel": "A", "delta": 5, "label": "负鼠按键 → A +5"},
    {"topic": "sensor.app.feedback", "action": "waveform",
     "waveform": "breath", "channel": "B", "label": "App 反馈 → 呼吸波形"},
    {"topic": "sensor.app.action", "action": "add",
     "channel": "B", "delta": 3, "label": "App 自定义动作 → B +3"},
]


class SensorBridgePlugin(Plugin):
    manifest = PluginManifest(
        id="sensor_bridge",
        name="传感器联动",
        version="1.0.0",
        description="把爪印 / 灵猫 / 负鼠 / App 反馈事件联动到主机",
        author="dglab-studio",
        permissions=["device.control", "waveform.play", "events.subscribe"],
        config_schema={"rules": {"type": "array", "description": "事件 → 动作规则"}},
    )

    async def on_enable(self) -> None:
        self.settings.setdefault("rules", DEFAULT_RULES)
        self.record("传感器联动已启用")

    def commands(self) -> dict[str, Any]:
        return {"rules": lambda _: self.settings.get("rules", []),
                "set_rules": self.set_rules,
                "test": self.test_rule}

    async def set_rules(self, payload: dict[str, Any]) -> dict[str, Any]:
        rules = payload.get("rules")
        if isinstance(rules, list):
            self.settings["rules"] = rules
            self.record("规则已更新")
        return {"rules": self.settings["rules"]}

    async def test_rule(self, payload: dict[str, Any]) -> dict[str, Any]:
        rule = payload.get("rule") or (self.settings.get("rules") or [{}])[0]
        return await self.apply(rule, {"value": 10, "kpa": 10, "event_id": 1})

    async def on_event(self, event: dict[str, Any]) -> None:
        topic = event.get("topic", "")
        for rule in self.settings.get("rules", []):
            if rule.get("topic") == topic or rule.get("topic") == "*":
                await self.apply(rule, event.get("data", {}))

    async def apply(self, rule: dict[str, Any], data: dict[str, Any]) -> dict[str, Any]:
        action = rule.get("action", "")
        channel = str(rule.get("channel", "A"))
        detail = ""
        try:
            if action == "waveform":
                await self.ctx.play(str(rule.get("waveform", "tap")), channel)
                detail = f"播放 {rule.get('waveform')}"
            elif action == "add":
                await self.ctx.controller.add_strength(channel, int(rule.get("delta", 5)))
                detail = f"{channel} {int(rule.get('delta', 5)):+d}"
            elif action == "set":
                await self.ctx.set_strength(channel, int(rule.get("value", 0)))
                detail = f"{channel}={rule.get('value')}"
            elif action == "pressure":
                kpa = float(data.get("kpa", 0) or 0)
                max_kpa = float(rule.get("max_kpa", 20) or 20)
                value = int(max(0, min(1, kpa / max_kpa)) * int(rule.get("max_strength", 40)))
                await self.ctx.set_strength(channel, value)
                detail = f"{kpa}kPa → {channel}={value}"
            else:
                return {"ignored": True}
        except Exception as exc:
            self.record(f"规则执行失败: {exc}")
            return {"error": str(exc)}
        self.record(f"{rule.get('label', action)} · {detail}")
        return {"ok": True, "detail": detail}

    def panel_html(self) -> str:
        rows = "".join(
            f"<li><code>{r.get('topic')}</code> → {r.get('label', r.get('action'))}</li>"
            for r in self.settings.get("rules", [])
        )
        return (f'<div class="plugin-panel"><p><b>当前联动规则</b></p>'
                f'<ul>{rows}</ul>'
                '<p>连接爪印 / 灵猫 / 负鼠等输入型设备后，事件会自动触发上面的动作。</p>'
                '</div>')
