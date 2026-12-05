"""灵猫边缘控制传感器 V1 —— 蓝牙协议（输入型配件）。

依据 dglab-bluetooth-protocol/civet-edging-sensor/README_CN.md：
  服务 0x180C / 写 0x150A(最长 24B) / 通知 0x150B，蓝牙名 47L124000
  50 指令 17B：0x50 + 指示灯颜色 + 0xD0 启动气压上报 / 0x00 停止 + 14B 占位
  D0 消息 17B：第 8、9 字节是 int16 小端气压值 / 100 = kPa
  66 指令 13B：气压读值重置 / 屏幕方向翻转
"""

from __future__ import annotations

from .. import codec
from ..base import registry
from .base import BleSensorTransport


@registry.register
class CivetTransport(BleSensorTransport):
    key = "ble_civet"
    name = "灵猫边缘控制传感器 V1"
    protocol_doc = "dglab-bluetooth-protocol/civet-edging-sensor/README_CN.md"
    device_names = codec.DEVICE_NAMES["civet"]
    note = "输入设备：气压值每 100ms 上报"

    async def on_connected(self) -> None:
        await self.start_pressure_stream()

    async def start_pressure_stream(self) -> None:
        # 0x50 + 0x01(黄灯) + 0xD0(启动气压上报) + 14B 占位
        await self.send_command(codec.encode_sensor_50(1, 0xD0))

    async def stop_pressure_stream(self) -> None:
        await self.send_command(codec.encode_sensor_50(1, 0x00))

    async def reset_pressure(self) -> None:
        await self.send_command(bytes.fromhex("66000000000000000000000002"))

    async def flip_screen(self, direction: int = 1) -> None:
        await self.send_command(bytes([0x66]) + b"\x00" * 9
                                + bytes([direction & 0xFF]) + b"\x00\x00")

    async def handle_notify(self, char_uuid: str, data: bytes) -> None:
        pressure = codec.decode_pressure_d0(data)
        if pressure is not None:
            await self.sensor_event("pressure", {"kpa": round(pressure, 2),
                                                  "color": data[1] if len(data) > 1 else 0})
