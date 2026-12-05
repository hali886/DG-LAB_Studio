"""内置插件：游戏联动。

游戏 / 外部程序通过两种方式把事件送进来：
  1) HTTP POST /api/plugins/game_link/command/event  {"type":"damage","amount":30}
  2) 往 userdata/game_events.jsonl 追加一行同样的 JSON（插件每 2 秒读取）
事件按可配置映射转换成强度变化或波形播放，全部经过 SafetyGuard。
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from dglab_studio.plugins.base import Plugin, PluginManifest
from dglab_studio.config import USERDATA

DEFAULT_MAPPING = {
    "damage": {"channel": "A", "base": 8, "scale": 0.6, "waveform": ""},
    "heal": {"channel": "A", "delta": -8},
    "death": {"channel": "A", "waveform": "pulse_high", "strength": 25},
    "combo": {"channel": "B", "base": 5, "scale": 1.0, "waveform": "tap"},
}
EVENT_FILE = USERDATA / "game_events.jsonl"


class GameLinkPlugin(Plugin):
    manifest = PluginManifest(
        id="game_link",
        name="游戏联动",
        version="1.0.0",
        description="把游戏事件（受击/治疗/连击等）映射为强度与波形",
        author="dglab-studio",
        permissions=["device.control", "waveform.play"],
        config_schema={
            "mapping": {"type": "object", "description": "事件类型 → 动作映射"},
            "watch_file": {"type": "boolean", "default": True,
                           "description": "是否监听 userdata/game_events.jsonl"},
        },
    )
    tick_interval = 2.0

    async def on_enable(self) -> None:
        self.settings.setdefault("mapping", DEFAULT_MAPPING)
        self.settings.setdefault("watch_file", True)
        self._offset = 0
        self.record("游戏联动已启用")
        await self.ctx.emit("plugin.game_link.ready", {})

    async def on_event(self, event: dict[str, Any]) -> None:
        if event.get("topic") == "game.event":
            await self.handle_event(event.get("data", {}))

    def commands(self) -> dict[str, Any]:
        return {
            "event": self.handle_event,
            "recent": lambda _: self.public_state()["recent"],
            "set_mapping": self.set_mapping,
        }

    async def set_mapping(self, payload: dict[str, Any]) -> dict[str, Any]:
        mapping = payload.get("mapping")
        if isinstance(mapping, dict):
            self.settings["mapping"] = mapping
            self.record("映射表已更新")
        return {"mapping": self.settings["mapping"]}

    async def handle_event(self, payload: dict[str, Any]) -> dict[str, Any]:
        etype = str(payload.get("type", "damage"))
        amount = float(payload.get("amount", payload.get("value", 10)) or 10)
        rule = self.settings.get("mapping", {}).get(etype)
        if not rule:
            self.record(f"忽略未映射事件: {etype}")
            return {"ignored": True, "type": etype}

        channel = str(rule.get("channel", "A"))
        actions: list[str] = []
        if "delta" in rule:
            await self.ctx.controller.add_strength(channel, int(rule["delta"]))
            actions.append(f"{channel} {rule['delta']:+d}")
        else:
            base = float(rule.get("base", 0))
            scale = float(rule.get("scale", 1))
            value = int(max(0, min(200, base + amount * scale)))
            await self.ctx.set_strength(channel, value)
            actions.append(f"{channel}={value}")
        waveform = rule.get("waveform")
        if waveform:
            await self.ctx.play(str(waveform), channel)
            actions.append(f"波形 {waveform}")
        if "strength" in rule:
            await self.ctx.set_strength(channel, int(rule["strength"]))
            actions.append(f"{channel}={rule['strength']}")
        self.record(f"{etype}({amount:g}) → {', '.join(actions)}")
        await self.ctx.emit("plugin.game_link.event",
                            {"type": etype, "amount": amount, "actions": actions})
        return {"ok": True, "type": etype, "actions": actions}

    async def tick(self) -> None:
        if not self.settings.get("watch_file", True) or not EVENT_FILE.exists():
            return
        try:
            lines = EVENT_FILE.read_text(encoding="utf-8").splitlines()
        except OSError:
            return
        new_lines = lines[self._offset:]
        self._offset = len(lines)
        for line in new_lines[-20:]:
            line = line.strip()
            if not line:
                continue
            try:
                await self.handle_event(json.loads(line))
            except (json.JSONDecodeError, ValueError):
                self.record(f"忽略无效事件行: {line[:60]}")

    def panel_html(self) -> str:
        return (
            '<div class="plugin-panel">'
            '<p><b>接入方式</b>：游戏里发一个 HTTP POST 即可：</p>'
            '<pre>POST /api/plugins/game_link/command/event\n'
            '{"type":"damage","amount":30}</pre>'
            '<p>也可以往 <code>userdata/game_events.jsonl</code> 每行追加一条 JSON。</p>'
            '<p>内置事件类型：<code>damage</code> / <code>heal</code> / '
            '<code>death</code> / <code>combo</code>，映射表可在插件设置里改。</p>'
            '</div>'
        )
