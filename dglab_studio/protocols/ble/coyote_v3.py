"""郊狼情趣脉冲主机 3.0 —— 蓝牙 V3 协议（官方推荐）。

依据 dglab-bluetooth-protocol/coyote/v3/README_CN.md：
  服务 0x180C / 写 0x150A / 通知 0x150B，电量 0x180A / 0x1500
  B0(20B) 每 100ms 写入：强度 + AB 各 4 组波形频率/强度
  BF(7B) 设置软上限与平衡参数，重连后必须重发
  B1(4B) 设备回传实际强度
"""

from __future__ import annotations

from typing import Any

from .. import codec
from ..base import registry
from .base import BleDeviceTransport


@registry.register
class CoyoteV3Transport(BleDeviceTransport):
    key = "ble_v3"
    name = "郊狼 3.0 · 蓝牙 V3 直连"
    protocol_doc = "dglab-bluetooth-protocol/coyote/v3/README_CN.md"
    device_names = codec.DEVICE_NAMES["coyote_v3"]
    notify_uuid = codec.V3_NOTIFY
    write_uuid = codec.V3_WRITE

    async def on_connected(self) -> None:
        safety = self.config.data.safety
        # BF 断电保存，官方明确要求每次重连重新写入
        await self.write(codec.encode_v3_bf(safety.max_strength_a,
                                            safety.max_strength_b))
        self.status.a.soft_limit = safety.max_strength_a
        self.status.b.soft_limit = safety.max_strength_b
        await self.bus.emit("device.protocol",
                            {"protocol": "BLE V3", "uuid": codec.V3_SERVICE,
                             "soft_limit": [safety.max_strength_a, safety.max_strength_b]},
                            source=self.key)

    async def set_soft_limit(self, a: int, b: int) -> None:
        await self.write(codec.encode_v3_bf(int(a), int(b)))
        self.status.a.soft_limit = int(a)
        self.status.b.soft_limit = int(b)
        self._publish_state()

    async def write_tick(self) -> None:
        frame_a = self._take_frame("A")
        frame_b = self._take_frame("B")
        # 无波形的通道写入一个 >100 的强度值，设备会丢弃该通道整组波形数据
        aw, ap = frame_a or ((10, 10, 10, 10), (0, 0, 0, 101))
        bw, bp = frame_b or ((10, 10, 10, 10), (0, 0, 0, 101))
        am, av = self._consume_pending("A")
        bm, bv = self._consume_pending("B")
        # 改动强度时带序列号，设备会用 B1 回传实际强度
        seq = self._next_seq() if (am != codec.MODE_KEEP or bm != codec.MODE_KEEP) else 0
        packet = codec.encode_v3_b0(
            a_strength=av, b_strength=bv, a_mode=am, b_mode=bm, seq=seq,
            a_wave=aw, a_power=ap, b_wave=bw, b_power=bp,
        )
        await self.write(packet)

    async def handle_notify(self, char_uuid: str, data: bytes) -> None:
        report = codec.decode_v3_b1(data)
        if report:
            self.status.a.strength = report["a"]
            self.status.b.strength = report["b"]
            self._publish_state()
            await self.bus.emit("device.report",
                                {"seq": report["seq"], "a": report["a"], "b": report["b"]},
                                source=self.key)

    async def stop_all(self) -> None:
        await super().stop_all()
        # 立刻写一次绝对零，不等下一个 100ms tick
        await self.write(codec.encode_v3_b0(
            a_strength=0, b_strength=0,
            a_mode=codec.MODE_ABSOLUTE, b_mode=codec.MODE_ABSOLUTE, seq=1,
            a_power=(0, 0, 0, 101), b_power=(0, 0, 0, 101),
        ))
