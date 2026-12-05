"""协议编解码单元测试：用官方 README 里的真实示例字节做断言。

可直接运行：python tests/test_codec.py
也可用：pytest tests/test_codec.py
"""

from __future__ import annotations

import sys
from pathlib import Path

# 允许从任意工作目录直接运行（python tests/test_codec.py）或用 pytest 运行：
# 把项目根目录加入模块搜索路径，避免出现 ModuleNotFoundError。
_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from dglab_studio.protocols import codec  # noqa: E402
from dglab_studio.protocols.socket import common  # noqa: E402


def test_official_v3_b0_example():
    """官方 coyote/v3/README_CN.md 示例 No.1 第一条。"""
    packet = codec.encode_v3_b0(
        a_wave=(10, 10, 10, 10), a_power=(0, 10, 20, 30),
        b_wave=(0, 0, 0, 0), b_power=(0, 0, 0, 101),
    )
    assert len(packet) == 20
    assert packet.hex().upper() == "B00000000A0A0A0A000A141E0000000000000065"


def test_official_v3_b0_strength_example():
    """官方示例 No.2 第 4 条：序列号 1 + A 相对 +10。"""
    packet = codec.encode_v3_b0(
        seq=1, a_mode=codec.MODE_ADD, a_strength=10,
        a_wave=(40, 60, 80, 100), a_power=(100, 90, 90, 90),
        b_power=(0, 0, 0, 101),
    )
    assert packet[:4].hex().upper() == "B0140A00"
    assert packet[4:8].hex().upper() == "283C5064"


def test_v3_bf_and_b1():
    # 官方 V3 README_CN.md 定义的 7 字节布局：
    #   BF | A软上限 | B软上限 | A频率平衡 | B频率平衡 | A强度平衡 | B强度平衡
    # 即「两组频率平衡」在前、「两组强度平衡」在后，并非 A/B 交错。
    bf = codec.encode_v3_bf(150, 30, 10, 20)
    assert bf.hex().upper() == "BF961E0A0A1414"
    assert len(bf) == 7
    # 用互不相同的 A/B 平衡值锁定字节排布：
    # A频率=10 B频率=20 A强度=30 B强度=40 -> BF 96 1E 0A 14 1E 28
    per_ch = codec.encode_v3_bf(150, 30, (10, 20), (30, 40), per_channel=True)
    assert per_ch.hex().upper() == "BF961E0A141E28"
    report = codec.decode_v3_b1(bytes([0xB1, 3, 25, 40]))
    assert report == {"seq": 3, "a": 25, "b": 40}
    assert codec.decode_v3_b1(b"\x00\x00") is None


def test_frequency_compression_matches_official_table():
    assert codec.compress_frequency(10) == 10
    assert codec.compress_frequency(100) == 100
    assert codec.compress_frequency(200) == 120
    assert codec.compress_frequency(300) == 140
    assert codec.compress_frequency(600) == 200
    assert codec.compress_frequency(1000) == 240
    # 官方 coyote/README_CN.md 的线性频率示例
    assert [codec.compress_frequency(v) for v in (100, 200, 300, 1000)] \
        == [100, 120, 140, 240]
    assert codec.decompress_frequency(240) == 1000


def test_wave_frame_and_official_presets():
    assert codec.wave_frame(10, 100) == "0A0A0A0A64646464"
    assert codec.wave_frame(10, 0) == "0A0A0A0A00000000"
    assert codec.frame_to_pairs("0A0A0A0A64646464") == ([10] * 4, [100] * 4)
    steps = [{"freq": 10, "intensity": 20, "repeat": 2},
             {"freq": 10, "intensity": 0}]
    assert codec.frames_from_steps(steps) == [
        "0A0A0A0A14141414", "0A0A0A0A14141414", "0A0A0A0A00000000"]


def test_v2_encoding():
    # App 显示强度 × 7 = 设备实际强度，打包进 3 字节
    raw = codec.encode_v2_strength(10, 10)
    assert len(raw) == 3
    value = int.from_bytes(raw, "big")
    assert value >> 11 == 70 and value & 0x7FF == 70
    wave = codec.encode_v2_wave(1, 9, 20)
    assert len(wave) == 3
    v = int.from_bytes(wave, "big")
    assert v & 0x1F == 1 and (v >> 5) & 0x3FF == 9 and (v >> 15) & 0x1F == 20
    # V2 → V3：Z=20 映射强度 100
    assert codec.v2_to_v3(100, 20) == (100, 100)


def test_socket_payloads():
    assert codec.strength_command("A", 2, 35) == "strength-1+2+35"
    assert codec.parse_strength_report("strength-11+7+100+35") == {
        "a": 11, "b": 7, "limit_a": 100, "limit_b": 35}
    payload = codec.pulse_payload("A", ["0A0A0A0A64646464"])
    assert payload.startswith('A:["')
    channel, frames = codec.parse_pulse_payload("pulse-" + payload)
    assert channel == "A" and frames == ["0A0A0A0A64646464"]


def test_sensor_commands():
    assert len(codec.encode_sensor_50(1, 0xD0)) == 17
    assert codec.encode_sensor_50(1, 0xD0)[:3] == bytes([0x50, 0x01, 0xD0])
    # 官方示例：bytes = 1603 → 7.9 kPa
    assert codec.decode_pressure_d0(
        bytes.fromhex("D00100000000001603")) == 7.9


def test_qrcode_formats():
    v3 = common.v3_qrcode("192.168.1.5", 9999, "abc")
    assert v3.count("#") == 2
    assert v3.endswith("ws://192.168.1.5:9999/abc")
    v4 = common.v4_qrcode("192.168.1.5", 9998, "abc")
    assert "dungeon-lab.cn" in v4 and "action=socket" in v4 and "tid" in v4


def run_all() -> int:
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    failed = 0
    for fn in tests:
        try:
            fn()
            print("  ✓ " + fn.__name__)
        except AssertionError as exc:
            failed += 1
            print(f"  ✗ {fn.__name__}: {exc}")
    print(f"\n编解码单测：{len(tests) - failed}/{len(tests)} 通过")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(run_all())
