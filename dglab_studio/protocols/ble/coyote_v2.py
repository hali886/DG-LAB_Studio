"""郊狼情趣脉冲主机 2.0 —— 蓝牙 V2 协议（旧设备兼容）。

依据 dglab-bluetooth-protocol/coyote/v2/README_CN.md：
  服务 0x180B / 0x1504 强度(PWM_AB2) / 0x1505(B 通道波形) / 0x1506(A 通道波形)
  基础 UUID 955Axxxx-0FE2-F5AA-A094-84B8D4F3E8AD
  强度 S 范围 0..2047（App 每 1 点 = 7），波形由 X/Y/Z 编码，每 0.1s 写一组
  V2 数据需要大小端转换，故 byteorder 可配置
"""

from __future__ import annotations

from .. import codec
from ..base import registry
from .base import BleDeviceTransport


@registry.register
class CoyoteV2Transport(BleDeviceTransport):
    key = "ble_v2"
    name = "郊狼 2.0 · 蓝牙 V2 直连"
    protocol_doc = "dglab-bluetooth-protocol/coyote/v2/README_CN.md"
    device_names = codec.DEVICE_NAMES["coyote_v2"]
    notify_uuid = codec.V2_PWM_AB2
    write_uuid = codec.V2_PWM_B34

    async def on_connected(self) -> None:
        if self.backend:
            try:
                battery = await self.backend.read(codec.BATTERY_LEVEL)
                self.status.battery = battery[0] if battery else None
            except Exception:
                pass

    async def write_tick(self) -> None:
        # A 通道波形写 1506，B 通道波形写 1505（官方命名与通道相反）
        for channel, char in (("A", codec.V2_PWM_B34), ("B", codec.V2_PWM_A34)):
            frame = self._take_frame(channel)
            if frame:
                freqs, powers = frame
                freq_ms = codec.decompress_frequency(sum(freqs) / 4)
                z = round(sum(powers) / 4 / 5)  # V3 强度 → V2 Z
                x, y, zz = codec.v2_xyz(freq_ms, z)
                await self.write(codec.encode_v2_wave(x, y, zz, self.byteorder), char)
            else:
                await self.write(codec.encode_v2_wave(0, 0, 0, self.byteorder), char)

        am, _ = self._consume_pending("A")
        bm, _ = self._consume_pending("B")
        if am != codec.MODE_KEEP or bm != codec.MODE_KEEP:
            packet = codec.encode_v2_strength(
                self.status.a.strength, self.status.b.strength, self.byteorder)
            await self.write(packet, codec.V2_PWM_AB2)

    async def handle_notify(self, char_uuid: str, data: bytes) -> None:
        if char_uuid == codec.V2_PWM_AB2 and len(data) >= 3:
            value = int.from_bytes(data[:3], self.byteorder)
            self.status.a.strength = min(200, (value >> 11) // 7)
            self.status.b.strength = min(200, (value & 0x7FF) // 7)
            self._publish_state()
