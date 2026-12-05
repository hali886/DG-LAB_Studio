"""统一控制器门面。

界面 / API / 插件 / AI 只调用这里，不直接接触具体传输方式。
切换协议时只需 ``connect(key)``，其余逻辑不变。
"""

from __future__ import annotations

import asyncio
from typing import Any

from ..models import ControlMode, DeviceStatus, TransportState
from ..protocols.base import Transport, TransportRegistry, TransportError
from .safety import SafetyGuard
from .scheduler import ProgramRunner
from .waveform import WaveLibrary, Waveform, parse_waveform_text


class DeviceController:
    def __init__(self, bus: Any, config: Any, safety: SafetyGuard,
                 registry: TransportRegistry, relay: Any = None) -> None:
        self.bus = bus
        self.config = config
        self.safety = safety
        self.registry = registry
        self.relay = relay
        self.transport: Transport | None = None
        self.waves = WaveLibrary()
        self.program = ProgramRunner(self, bus)
        self.mode = ControlMode.MANUAL
        self._lock = asyncio.Lock()

    # ---- 连接管理 -------------------------------------------------
    async def connect(self, key: str, **kwargs: Any) -> dict[str, Any]:
        async with self._lock:
            if self.transport:
                await self.transport.disconnect()
            self.transport = self.registry.create(key, self.bus, self.safety, self.config)
            await self.transport.connect(**kwargs)
            self.safety.begin_session()
            self.mode = ControlMode.MANUAL
            await self.bus.emit("device.transport", {"key": key}, source="controller")
            return self.status()

    async def disconnect(self) -> None:
        await self.program.stop()
        if self.transport:
            await self.transport.disconnect()
        await self.bus.emit("device.transport", {"key": ""}, source="controller")

    def catalog(self) -> list[dict[str, Any]]:
        return self.registry.catalog(self.bus, self.safety, self.config)

    def pair_info(self) -> dict[str, Any]:
        if self.transport and hasattr(self.transport, "pair_info"):
            return self.transport.pair_info()
        return {"version": "", "target_id": "", "qrcode": "", "ws_url": "",
                "hint": "当前传输方式为直连，无需扫码"}

    def status(self) -> dict[str, Any]:
        base = self.transport.status.as_dict() if self.transport else DeviceStatus().as_dict()
        base.update({
            "mode": self.mode.value,
            "safety": self.safety.as_dict(),
            "program": self.program.as_dict(),
            "relay": self.relay.stats() if self.relay else {"running": False},
            "transport_key": self.transport.key if self.transport else "",
        })
        return base

    def _require(self) -> Transport:
        if not self.transport:
            raise TransportError("尚未连接设备，请先在「连接」页选择传输方式")
        return self.transport

    # ---- 控制 -----------------------------------------------------
    async def set_strength(self, channel: str, value: int) -> None:
        await self._require().set_strength(channel, value)
        await self.bus.emit("control.strength",
                            {"channel": channel, "value": value}, source="manual")

    async def add_strength(self, channel: str, delta: int) -> None:
        await self._require().add_strength(channel, delta)
        await self.bus.emit("control.strength",
                            {"channel": channel, "delta": delta}, source="manual")

    async def clear_pulse(self, channel: str) -> None:
        await self._require().clear_pulse(channel)

    async def play_waveform(self, key: str, channel: str = "A",
                            loop: bool = False, duration: float = 0.0) -> None:
        frames = self.waves.frames(key)
        await self._require().send_pulse(channel, frames, duration, loop)
        self.mode = ControlMode.WAVEFORM
        await self.bus.emit("control.waveform",
                            {"key": key, "channel": channel, "loop": loop},
                            source="manual")

    async def send_frames(self, frames: list[str], channel: str = "A",
                          loop: bool = False, duration: float = 0.0) -> None:
        await self._require().send_pulse(channel, frames, duration, loop)

    async def stop_all(self) -> None:
        await self.program.stop()
        if self.transport:
            await self.transport.stop_all()
        self.mode = ControlMode.MANUAL
        await self.bus.emit("control.stop", {}, source="controller")

    async def emergency_stop(self, engage: bool = True) -> None:
        if engage:
            self.safety.engage_estop()
            await self.program.stop()
            if self.transport:
                await self.transport.stop_all()
            if self.transport:
                self.transport.status.emergency_stop = True
                self.transport._publish_state()
            await self.bus.emit("safety.estop", {"engaged": True}, source="controller")
        else:
            self.safety.release_estop()
            if self.transport:
                self.transport.status.emergency_stop = False
                self.transport._publish_state()
            await self.bus.emit("safety.estop", {"engaged": False}, source="controller")

    # ---- 程序模式 -------------------------------------------------
    async def start_program(self, mode: str, params: dict[str, Any] | None = None) -> None:
        self._require()
        await self.program.start(mode, params)
        self.mode = ControlMode.PROGRAM

    async def stop_program(self) -> None:
        await self.program.stop()
        self.mode = ControlMode.MANUAL

    def set_mode(self, mode: str) -> None:
        try:
            self.mode = ControlMode(mode)
        except ValueError:
            self.mode = ControlMode.MANUAL

    # ---- 波形库 ---------------------------------------------------
    def waveform_list(self) -> list[dict[str, Any]]:
        return self.waves.list()

    def waveform_get(self, key: str) -> dict[str, Any] | None:
        wf = self.waves.get(key)
        return wf.to_dict() if wf else None

    def waveform_save(self, payload: dict[str, Any]) -> str:
        wf = Waveform.from_dict(payload) if "frames" in payload else None
        if wf is None:
            raise ValueError("需要 frames 字段")
        return self.waves.save(wf, payload.get("key"))

    def waveform_import(self, text: str, filename: str = "") -> dict[str, Any]:
        wf = parse_waveform_text(text, filename)
        key = self.waves.save(wf)
        return {**wf.to_dict(), "key": key}

    def waveform_export(self, key: str, fmt: str = "json") -> str:
        return self.waves.export(key, fmt)

    def waveform_delete(self, key: str) -> bool:
        return self.waves.delete(key)

    # ---- 可选能力 -------------------------------------------------
    async def scan(self, timeout: float = 5.0) -> list[dict[str, Any]]:
        return await self._require().scan(timeout)

    async def set_soft_limit(self, a: int, b: int) -> None:
        await self._require().set_soft_limit(a, b)

    async def sensor_command(self, name: str, **kwargs: Any) -> None:
        """向输入型配件下发原始指令（由插件或高级面板调用）。"""
        t = self._require()
        handler = getattr(t, name, None)
        if not callable(handler):
            raise TransportError(f"{t.name} 不支持指令 {name}")
        result = handler(**kwargs)
        if asyncio.iscoroutine(result):
            await result
