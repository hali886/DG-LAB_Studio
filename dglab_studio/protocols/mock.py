"""模拟传输：没有设备、没有蓝牙、没有手机时也能完整体验软件。

所有控制指令照常经过安全限制与事件总线，只是不写硬件，
方便插件开发、AI 调试和 UI 演示。
"""

from __future__ import annotations

from typing import Any

from .base import Transport, registry
from ..models import TransportState


@registry.register
class MockTransport(Transport):
    key = "mock"
    name = "演示模式 · 无设备模拟"
    kind = "mock"
    needs_bluetooth = False
    protocol_doc = "—"
    note = "不连接任何硬件；适合开发插件、调试 AI 与体验界面"

    async def connect(self, **_: Any) -> None:
        self._closed = False
        self.status.target_id = "MOCK-DEVICE"
        self.status.battery = 100
        self.set_state(TransportState.PAIRED, "模拟设备已就绪")

    async def disconnect(self) -> None:
        self._closed = True
        self.set_state(TransportState.DISCONNECTED, "已断开")

    async def set_strength(self, channel: str, value: int) -> None:
        ch = self.norm_channel(channel)
        checked = self.safety.check_strength(ch, value, self.status)
        self.set_strength_state(ch, checked)
        self._publish_state()

    async def add_strength(self, channel: str, delta: int) -> None:
        ch = self.norm_channel(channel)
        checked = self.safety.check_delta(ch, delta, self.status)
        self.bump_strength_state(ch, checked)
        self._publish_state()

    async def clear_pulse(self, channel: str) -> None:
        ch = self.norm_channel(channel)
        (self.status.a if ch == "A" else self.status.b).playing = ""

    async def send_pulse(self, channel: str, frames: list[str],
                         duration: float = 0.0, loop: bool = False) -> None:
        ch = self.norm_channel(channel)
        self.safety.check_frames(frames)
        (self.status.a if ch == "A" else self.status.b).playing = \
            f"{len(frames)} 帧" + (" · 循环" if loop else "")
        self._publish_state()

    async def stop_all(self) -> None:
        self.status.a.strength = self.status.b.strength = 0
        self.status.a.playing = self.status.b.playing = ""
        self._publish_state()

    async def scan(self, timeout: float = 5.0) -> list[dict[str, Any]]:
        return [{"name": "MOCK-DEVICE", "address": "MOCK-DEVICE", "rssi": -40}]
