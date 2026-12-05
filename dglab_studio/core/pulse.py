"""DG-LAB App 3.x 导出的 ``.pulse`` 波形文件解析。

官方 3.4.4 起支持长按波形导出 ``.pulse`` 文件，内容是纯文本::

    Dungeonlab+pulse:<rest>,<speed>,<unused>=<freqA>,<freqB>,<time>,<freqMode>,<on>/<v>-<anchor>,...+section+...

* ``=`` 前：休息时长滑块(×0.1s)、播放速率(1/2/4)、保留字段(常为 8/16)
* ``=`` 后每个小节：频率起始/终止滑块、小节时长滑块、频率模式(1~4)、启用位
* ``/`` 后：脉冲元形状点 ``强度-锚点标志``，每点 0.1s
* ``+section+`` 分隔小节（最多 10 个）

滑块值不是物理量，必须经官方映射表换算。转换目标是本软件统一的
8 字节 HEX 帧（每帧 100ms = 4 个 25ms 子帧），因此这里是「近似还原」：
频率取周期 ms 后夹到协议 10..240，强度直接取 0..100，小节按
``时长 / 0.1s`` 重复脉冲元，四种频率渐变模式按官方描述插值。

参考：DG-BBS《3.4.4 新版波形数据格式解析》与
simple-custom-dg-lab-server 的 APP 导出波形解析说明。
"""

from __future__ import annotations

import base64
import binascii
import re
import urllib.parse
from typing import Any

from ..protocols import codec

# 频率滑块 -> 脉冲周期(ms)，10ms=100Hz；索引即滑块值
FREQ_SLIDER_VALUE_MAP = [
    10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 20, 21, 22, 23, 24, 25,
    26, 27, 28, 29, 30, 31, 32, 33, 34, 35, 36, 37, 38, 39, 40, 41,
    42, 43, 44, 45, 46, 47, 48, 49, 50, 52, 54, 56, 58, 60, 62, 64,
    66, 68, 70, 72, 74, 76, 78, 80, 85, 90, 95, 100, 110, 120, 130,
    140, 150, 160, 170, 180, 190, 200, 233, 266, 300, 333, 366, 400,
    450, 500, 550, 600, 700, 800, 900, 1000,
]

# 小节时长滑块 -> 秒
SECTION_TIME_MAP = [
    0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9, 1, 1.1, 1.2, 1.3,
    1.4, 1.5, 1.6, 1.7, 1.8, 1.9, 2, 2.1, 2.2, 2.3, 2.4, 2.5, 2.6,
    2.7, 2.8, 2.9, 3, 3.1, 3.2, 3.3, 3.4, 3.5, 3.6, 3.7, 3.8, 3.9,
    4, 4.1, 4.2, 4.3, 4.4, 4.5, 4.6, 4.7, 4.8, 4.9, 5, 5.2, 5.4,
    5.6, 5.8, 6, 6.2, 6.4, 6.6, 6.8, 7, 7.2, 7.4, 7.6, 7.8, 8, 8.5,
    9, 9.5, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 20, 23.4, 26.6,
    30, 33.4, 36.6, 40, 45, 50, 55, 60, 70, 80, 90, 100, 120, 140,
    160, 180, 200, 250, 300,
]

PULSE_MARK = "Dungeonlab+pulse:"
PULSE_MARK_SPACE = "Dungeonlab pulse:"
MAX_FRAMES = 500          # SafetyGuard 上限，对齐官方 50 秒队列
PREFIX_RE = re.compile(r"^(?:preset-|pulse-)?[AB]:", re.IGNORECASE)


def is_pulse(text: str) -> bool:
    return _extract_marker(text) is not None


def _extract_marker(text: str) -> str | None:
    """定位 ``Dungeonlab+pulse:`` 起点，兼容 URL 编码 / base64 / preset 包装。"""
    if not text:
        return None
    candidates = [text.strip()]
    # 有些分享链接把波形串放在 URL 参数里
    try:
        candidates.append(urllib.parse.unquote(text.strip()))
    except Exception:
        pass
    # 纯 base64 分享串
    compact = re.sub(r"\s+", "", text)
    if len(compact) > 20 and re.fullmatch(r"[A-Za-z0-9+/=]+", compact):
        try:
            candidates.append(base64.b64decode(compact).decode("utf-8", "replace"))
        except (binascii.Error, ValueError):
            pass
    for candidate in candidates:
        for mark in (PULSE_MARK, PULSE_MARK_SPACE):
            idx = candidate.find(mark)
            if idx >= 0:
                return candidate[idx + len(mark):]
    return None


def _num(value: str, default: float = 0.0) -> float:
    try:
        return float(str(value).strip())
    except (TypeError, ValueError):
        return default


def _freq(slider: str | float) -> int:
    """滑块 -> 协议频率字节(10..240)，即周期 ms。"""
    idx = max(0, min(len(FREQ_SLIDER_VALUE_MAP) - 1, int(_num(slider))))
    return max(10, min(240, int(FREQ_SLIDER_VALUE_MAP[idx])))


def _seconds(slider: str | float) -> float:
    idx = max(0, min(len(SECTION_TIME_MAP) - 1, int(_num(slider))))
    return float(SECTION_TIME_MAP[idx])


def _interp(a: int, b: int, ratio: float) -> int:
    return int(round(a + (b - a) * max(0.0, min(1.0, ratio))))


def _section_frames(config: list[str], shape: list[float]) -> list[str]:
    """把一个小节展开成 HEX 帧序列。"""
    if len(config) < 5 or not shape:
        return []
    try:
        enabled = int(_num(config[4]))
    except (ValueError, IndexError):
        enabled = 1
    if not enabled:
        return []
    freq_a, freq_b = _freq(config[0]), _freq(config[1])
    mode = int(_num(config[3], 1)) or 1
    total = max(1, min(MAX_FRAMES, int(round(_seconds(config[2]) * 10))))
    n_points = len(shape)
    elements = max(1, (total + n_points - 1) // n_points)
    frames: list[str] = []
    for i in range(total):
        point = i % n_points
        if mode == 1:                       # 固定
            freq = freq_a
        elif mode == 2:                     # 节内渐变
            freq = _interp(freq_a, freq_b, i / max(1, total - 1))
        elif mode == 3:                     # 元内渐变
            freq = _interp(freq_a, freq_b, point / max(1, n_points - 1))
        else:                               # 元间渐变
            freq = _interp(freq_a, freq_b, (i // n_points) / max(1, elements - 1))
        frames.append(codec.wave_frame(freq, int(round(shape[point])),
                                       compressed=True))
    return frames


def pulse_to_frames(text: str) -> tuple[list[str], dict[str, Any]]:
    """把 .pulse 文本转成官方 8 字节 HEX 帧数组，并返回元信息。"""
    body = _extract_marker(text)
    if body is None:
        raise ValueError("不是有效的 .pulse 波形（缺少 Dungeonlab+pulse: 前缀）")
    head, sep, rest = body.partition("=")
    if not sep or not rest:
        raise ValueError(".pulse 波形缺少 '=' 或小节数据")
    head_parts = [p.strip() for p in head.split(",")]
    rest_slider = _num(head_parts[0] if head_parts else 0)
    speed = int(_num(head_parts[1], 1)) if len(head_parts) > 1 else 1
    speed = speed if speed in (1, 2, 4) else 1

    frames: list[str] = []
    sections = 0
    for chunk in rest.split("+section+"):
        cfg_text, slash, shape_text = chunk.partition("/")
        if not slash:
            continue
        config = [p.strip() for p in cfg_text.split(",")]
        shape = []
        for token in shape_text.split(","):
            value, dash, _anchor = token.strip().partition("-")
            if dash:
                try:
                    shape.append(max(0.0, min(100.0, float(value))))
                except ValueError:
                    continue
        if not shape:
            continue
        section = _section_frames(config, shape)
        if section:
            sections += 1
            frames.extend(section)
    if not frames:
        raise ValueError(".pulse 波形中没有启用的小节或强度点")

    # 播放速率：V3 帧固定 100ms，用降采样近似 2x / 4x 播放
    if speed > 1:
        frames = frames[::speed] or frames[:1]
    # 休息时长：滑块值 ×0.1s，每帧 0.1s
    rest_frames = max(0, min(50, int(rest_slider)))
    if rest_frames:
        frames.extend([codec.wave_frame(10, 0, compressed=True)] * rest_frames)
    frames = frames[:MAX_FRAMES]
    meta = {"speed": speed, "sections": sections, "rest_seconds": rest_slider / 10,
            "source_format": "pulse", "truncated": len(frames) >= MAX_FRAMES}
    return frames, meta


def pulse_meta(text: str) -> dict[str, Any]:
    """只解析元信息（供 UI 预览），失败返回空字典。"""
    try:
        return pulse_to_frames(text)[1]
    except (ValueError, IndexError):
        return {}


def split_bundle(text: str) -> list[tuple[str, str]]:
    """解析旧版批量集合文件（JSON 数组，每项含 name 与 points1~3）。

    返回 ``[(名称, 单条 .pulse 文本), ...]``；不是集合格式时返回空列表。
    DG-LAB 4 支持直接导入含多个 .pulse 的 zip，旧版集合 .txt 仍兼容。
    """
    import json
    raw = text.strip()
    if not raw.startswith("["):
        return []
    try:
        items = json.loads(raw)
    except (ValueError, TypeError):
        return []
    if not isinstance(items, list) or not items:
        return []
    out: list[tuple[str, str]] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        name = str(item.get("name") or item.get("title") or "导入波形")
        segments: list[str] = []
        for key in ("points1", "points2", "points3", "points"):
            value = item.get(key)
            if not value:
                continue
            try:
                points = json.loads(value) if isinstance(value, str) else value
            except (ValueError, TypeError):
                continue
            if not isinstance(points, list) or not points:
                continue
            shape = []
            for p in points:
                try:
                    v = float(p[0] if isinstance(p, (list, tuple)) else p)
                    shape.append(f"{max(0, min(100, v)):.2f}-1")
                except (ValueError, TypeError, IndexError):
                    continue
            if shape:
                segments.append("0,20,0,1,1/" + ",".join(shape))
        if segments:
            out.append((name, PULSE_MARK + "0,1,8=" + "+section+".join(segments)))
    return out
