"""官方协议编解码（纯函数，无副作用，便于单测）。

实现依据（DG-LAB 官方开源文档）：
  - dglab-bluetooth-protocol/coyote/v3/README_CN.md   郊狼 V3 BLE（B0/BF/B1）
  - dglab-bluetooth-protocol/coyote/v2/README_CN.md   郊狼 V2 BLE（S / XYZ）
  - dglab-bluetooth-protocol/coyote/README_CN.md      波形频率压缩与 V2→V3 映射
  - dglab-bluetooth-protocol/coyote/v3/example_cn.md  内置波形 HEX 帧
  - dglab-websocket-simple/socket/v2/README.md        SOCKET 控制协议
  - dglab-kit/src/socket/v4/types.ts                  V4 RPC 帧定义
"""

from __future__ import annotations

import json
import math
import struct
from typing import Iterable

# ---- BLE UUID ---------------------------------------------------------
# V3 / 爪印 / 灵猫 / 负鼠 共用基础 UUID：0000xxxx-0000-1000-8000-00805f9b34fb
BLE_BASE_UUID = "0000{}-0000-1000-8000-00805f9b34fb"
V3_SERVICE = BLE_BASE_UUID.format("180c")
V3_WRITE = BLE_BASE_UUID.format("150a")
V3_NOTIFY = BLE_BASE_UUID.format("150b")
BATTERY_SERVICE = BLE_BASE_UUID.format("180a")
BATTERY_LEVEL = BLE_BASE_UUID.format("1500")

# V2 基础 UUID：955Axxxx-0FE2-F5AA-A094-84B8D4F3E8AD
V2_SERVICE = "955A180B-0FE2-F5AA-A094-84B8D4F3E8AD"
V2_PWM_AB2 = "955A1504-0FE2-F5AA-A094-84B8D4F3E8AD"  # AB 通道强度
V2_PWM_A34 = "955A1505-0FE2-F5AA-A094-84B8D4F3E8AD"  # B 通道波形
V2_PWM_B34 = "955A1506-0FE2-F5AA-A094-84B8D4F3E8AD"  # A 通道波形

DEVICE_NAMES = {
    "coyote_v3": ["47L121000"],          # 郊狼 3.0 主机
    "coyote_v2": ["D-LAB ESTIM01"],      # 郊狼 2.0 主机
    "pawprints": ["47L120300", "47L120100"],  # 爪印 V1.1 / V1.0
    "civet": ["47L124000"],              # 灵猫
    "opossum": ["47L127000"],            # 负鼠
}

# 强度解读方式（V3 B0 的第 2 字节低 4 bits）
MODE_KEEP, MODE_ADD, MODE_SUB, MODE_ABSOLUTE = 0b00, 0b01, 0b10, 0b11


def clamp(value: float, low: float, high: float) -> int:
    return max(int(low), min(int(high), int(round(value))))


# ---- 波形 -------------------------------------------------------------

def compress_frequency(freq_ms: float) -> int:
    """把 10..1000ms 的波形频率压缩为 V3 协议输入值 10..240。

    官方 v3/README_CN.md 给出的分段换算：
      10..100   -> 原值
      101..600  -> (v-100)/5 + 100
      601..1000 -> (v-600)/10 + 200
    """
    f = float(freq_ms)
    if f <= 100:
        out = f
    elif f <= 600:
        out = (f - 100) / 5 + 100
    else:
        out = (f - 600) / 10 + 200
    return clamp(out, 10, 240)


def decompress_frequency(value: int) -> float:
    """compress_frequency 的逆运算：V3 输入值 10..240 → 原始波形频率 ms。

    用于把 V3 格式的波形帧降级给 V2 设备使用。
    """
    v = clamp(value, 10, 240)
    if v <= 100:
        return float(v)
    if v <= 200:
        return float((v - 100) * 5 + 100)
    return float((v - 200) * 10 + 600)


def v2_xyz(freq_ms: float, strength_v2: int) -> tuple[int, int, int]:
    """由目标波形频率与 V2 波形强度生成 (X, Y, Z)。

    X = sqrt(Frequency/1000) * 15；Y = Frequency - X；Z = V2 波形强度(0..31)
    """
    f = clamp(freq_ms, 10, 1000)
    x = clamp(math.sqrt(f / 1000) * 15, 0, 31)
    y = clamp(f - x, 0, 1023)
    z = clamp(strength_v2, 0, 31)
    return x, y, z


def v2_to_v3(freq_ms: float, strength_v2: int) -> tuple[int, int]:
    """V2 波形参数 → V3 (频率, 强度)：频率压缩，强度 Z*5（Z=20 ≈ 100）。"""
    return compress_frequency(freq_ms), clamp(strength_v2 * 5, 0, 100)


def wave_frame(freq: float | int, strength: int, compressed: bool = False) -> str:
    """生成一条官方 8 字节 HEX 波形帧（4 组 25ms 子帧，共 100ms）。

    freq 为协议输入值（10..240）或原始 ms（compressed=False 时自动压缩）；
    strength 为 0..100。返回形如 ``0A0A0A0A64646464``。
    """
    f = clamp(freq, 10, 240) if compressed else compress_frequency(float(freq))
    s = clamp(strength, 0, 100)
    return bytes([f] * 4 + [s] * 4).hex().upper()


def frames_from_steps(steps: Iterable[dict]) -> list[str]:
    """把 [{"freq":10,"intensity":50,"repeat":3}, ...] 展开成 HEX 帧序列。"""
    out: list[str] = []
    for step in steps:
        freq = step.get("freq", step.get("frequency", 10))
        intensity = step.get("intensity", step.get("strength", 0))
        repeat = clamp(step.get("repeat", 1), 1, 500)
        frame = wave_frame(freq, intensity, compressed=bool(step.get("compressed", False)))
        out.extend([frame] * repeat)
    return out


def frame_to_pairs(frame: str) -> tuple[list[int], list[int]]:
    """把 8 字节 HEX 帧还原为 (4 个频率, 4 个强度)，供波形编辑器读取。"""
    raw = bytes.fromhex(frame.replace("0x", "").strip())
    if len(raw) != 8:
        raise ValueError("波形帧必须为 8 字节 HEX")
    return list(raw[:4]), list(raw[4:])


def pulse_payload(channel: str, frames: list[str]) -> str:
    """SOCKET 协议波形消息体：``A:["0A0A...","..."]``。"""
    return f"{channel.upper()}:{json.dumps(frames, separators=(',', ':'))}"


def parse_pulse_payload(message: str) -> tuple[str, list[str]]:
    """解析 ``A:[...]``，兼容带 ``pulse-`` 前缀的 App 指令。"""
    text = message.strip()
    if text.startswith("pulse-"):
        text = text[6:]
    if ":" not in text:
        raise ValueError("波形消息缺少通道前缀")
    channel, _, body = text.partition(":")
    frames = json.loads(body)
    if not isinstance(frames, list):
        raise ValueError("波形数据必须是数组")
    return channel.upper(), [str(f) for f in frames]


def strength_command(channel: str, mode: int, value: int) -> str:
    """生成 App 指令 ``strength-<通道>+<模式>+<数值>``。

    通道 1=A / 2=B；模式 0=减少 1=增加 2=设为指定值。
    """
    ch = "1" if str(channel).upper() in ("A", "1") else "2"
    return f"strength-{ch}+{clamp(mode, 0, 2)}+{clamp(value, 0, 200)}"


def parse_strength_report(message: str) -> dict[str, int] | None:
    """解析 App 上报 ``strength-<A>+<B>+<上限A>+<上限B>``。"""
    if not message.startswith("strength-"):
        return None
    parts = message[len("strength-"):].split("+")
    if len(parts) != 4:
        return None
    try:
        a, b, la, lb = (int(p) for p in parts)
    except ValueError:
        return None
    return {"a": a, "b": b, "limit_a": la, "limit_b": lb}


# ---- 郊狼 V3 BLE 指令 -------------------------------------------------

def encode_v3_b0(
    a_strength: int = 0,
    b_strength: int = 0,
    a_mode: int = MODE_KEEP,
    b_mode: int = MODE_KEEP,
    seq: int = 0,
    a_wave: tuple[int, int, int, int] | None = None,
    a_power: tuple[int, int, int, int] | None = None,
    b_wave: tuple[int, int, int, int] | None = None,
    b_power: tuple[int, int, int, int] | None = None,
) -> bytes:
    """B0 指令：20 字节，每 100ms 写入一次，同时携带 AB 强度与波形。

    布局：B0 | (seq<<4)|(a_mode<<2)|b_mode | A强度 | B强度 |
          A频率x4 | A强度x4 | B频率x4 | B强度x4
    序列号非 0 时设备会通过 B1 回传实际强度（同一序列号）。
    """
    aw = a_wave or (10, 10, 10, 10)
    ap = a_power or (0, 0, 0, 0)
    bw = b_wave or (10, 10, 10, 10)
    bp = b_power or (0, 0, 0, 0)
    mode = ((clamp(a_mode, 0, 3) << 2) | clamp(b_mode, 0, 3)) & 0xFF
    head = ((clamp(seq, 0, 15) << 4) | (mode & 0x0F)) & 0xFF
    data = bytes([
        0xB0, head,
        clamp(a_strength, 0, 200), clamp(b_strength, 0, 200),
        *[clamp(x, 0, 255) for x in aw],
        *[clamp(x, 0, 255) for x in ap],
        *[clamp(x, 0, 255) for x in bw],
        *[clamp(x, 0, 255) for x in bp],
    ])
    assert len(data) == 20, len(data)
    return data


def encode_v3_bf(soft_a: int, soft_b: int,
                 freq_balance: int = 0, strength_balance: int = 0,
                 per_channel: bool = False) -> bytes:
    """BF 指令：7 字节，设置强度软上限与频率/强度平衡参数（断电保存）。

    官方 v3/README_CN.md 的字节布局（注意分组顺序，不是 A/B 交错）：
        0xBF | A软上限 | B软上限 | A频率平衡 | B频率平衡 | A强度平衡 | B强度平衡
    即「两通道频率平衡」在前、「两通道强度平衡」在后。
    例：encode_v3_bf(150, 30, 10, 20) -> BF961E0A0A1414。

    每次重连都必须重新写入，否则可能保留上次的软上限。
    freq_balance / strength_balance 可传 int（A、B 同值）或 (A, B) 元组；
    传元组时需同时置 per_channel=True 才会按两通道分别下发。
    """
    def _pair(value) -> tuple[int, int]:
        if per_channel and isinstance(value, (tuple, list)) and len(value) >= 2:
            return int(value[0]), int(value[1])
        v = int(value[0]) if isinstance(value, (tuple, list)) else int(value)
        return v, v

    fa, fb = _pair(freq_balance)
    sa, sb = _pair(strength_balance)
    return bytes([
        0xBF,
        clamp(soft_a, 0, 200), clamp(soft_b, 0, 200),
        clamp(fa, 0, 255), clamp(fb, 0, 255),
        clamp(sa, 0, 255), clamp(sb, 0, 255),
    ])


def decode_v3_b1(data: bytes) -> dict[str, int] | None:
    """B1 回应：B1 | 序列号 | A 实际强度 | B 实际强度。"""
    if len(data) >= 4 and data[0] == 0xB1:
        return {"seq": data[1], "a": data[2], "b": data[3]}
    return None


def silence_channel(power: tuple[int, int, int, int] = (0, 0, 0, 0)) -> tuple[int, int, int, int]:
    """V3 技巧：把某一通道的波形强度写入 >100 的值，设备会丢弃该通道整组数据。"""
    return (power[0], power[1], power[2], 101)


# ---- 郊狼 V2 BLE 指令 -------------------------------------------------

def encode_v2_strength(a_app: int, b_app: int, byteorder: str = "big") -> bytes:
    """V2 PWM_AB2：3 字节，bit21-11 为 A 实际强度，bit10-0 为 B 实际强度。

    App 显示值每 1 点 = 设备实际强度 7（上限 2047）。
    官方注明 V2 数据需要大小端转换，故保留 byteorder 参数。
    """
    a = clamp(a_app * 7, 0, 2047)
    b = clamp(b_app * 7, 0, 2047)
    value = (a << 11) | b
    return value.to_bytes(3, byteorder)


def encode_v2_wave(x: int, y: int, z: int, byteorder: str = "big") -> bytes:
    """V2 PWM_A34/B34：3 字节，bit19-15=Z, bit14-5=Y, bit4-0=X。"""
    value = (clamp(z, 0, 31) << 15) | (clamp(y, 0, 1023) << 5) | clamp(x, 0, 31)
    return value.to_bytes(3, byteorder)


# ---- 其它官方配件的公共指令 -------------------------------------------

def encode_sensor_50(head_color: int = 1, mode: int = 0x00,
                     settings: bytes = b"", total: int = 17) -> bytes:
    """配件通用 50 指令：0x50 + 指示灯颜色 + 触发模式 + 触发设置(补 0)。"""
    body = bytes([0x50 & 0xFF, clamp(head_color, 0, 7), mode & 0xFF]) + bytes(settings)
    return body[:total].ljust(total, b"\x00")


def decode_pressure_d0(data: bytes) -> float | None:
    """灵猫 D0 消息：第 8、9 字节为 int16 小端气压值，除以 100 得 kPa。"""
    if len(data) >= 9 and data[0] == 0xD0:
        return struct.unpack_from("<h", data, 7)[0] / 100.0
    return None
