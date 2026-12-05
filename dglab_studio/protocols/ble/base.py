"""BLE 设备传输公共基类：扫描、连接、100ms 心跳写入、波形队列、急停。"""

from __future__ import annotations

import asyncio
from collections import deque
from typing import Any

from ..base import Transport, TransportError
from ...models import TransportState
from .. import codec
from .backend import BLEBackend, bleak_available, create_backend


class BleDeviceTransport(Transport):
    kind = "ble"
    needs_bluetooth = True
    device_names: list[str] = []
    notify_uuid = codec.V3_NOTIFY
    write_uuid = codec.V3_WRITE
    byteorder = "big"

    def __init__(self, bus: Any, safety: Any, config: Any) -> None:
        super().__init__(bus, safety, config)
        self.backend: BLEBackend | None = None
        self._tick_task: asyncio.Task | None = None
        self._waves: dict[str, deque[str]] = {"A": deque(), "B": deque()}
        self._loop: dict[str, bool] = {"A": False, "B": False}
        self._pending: dict[str, tuple[int, int] | None] = {"A": None, "B": None}
        self._seq = 0
        self.using_mock = False

    def is_available(self) -> bool:
        return True  # 无 bleak 时自动降级为模拟后端

    def note_text(self) -> str:
        return ("需要电脑蓝牙；未安装 bleak 或没有适配器时自动使用模拟后端"
                if not bleak_available() else "需要电脑蓝牙（bleak）")

    def describe(self) -> dict[str, Any]:
        info = super().describe()
        info["note"] = self.note_text()
        return info

    async def scan(self, timeout: float = 5.0) -> list[dict[str, Any]]:
        backend = create_backend(self._want_mock())
        found = await backend.scan(timeout)
        names = [n.upper() for n in self.device_names]
        return [d for d in found
                if not names or any(n in (d.get("name") or "").upper() for n in names)]

    def _want_mock(self) -> bool:
        return bool(getattr(self.config, "force_mock_ble", False)) or not bleak_available()

    async def connect(self, address: str = "", mock: bool | None = None, **_: Any) -> None:
        await self.disconnect()
        self._closed = False
        self.set_state(TransportState.CONNECTING, "正在连接 BLE 设备")
        use_mock = self._want_mock() if mock is None else mock or self._want_mock()
        self.using_mock = use_mock
        try:
            self.backend = create_backend(use_mock)
            await self.backend.connect(address or self.config.data.device_address,
                                       self.notify_uuid, self._on_notify)
        except Exception as exc:
            self.set_state(TransportState.ERROR, str(exc))
            raise TransportError(f"BLE 连接失败: {exc}") from exc
        try:
            await self.on_connected()
        except Exception as exc:
            self.set_state(TransportState.ERROR, str(exc))
            raise
        self._tick_task = asyncio.create_task(self._tick_loop())
        self.set_state(TransportState.PAIRED,
                       "已连接（模拟后端）" if use_mock else "已连接")

    async def on_connected(self) -> None:
        """子类钩子：写入初始化指令（BF / 50 等）。"""

    async def _on_notify(self, char_uuid: str, data: bytes) -> None:
        if char_uuid == codec.BATTERY_LEVEL and data:
            self.status.battery = data[0]
            self._publish_state()
        await self.handle_notify(char_uuid, data)

    async def handle_notify(self, char_uuid: str, data: bytes) -> None:
        """子类实现具体回应解析。"""

    async def _tick_loop(self) -> None:
        """官方 BLE 协议要求每 100ms 写一次波形/强度帧。"""
        while not self._closed:
            try:
                await self.write_tick()
            except asyncio.CancelledError:
                break
            except Exception as exc:
                self.set_state(TransportState.ERROR, f"写入失败: {exc}")
                await self.bus.emit("device.error", {"error": str(exc)}, source=self.key)
                break
            await asyncio.sleep(0.1)

    async def write_tick(self) -> None:
        """子类实现单帧写入。"""

    async def write(self, data: bytes, char_uuid: str | None = None) -> None:
        if not self.backend:
            raise TransportError("BLE 未连接")
        await self.backend.write(char_uuid or self.write_uuid, data)

    def _next_seq(self) -> int:
        self._seq = (self._seq + 1) % 16 or 1
        return self._seq

    def _take_frame(self, channel: str) -> tuple[tuple[int, int, int, int], tuple[int, int, int, int]] | None:
        q = self._waves[channel]
        if not q:
            return None
        frame = q.popleft()
        if self._loop[channel]:
            q.append(frame)
        freqs, powers = codec.frame_to_pairs(frame)
        return tuple(freqs), tuple(powers)  # type: ignore[return-value]

    def _consume_pending(self, channel: str) -> tuple[int, int]:
        pending = self._pending[channel]
        if pending is None:
            return codec.MODE_KEEP, 0
        self._pending[channel] = None
        return pending

    # ---- 统一控制接口 -------------------------------------------------
    async def set_strength(self, channel: str, value: int) -> None:
        ch = self.norm_channel(channel)
        checked = self.safety.check_strength(ch, value, self.status)
        self._pending[ch] = (codec.MODE_ABSOLUTE, checked)
        self.set_strength_state(ch, checked)
        self._publish_state()

    async def add_strength(self, channel: str, delta: int) -> None:
        ch = self.norm_channel(channel)
        checked = self.safety.check_delta(ch, delta, self.status)
        mode = codec.MODE_ADD if checked >= 0 else codec.MODE_SUB
        self._pending[ch] = (mode, abs(checked))
        self.bump_strength_state(ch, checked)
        self._publish_state()

    async def clear_pulse(self, channel: str) -> None:
        ch = self.norm_channel(channel)
        self._waves[ch].clear()
        self._loop[ch] = False
        self.status.a.playing = "" if ch == "A" else self.status.a.playing
        self.status.b.playing = "" if ch == "B" else self.status.b.playing
        self._publish_state()

    async def send_pulse(self, channel: str, frames: list[str],
                         duration: float = 0.0, loop: bool = False) -> None:
        ch = self.norm_channel(channel)
        self.safety.check_frames(frames)
        frames = list(frames)
        if duration and not loop:
            # duration 单位秒，每帧 100ms
            needed = max(1, int(duration * 10))
            frames = (frames * ((needed // max(1, len(frames))) + 1))[:needed]
        self._waves[ch] = deque(frames)
        self._loop[ch] = loop
        target = self.status.a if ch == "A" else self.status.b
        target.playing = f"{len(frames)} 帧" + (" · 循环" if loop else "")
        self._publish_state()

    async def stop_all(self) -> None:
        self._waves["A"].clear()
        self._waves["B"].clear()
        self._loop["A"] = self._loop["B"] = False
        self._pending["A"] = (codec.MODE_ABSOLUTE, 0)
        self._pending["B"] = (codec.MODE_ABSOLUTE, 0)
        self.status.a.strength = self.status.b.strength = 0
        self.status.a.playing = self.status.b.playing = ""
        self._publish_state()

    async def disconnect(self) -> None:
        self._closed = True
        if self._tick_task:
            self._tick_task.cancel()
            self._tick_task = None
        if self.backend:
            try:
                await self.backend.disconnect()
            except Exception:
                pass
            self.backend = None
        self.set_state(TransportState.DISCONNECTED, "已断开")


class BleSensorTransport(BleDeviceTransport):
    """输入型配件（传感器）基类。

    爪印 / 灵猫这类设备只上报数据，不下发脉冲；它们通过事件总线把
    按钮、气压、角度等事件广播出去，插件或 AI 可订阅后联动主机。
    """

    async def write_tick(self) -> None:
        # 传感器由设备主动上报，无需 100ms 写入
        await asyncio.sleep(0.2)

    async def set_strength(self, channel: str, value: int) -> None:
        raise TransportError(f"{self.name} 是输入型传感器，不接受强度指令")

    async def add_strength(self, channel: str, delta: int) -> None:
        raise TransportError(f"{self.name} 是输入型传感器，不接受强度指令")

    async def clear_pulse(self, channel: str) -> None:
        return None

    async def send_pulse(self, channel: str, frames: list[str],
                         duration: float = 0.0, loop: bool = False) -> None:
        raise TransportError(f"{self.name} 是输入型传感器，不接受波形指令")

    async def stop_all(self) -> None:
        return None

    async def sensor_event(self, event: str, payload: dict[str, Any]) -> None:
        await self.bus.emit(f"sensor.{self.key}.{event}",
                            {"device": self.key, **payload}, source=self.key)
        await self.bus.emit("sensor.event",
                            {"device": self.key, "event": event, **payload}, source=self.key)

    async def send_command(self, data: bytes) -> None:
        """下发原始指令（由子类封装成具体命名方法）。"""
        await self.write(data)
