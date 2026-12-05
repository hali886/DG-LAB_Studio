"""负鼠振动控制器 V1 —— 蓝牙协议（输出型配件）。

依据 dglab-bluetooth-protocol/opossum-vibrate-controller/README_CN.md：
  服务 0x180C / 写 0x150A / 通知 0x150B，蓝牙名 47L127000
  50 指令(3B)：0x50 + 指示灯颜色 + 00/01 开启按键状态上报
  B0 指令(20B) 每 100ms：0xB0 + 7B 占位 + 4B A 波形 + 4B 占位 + 4B B 波形
      每个字节代表 25ms 振动强度，范围 0..100，超范围该通道整组丢弃
  B3 指令(3B)：0xB3 + A 强度 + B 强度（0xFF 表示该通道不修改）
  B2 指令(24B)：更新屏幕强度显示
  回应：B3(强度上报) / D0(物理按键状态集 16B)
"""

from __future__ import annotations

from .. import codec
from ..base import registry
from .base import BleDeviceTransport

B2_FIXED = bytes.fromhex("FFFF00FFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFF0809")
BUTTON_BITS = ["SEL_1", "SEL_2", "HOME", "Up", "Down", "Left",
               "Right", "B", "A", "G", "D"]


@registry.register
class OpossumTransport(BleDeviceTransport):
    key = "ble_opossum"
    name = "负鼠振动控制器 V1"
    protocol_doc = "dglab-bluetooth-protocol/opossum-vibrate-controller/README_CN.md"
    device_names = codec.DEVICE_NAMES["opossum"]
    notify_uuid = codec.V3_NOTIFY
    write_uuid = codec.V3_WRITE

    async def on_connected(self) -> None:
        # 开启按键状态主动上报
        await self.write(bytes([0x50, 0x01, 0x01]))

    async def write_tick(self) -> None:
        frame_a = self._take_frame("A")
        frame_b = self._take_frame("B")
        # 负鼠只取 4 字节振动强度（忽略 V3 帧里的频率部分）
        pa = bytes(frame_a[1]) if frame_a else bytes(4)
        pb = bytes(frame_b[1]) if frame_b else bytes(4)
        packet = bytes([0xB0]) + bytes(7) + pa + bytes(4) + pb
        assert len(packet) == 20
        await self.write(packet)

        am, _ = self._consume_pending("A")
        bm, _ = self._consume_pending("B")
        if am != codec.MODE_KEEP or bm != codec.MODE_KEEP:
            await self._write_strength()

    async def _write_strength(self) -> None:
        a = self.status.a.strength if self.status.a.strength else 0
        b = self.status.b.strength if self.status.b.strength else 0
        await self.write(bytes([0xB3, codec.clamp(a, 0, 200), codec.clamp(b, 0, 200)]))
        # 官方要求收到 B3 后立刻用 B2 刷新屏幕显示
        await self.write(bytes([0xB2]) + B2_FIXED
                         + bytes([codec.clamp(a, 0, 200), codec.clamp(b, 0, 200)]))

    async def handle_notify(self, char_uuid: str, data: bytes) -> None:
        if not data:
            return
        if data[0] == 0xB3 and len(data) >= 3:
            self.status.a.strength = data[1]
            self.status.b.strength = data[2]
            self._publish_state()
            await self.bus.emit("device.report",
                                {"a": data[1], "b": data[2]}, source=self.key)
        elif data[0] == 0xD0 and len(data) >= 4:
            mask = int.from_bytes(data[2:4], "little")
            pressed = [name for i, name in enumerate(BUTTON_BITS) if mask & (1 << i)]
            await self.bus.emit("sensor.opossum.buttons",
                                {"seq": data[1], "pressed": pressed}, source=self.key)
            await self.bus.emit("sensor.event",
                                {"device": self.key, "event": "buttons",
                                 "pressed": pressed}, source=self.key)

    async def stop_all(self) -> None:
        await super().stop_all()
        await self.write(bytes([0xB3, 0, 0]))
        await self.write(bytes([0xB2]) + B2_FIXED + bytes([0, 0]))
