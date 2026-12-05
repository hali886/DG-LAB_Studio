"""统一控制器门面（v0.2.4：多设备会话 / 通道同步 / 一键开火 / 联动）。

界面 / API / 插件 / AI 只调用这里，不直接接触具体传输方式。
单设备时代的调用方式（不带 device_id）完全保留：默认作用于「活动设备」。
"""

from __future__ import annotations

import asyncio
import time
from typing import Any

from ..models import ControlMode, DeviceStatus
from ..protocols.base import Transport, TransportRegistry, TransportError
from ..protocols import codec
from .automation import AutomationManager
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
        self.sessions: dict[str, dict[str, Any]] = {}
        self.active_id: str = ""
        self._seq = 0
        self.waves = WaveLibrary()
        self.program = ProgramRunner(self, bus)
        self.mode = ControlMode.MANUAL
        self.current_wave: dict[str, dict[str, Any]] = {}
        self.automation = AutomationManager(self, bus, config)
        self._lock = asyncio.Lock()

    async def start_automation(self) -> None:
        await self.automation.start()

    async def stop_automation(self) -> None:
        await self.automation.stop()

    # ---- 连接管理（多设备） ---------------------------------------
    async def connect(self, key: str, **kwargs: Any) -> dict[str, Any]:
        """新增一个设备会话；已连接的设备保持在线。"""
        async with self._lock:
            transport = self.registry.create(key, self.bus, self.safety, self.config)
            await transport.connect(**kwargs)
            self._seq += 1
            device_id = f"dev-{self._seq}"
            self.sessions[device_id] = {
                "id": device_id, "key": key, "label": transport.name,
                "transport": transport, "connected_at": time.time(),
            }
            self.transport = transport
            self.active_id = device_id
            self.safety.begin_session()
            self.mode = ControlMode.MANUAL
            await self.bus.emit("device.transport",
                                {"key": key, "device_id": device_id,
                                 "sessions": len(self.sessions)}, source="controller")
            return self.status()

    async def disconnect(self, device_id: str | None = None) -> None:
        """不指定 id 时断开全部（兼容旧「断开」按钮）。"""
        await self.program.stop()
        await self.automation.fire_release(force=True)
        if device_id:
            session = self.sessions.pop(device_id, None)
            if not session:
                raise TransportError(f"设备不存在: {device_id}")
            await session["transport"].disconnect()
            if self.active_id == device_id:
                self._pick_active()
        else:
            for session in list(self.sessions.values()):
                await session["transport"].disconnect()
            self.sessions.clear()
            self.transport = None
            self.active_id = ""
        self.current_wave.clear()
        await self.bus.emit("device.transport",
                            {"key": "", "device_id": device_id or "",
                             "sessions": len(self.sessions)}, source="controller")

    def _pick_active(self) -> None:
        if self.sessions:
            self.active_id = next(iter(self.sessions))
            self.transport = self.sessions[self.active_id]["transport"]
        else:
            self.active_id = ""
            self.transport = None

    def set_active(self, device_id: str) -> dict[str, Any]:
        if device_id not in self.sessions:
            raise TransportError(f"设备不存在: {device_id}")
        self.active_id = device_id
        self.transport = self.sessions[device_id]["transport"]
        return self.status()

    def list_devices(self) -> list[dict[str, Any]]:
        out = []
        for session in self.sessions.values():
            t: Transport = session["transport"]
            st = t.status.as_dict()
            out.append({
                "id": session["id"], "key": session["key"], "label": session["label"],
                "state": st["state"], "detail": st["detail"],
                "a": st["a"], "b": st["b"], "battery": st.get("battery"),
                "active": session["id"] == self.active_id,
                "kind": t.kind, "needs_bluetooth": t.needs_bluetooth,
            })
        return out

    def catalog(self) -> list[dict[str, Any]]:
        return self.registry.catalog(self.bus, self.safety, self.config)

    def pair_info(self) -> dict[str, Any]:
        if self.transport and hasattr(self.transport, "pair_info"):
            return self.transport.pair_info()
        return {"version": "", "target_id": "", "qrcode": "", "ws_url": "",
                "hint": "当前传输方式为直连，无需扫码"}

    def status(self) -> dict[str, Any]:
        base = self.transport.status.as_dict() if self.transport else DeviceStatus().as_dict()
        auto = self.automation
        base.update({
            "mode": self.mode.value,
            "safety": self.safety.as_dict(),
            "program": self.program.as_dict(),
            "relay": self.relay.stats() if self.relay else {"running": False},
            "transport_key": self.transport.key if self.transport else "",
            "sessions": self.list_devices(),
            "active_id": self.active_id,
            "device_count": len(self.sessions),
            "sync": dict(auto.sync),
            "fire": dict(auto.fire),
            "holding": auto.holding,
            "current_wave": dict(self.current_wave),
        })
        return base

    def _require(self) -> Transport:
        if not self.transport:
            raise TransportError("尚未连接设备，请先在「连接」页选择传输方式")
        return self.transport

    def _resolve(self, device_id: str | None = None) -> Transport:
        if device_id:
            session = self.sessions.get(device_id)
            if not session:
                raise TransportError(f"设备不存在: {device_id}")
            return session["transport"]
        return self._require()

    # ---- 控制 -----------------------------------------------------
    @staticmethod
    def _transform(frames: list[str], mode: str) -> list[str]:
        if mode == "offset" and len(frames) > 1:
            half = len(frames) // 2
            return frames[half:] + frames[:half]
        if mode == "mirror":
            out = []
            for frame in frames:
                freqs, powers = codec.frame_to_pairs(frame)
                out.append(bytes(list(freqs) + [100 - p for p in powers]).hex().upper())
            return out
        return list(frames)

    async def set_strength(self, channel: str, value: int,
                           device_id: str | None = None, sync: bool = True) -> None:
        t = self._resolve(device_id)
        ch = Transport.norm_channel(channel)
        await t.set_strength(ch, value)
        await self.bus.emit("control.strength",
                            {"channel": ch, "value": value}, source="manual")
        if sync and self.automation.sync.get("strength"):
            other = "B" if ch == "A" else "A"
            mode = self.automation.sync.get("strength_mode", "same")
            target = int(value) if mode == "same" else max(0, 200 - int(value))
            await t.set_strength(other, target)
            await self.bus.emit("control.strength",
                                {"channel": other, "value": target, "synced": True},
                                source="automation")

    async def add_strength(self, channel: str, delta: int,
                           device_id: str | None = None) -> None:
        t = self._resolve(device_id)
        ch = Transport.norm_channel(channel)
        await t.add_strength(ch, delta)
        await self.bus.emit("control.strength",
                            {"channel": ch, "delta": delta}, source="manual")

    async def clear_pulse(self, channel: str, device_id: str | None = None,
                          sync: bool = False) -> None:
        ch = Transport.norm_channel(channel)
        await self._resolve(device_id).clear_pulse(ch)
        self.current_wave.pop(ch, None)

    async def play_waveform(self, key: str, channel: str = "A",
                            loop: bool = False, duration: float = 0.0,
                            device_id: str | None = None, sync: bool = True) -> None:
        frames = self.waves.frames(key)
        t = self._resolve(device_id)
        ch = Transport.norm_channel(channel)
        await t.send_pulse(ch, frames, duration, loop)
        self.current_wave[ch] = {"key": key, "loop": bool(loop)}
        if sync and self.automation.sync.get("wave"):
            other = "B" if ch == "A" else "A"
            mirrored = self._transform(
                frames, self.automation.sync.get("wave_mode", "same"))
            await t.send_pulse(other, mirrored, duration, loop)
            self.current_wave[other] = {"key": key, "loop": bool(loop), "synced": True}
        self.mode = ControlMode.WAVEFORM
        await self.bus.emit("control.waveform",
                            {"key": key, "channel": ch, "loop": loop},
                            source="manual")

    async def send_frames(self, frames: list[str], channel: str = "A",
                          loop: bool = False, duration: float = 0.0,
                          device_id: str | None = None) -> None:
        ch = Transport.norm_channel(channel)
        await self._resolve(device_id).send_pulse(ch, frames, duration, loop)
        self.current_wave.pop(ch, None)

    async def stop_all(self, device_id: str | None = None) -> None:
        await self.program.stop()
        if device_id:
            targets = [self._resolve(device_id)]
        else:
            targets = [s["transport"] for s in self.sessions.values()] or (
                [self.transport] if self.transport else [])
        for t in targets:
            await t.stop_all()
        self.current_wave.clear()
        self.mode = ControlMode.MANUAL
        await self.bus.emit("control.stop", {}, source="controller")

    async def emergency_stop(self, engage: bool = True) -> None:
        if engage:
            self.safety.engage_estop()
            await self.program.stop()
            await self.automation.fire_release(force=True)
            for session in self.sessions.values():
                t: Transport = session["transport"]
                await t.stop_all()
                t.status.emergency_stop = True
                t._publish_state()
            await self.bus.emit("safety.estop", {"engaged": True}, source="controller")
        else:
            self.safety.release_estop()
            for session in self.sessions.values():
                t = session["transport"]
                t.status.emergency_stop = False
                t._publish_state()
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
    def waveform_list(self, category: str = "") -> list[dict[str, Any]]:
        return self.waves.list(category)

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

    def waveform_import_archive(self, data: bytes, filename: str = "") -> dict[str, Any]:
        return self.waves.import_archive(data, filename)

    def waveform_categories(self) -> list[str]:
        return self.waves.categories()

    def waveform_export(self, key: str, fmt: str = "json") -> str:
        return self.waves.export(key, fmt)

    def waveform_delete(self, key: str) -> bool:
        return self.waves.delete(key)

    # ---- 可选能力 -------------------------------------------------
    async def scan(self, timeout: float = 5.0,
                   device_id: str | None = None) -> list[dict[str, Any]]:
        return await self._resolve(device_id).scan(timeout)

    async def set_soft_limit(self, a: int, b: int,
                             device_id: str | None = None) -> None:
        await self._resolve(device_id).set_soft_limit(a, b)

    async def sensor_command(self, name: str, device_id: str | None = None,
                             **kwargs: Any) -> None:
        """向输入/输出型配件下发具名指令（由配件控制页调用）。"""
        t = self._resolve(device_id)
        handler = getattr(t, name, None)
        if not callable(handler):
            raise TransportError(f"{t.name} 不支持指令 {name}")
        result = handler(**kwargs)
        if asyncio.iscoroutine(result):
            await result
