"""爪印无线按钮传感器 V1.1 —— 蓝牙协议（输入型配件）。

依据 dglab-bluetooth-protocol/paw-prints/README_CN.md：
  服务 0x180C / 写 0x150A / 通知 0x150B，蓝牙名 47L120300(V1.1) / 47L120100(V1.0)
  连接后必须立即写 50 指令，否则可能断连
  50 指令：指示灯颜色 + 触发模式 + 14 字节触发设置
  0x00 无触发 / 0x03 随机反应 / 0x04 概率 / 0x05 按下抬起+加速度 / 0x0F 外部电压 / 0xD0 数据直传
  回应：51(状态) / 5A(触发) / 5B(取消) / 5C(参数变化) / D0(物理数据集) / F1(角度阈值)
"""

from __future__ import annotations

import struct

from .. import codec
from ..base import registry
from .base import BleSensorTransport

LED_COLORS = {0x00: "熄灭", 0x01: "黄色", 0x02: "红色", 0x03: "紫色",
              0x04: "蓝色", 0x05: "青色", 0x06: "绿色", 0x07: "白色"}


@registry.register
class PawPrintsTransport(BleSensorTransport):
    key = "ble_pawprints"
    name = "爪印按钮传感器 V1.1"
    protocol_doc = "dglab-bluetooth-protocol/paw-prints/README_CN.md"
    device_names = codec.DEVICE_NAMES["pawprints"]
    note = "输入设备：按钮 / 加速度 / 角度 / 外部电压事件"

    async def on_connected(self) -> None:
        # 官方：连接成功后需立即写 50 指令；这里启用 D0 物理数据直传
        await self.enable_data_stream()

    async def enable_data_stream(self) -> None:
        await self.send_command(codec.encode_sensor_50(
            head_color=1, mode=0xD0, settings=b"\x01"))

    async def disable_triggers(self) -> None:
        await self.send_command(codec.encode_sensor_50(head_color=1, mode=0x00))

    async def set_random_trigger(self, event_id: int = 7, min_s: int = 30,
                                 max_s: int = 50, reaction_s: int = 10) -> None:
        """随机反应触发：绿灯亮起后未在反应时间内按下则上报事件。"""
        # 50 指令 = 0x50 + 颜色 + 触发模式(0x03) + 14B 触发设置
        settings = bytes([event_id & 0xFF]) + struct.pack(">HH", min_s, max_s) \
            + struct.pack(">H", reaction_s) + bytes([20, 50, 20, 20]) + b"\x00" * 3
        assert len(settings) == 14
        await self.send_command(codec.encode_sensor_50(1, 0x03, settings))

    async def set_probability_trigger(self, pairs: list[tuple[int, int]],
                                      cooldown_s: int = 60) -> None:
        """概率触发：最多 6 个事件，概率 0..200 映射 0..100%。"""
        buf = bytearray([0x04])
        for event_id, prob in list(pairs)[:6]:
            buf += bytes([event_id & 0xFF, min(200, int(prob))])
        buf += b"\x00" * (12 - len(pairs) * 2)
        buf += struct.pack(">H", cooldown_s)
        await self.send_command(codec.encode_sensor_50(1, 0x04, bytes(buf[1:])))

    async def set_led(self, color: int, blink_color: int | None = None,
                      speed: int = 3) -> None:
        """70 指令：点亮或闪烁肩灯。"""
        if blink_color is None:
            cmd = bytes([0x70, color & 0x07])
        else:
            cmd = bytes([0x70, color & 0x07, blink_color & 0x07, speed & 0xFF])
        await self.send_command(cmd)

    async def reset_parameters(self) -> None:
        await self.send_command(b"\x5f")

    async def calibrate_angles(self) -> None:
        await self.send_command(b"\x60")

    async def handle_notify(self, char_uuid: str, data: bytes) -> None:
        if not data:
            return
        head = data[0]
        color = LED_COLORS.get(data[1], "") if len(data) > 1 else ""
        if head == 0x51 and len(data) >= 4:
            await self.sensor_event("status", {"battery": data[3], "color": color,
                                               "device_type": data[2]})
            self.status.battery = data[3]
        elif head == 0x5A and len(data) >= 4:
            await self.sensor_event("trigger", {"event_id": data[2], "value": data[3],
                                                "color": color})
        elif head == 0x5B and len(data) >= 3:
            await self.sensor_event("cancel", {"event_id": data[2], "color": color})
        elif head == 0x5C and len(data) >= 4:
            await self.sensor_event("value", {"event_id": data[2], "value": data[3]})
        elif head == 0xD0 and len(data) >= 9:
            await self.sensor_event("telemetry", {
                "seq": data[2], "pressed": data[3] != 0, "acceleration": data[4],
                "angle_x": data[5], "angle_y": data[6], "angle_z": data[7],
                "ext_voltage": data[8] / 8 * 0.07 if data[8] <= 232 else 2.1,
            })
        elif head == 0xF1 and len(data) >= 14:
            axes = {}
            for i, axis in enumerate("xyz"):
                lo, hi = struct.unpack_from("<hh", data, 2 + i * 4)
                axes[axis] = [lo / 2, hi / 2]
            await self.sensor_event("calibration", {"ranges": axes})
