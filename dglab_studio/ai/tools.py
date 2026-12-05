"""MCP 风格 AI 工具集。

参考 iflow-mcp/0xnullai-dg-mcp 的 10 个工具设计（scan / connect /
set_strength / add_strength / set_strength_limit / send_wave /
design_wave / stop_wave / get_status / disconnect），并扩展到
本软件的传输方式、波形库、程序模式与急停。

所有控制类工具都会经过 SafetyGuard，且 AI 有独立更保守的强度上限；
``ai.allow_control = false`` 时工具只返回计划，不真的下发。
"""

from __future__ import annotations

import json
from typing import Any, Awaitable, Callable

from ..core.waveform import from_steps
from ..protocols.base import TransportError

ToolHandler = Callable[[dict[str, Any]], Awaitable[Any]]


def _schema(properties: dict[str, Any], required: list[str] | None = None) -> dict[str, Any]:
    return {"type": "object", "properties": properties, "required": required or []}


STRENGTH = {"type": "integer", "minimum": 0, "maximum": 200,
            "description": "强度 0..200"}
CHANNEL = {"type": "string", "enum": ["A", "B"], "description": "通道 A 或 B"}


class AITools:
    def __init__(self, controller: Any, bus: Any, config: Any) -> None:
        self.controller = controller
        self.bus = bus
        self.config = config
        self._handlers = self._build()

    def _build(self) -> dict[str, tuple[dict[str, Any], ToolHandler]]:
        return {
            "get_status": ({
                "name": "get_status",
                "description": "查询当前连接状态、AB 通道强度、安全上限与中继信息",
                "inputSchema": _schema({}),
            }, self.get_status),
            "list_transports": ({
                "name": "list_transports",
                "description": "列出全部可用协议（蓝牙 V3/V2、配件、SOCKET V4/V3、模拟）",
                "inputSchema": _schema({}),
            }, self.list_transports),
            "scan": ({
                "name": "scan",
                "description": "扫描附近的蓝牙设备（仅 BLE 传输方式可用）",
                "inputSchema": _schema({"timeout": {"type": "number", "default": 5}}),
            }, self.scan),
            "connect": ({
                "name": "connect",
                "description": "切换/连接一种传输方式，如 socket_v4、ble_v3、mock",
                "inputSchema": _schema({
                    "transport": {"type": "string"},
                    "address": {"type": "string"},
                }, ["transport"]),
            }, self.connect),
            "disconnect": ({
                "name": "disconnect", "description": "断开当前设备",
                "inputSchema": _schema({}),
            }, self.disconnect),
            "set_strength": ({
                "name": "set_strength",
                "description": "把指定通道强度设为绝对值（受安全上限与 AI 上限约束）",
                "inputSchema": _schema({"channel": CHANNEL, "value": STRENGTH},
                                       ["channel", "value"]),
            }, self.set_strength),
            "add_strength": ({
                "name": "add_strength",
                "description": "相对增减通道强度，正数增加、负数减少",
                "inputSchema": _schema({
                    "channel": CHANNEL,
                    "delta": {"type": "integer", "minimum": -200, "maximum": 200},
                }, ["channel", "delta"]),
            }, self.add_strength),
            "set_strength_limit": ({
                "name": "set_strength_limit",
                "description": "设置设备强度软上限（BLE V3 支持，断电保存）",
                "inputSchema": _schema({"a": STRENGTH, "b": STRENGTH}, ["a", "b"]),
            }, self.set_strength_limit),
            "list_waveforms": ({
                "name": "list_waveforms", "description": "列出所有内置与用户波形",
                "inputSchema": _schema({}),
            }, self.list_waveforms),
            "send_wave": ({
                "name": "send_wave",
                "description": "播放预设波形；也可用 frequency/intensity/frames 自定义",
                "inputSchema": _schema({
                    "channel": CHANNEL,
                    "preset": {"type": "string", "description": "波形名，如 breath / tide / tap"},
                    "frequency": {"type": "integer", "minimum": 10, "maximum": 1000},
                    "intensity": {"type": "integer", "minimum": 0, "maximum": 100},
                    "frames": {"type": "integer", "minimum": 1, "maximum": 100},
                    "loop": {"type": "boolean", "default": False},
                }, ["channel"]),
            }, self.send_wave),
            "design_wave": ({
                "name": "design_wave",
                "description": "用多步 (freq, intensity, repeat) 设计波形并播放",
                "inputSchema": _schema({
                    "channel": CHANNEL,
                    "name": {"type": "string"},
                    "steps": {"type": "array", "items": {
                        "type": "object",
                        "properties": {"freq": {"type": "number"},
                                       "intensity": {"type": "number"},
                                       "repeat": {"type": "integer"}},
                    }},
                    "loop": {"type": "boolean", "default": False},
                }, ["channel", "steps"]),
            }, self.design_wave),
            "stop_wave": ({
                "name": "stop_wave",
                "description": "停止波形；省略通道则停止全部并清零强度",
                "inputSchema": _schema({"channel": CHANNEL}),
            }, self.stop_wave),
            "start_program": ({
                "name": "start_program",
                "description": "启动程序化控制（ramp / breathe / random / pulse_train / plateau）",
                "inputSchema": _schema({
                    "mode": {"type": "string", "enum": ["ramp", "breathe", "random",
                                                       "pulse_train", "plateau"]},
                    "params": {"type": "object"},
                }, ["mode"]),
            }, self.start_program),
            "stop_program": ({
                "name": "stop_program", "description": "停止程序化控制",
                "inputSchema": _schema({}),
            }, self.stop_program),
            "emergency_stop": ({
                "name": "emergency_stop",
                "description": "急停：立即清零强度、清空全部波形任务",
                "inputSchema": _schema({"release": {"type": "boolean", "default": False}}),
            }, self.emergency_stop),
        }

    def list_tools(self) -> list[dict[str, Any]]:
        return [spec for spec, _ in self._handlers.values()]

    async def call(self, name: str, arguments: dict[str, Any] | None = None) -> dict[str, Any]:
        entry = self._handlers.get(name)
        if not entry:
            return self._error(f"未知工具: {name}")
        args = arguments or {}
        try:
            result = await entry[1](args)
            text = json.dumps(result, ensure_ascii=False, default=str)
            await self.bus.emit("ai.tool", {"tool": name, "args": args, "ok": True},
                                source="ai")
            return {"content": [{"type": "text", "text": text}], "isError": False}
        except (TransportError, ValueError, KeyError, RuntimeError) as exc:
            await self.bus.emit("ai.tool", {"tool": name, "error": str(exc)},
                                source="ai")
            return self._error(str(exc))
        except Exception as exc:  # pragma: no cover
            return self._error(f"工具执行异常: {exc}")

    @staticmethod
    def _error(message: str) -> dict[str, Any]:
        return {"content": [{"type": "text", "text": f"错误: {message}"}],
                "isError": True}

    def _can_control(self) -> bool:
        return bool(self.config.data.ai.allow_control)

    # ---- 工具实现 -------------------------------------------------
    async def get_status(self, _: dict[str, Any]) -> Any:
        return self.controller.status()

    async def list_transports(self, _: dict[str, Any]) -> Any:
        return self.controller.catalog()

    async def scan(self, args: dict[str, Any]) -> Any:
        return await self.controller.scan(float(args.get("timeout", 5)))

    async def connect(self, args: dict[str, Any]) -> Any:
        if not self._can_control():
            return {"planned": True, "transport": args["transport"]}
        return await self.controller.connect(args["transport"],
                                             address=args.get("address", ""))

    async def disconnect(self, _: dict[str, Any]) -> Any:
        await self.controller.disconnect()
        return {"disconnected": True}

    async def set_strength(self, args: dict[str, Any]) -> Any:
        ch, value = args["channel"], int(args["value"])
        value = self.controller.safety.ai_check(ch, value)
        if not self._can_control():
            return {"planned": True, "channel": ch, "value": value}
        await self.controller.set_strength(ch, value)
        return {"channel": ch, "value": value}

    async def add_strength(self, args: dict[str, Any]) -> Any:
        ch, delta = args["channel"], int(args["delta"])
        if not self._can_control():
            return {"planned": True, "channel": ch, "delta": delta}
        await self.controller.add_strength(ch, delta)
        return {"channel": ch, "delta": delta}

    async def set_strength_limit(self, args: dict[str, Any]) -> Any:
        if not self._can_control():
            return {"planned": True, **args}
        await self.controller.set_soft_limit(int(args["a"]), int(args["b"]))
        return {"a": args["a"], "b": args["b"]}

    async def list_waveforms(self, _: dict[str, Any]) -> Any:
        return self.controller.waveform_list()

    async def send_wave(self, args: dict[str, Any]) -> Any:
        ch = args["channel"]
        preset = args.get("preset")
        if preset:
            key = str(preset)
        else:
            freq = int(args.get("frequency", 10))
            intensity = int(args.get("intensity", 50))
            count = int(args.get("frames", 10))
            wf = from_steps([{"freq": freq, "intensity": intensity,
                              "repeat": count}], name="AI 自定义波形")
            key = self.controller.waves.save(wf, "ai_custom")
        loop = bool(args.get("loop", False))
        if not self._can_control():
            return {"planned": True, "channel": ch, "waveform": key, "loop": loop}
        await self.controller.play_waveform(key, ch, loop)
        return {"channel": ch, "waveform": key, "loop": loop}

    async def design_wave(self, args: dict[str, Any]) -> Any:
        steps = args["steps"]
        wf = from_steps(steps, name=str(args.get("name") or "AI 设计波形"))
        key = self.controller.waves.save(wf)
        loop = bool(args.get("loop", False))
        if not self._can_control():
            return {"planned": True, "key": key, "frames": len(wf.frames)}
        await self.controller.play_waveform(key, args["channel"], loop)
        return {"key": key, "frames": len(wf.frames), "channel": args["channel"]}

    async def stop_wave(self, args: dict[str, Any]) -> Any:
        if not self._can_control():
            return {"planned": True}
        ch = args.get("channel")
        if ch:
            await self.controller.clear_pulse(ch)
            return {"channel": ch, "cleared": True}
        await self.controller.stop_all()
        return {"stopped": True}

    async def start_program(self, args: dict[str, Any]) -> Any:
        if not self._can_control():
            return {"planned": True, "mode": args["mode"]}
        await self.controller.start_program(args["mode"], args.get("params") or {})
        return {"mode": args["mode"], "running": True}

    async def stop_program(self, _: dict[str, Any]) -> Any:
        await self.controller.stop_program()
        return {"running": False}

    async def emergency_stop(self, args: dict[str, Any]) -> Any:
        await self.controller.emergency_stop(not bool(args.get("release", False)))
        return {"estop": not bool(args.get("release", False))}
