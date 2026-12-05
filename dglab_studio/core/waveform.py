"""波形库：内置官方预设、用户导入导出、软件内绘制的曲线转官方 HEX 帧。

波形格式统一为官方 8 字节 HEX 帧数组（每帧 100ms = 4 个 25ms 子帧）：
  前 4 字节为压缩后的波形频率(10..240)，后 4 字节为波形强度(0..100)。
"""

from __future__ import annotations

import json
import math
import re
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from ..protocols import codec
from ..config import BUNDLE_ROOT, USERDATA

# 只读资源根（打包后位于 _MEIPASS）。预设同时保存在内存里，
# 磁盘只是给源码版提供可读的示例文件，写不进去不影响任何功能。
BUILTIN_DIR = BUNDLE_ROOT / "waveforms"
USER_DIR = USERDATA / "waveforms"


def _f(freq: int, strength: int) -> str:
    return codec.wave_frame(freq, strength, compressed=True)


def _official_breath() -> list[str]:
    """官方 example_cn.md 「呼吸」波形（单通道）。"""
    return [
        "0A0A0A0A00000000", "0A0A0A0A14141414", "0A0A0A0A28282828",
        "0A0A0A0A3C3C3C3C", "0A0A0A0A50505050", "0A0A0A0A64646464",
        "0A0A0A0A64646464", "0A0A0A0A64646464", "0A0A0A0A00000000",
        "0A0A0A0A00000000", "0A0A0A0A00000000", "0A0A0A0A00000000",
    ]


def _official_tide() -> list[str]:
    """官方 example_cn.md 「潮汐」波形。"""
    return [
        "0A0A0A0A00000000", "0B0B0B0B10101010", "0D0D0D0D21212121",
        "0E0E0E0E32323232", "1010101042424242", "1212121253535353",
        "1313131364646464", "151515155C5C5C5C", "1616161654545454",
        "181818184C4C4C4C", "1A1A1A1A44444444", "1A1A1A1A00000000",
        "1B1B1B1B10101010", "1D1D1D1D21212121", "1E1E1E1E32323232",
        "2020202042424242", "2222222253535353", "2323232364646464",
        "252525255C5C5C5C", "2626262654545454", "282828284C4C4C4C",
        "2A2A2A2A44444444", "0A0A0A0A00000000",
    ]


@dataclass
class Waveform:
    name: str
    frames: list[str] = field(default_factory=list)
    description: str = ""
    channels: list[str] = field(default_factory=lambda: ["A"])
    loop: bool = False
    tags: list[str] = field(default_factory=list)
    source: str = "builtin"  # builtin | imported | drawn

    def to_dict(self) -> dict[str, Any]:
        return {**asdict(self), "frame_count": len(self.frames),
                "duration": round(len(self.frames) / 10, 1)}

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Waveform":
        known = set(cls.__dataclass_fields__)
        return cls(**{k: v for k, v in data.items() if k in known})


def builtin_presets() -> dict[str, Waveform]:
    """6 类内置预设，与 DG-MCP 的预设命名对齐。"""
    return {
        "breath": Waveform("呼吸", _official_breath(), "官方示例：缓慢起伏，从无到强再回落",
                           tags=["官方", "缓慢"]),
        "tide": Waveform("潮汐", _official_tide(), "官方示例：频率渐变，波浪感",
                         tags=["官方", "渐变"]),
        "pulse_low": Waveform("低脉冲", [_f(10, 25)] * 10, "轻柔持续"),
        "pulse_mid": Waveform("中脉冲", [_f(20, 55)] * 10, "中等持续"),
        "pulse_high": Waveform("高脉冲", [_f(30, 90)] * 10, "强烈持续"),
        "tap": Waveform("敲击", [_f(10, 90), _f(10, 0), _f(10, 0), _f(10, 0)] * 3,
                        "有节奏的间歇脉冲"),
        "sine": Waveform("正弦起伏",
                         [_f(10 + i % 12, int(50 + 45 * math.sin(i / 3)))
                          for i in range(30)],
                         "频率与强度同步起伏"),
    }


def from_steps(steps: list[dict[str, Any]], name: str = "自定义波形") -> Waveform:
    """把编辑器里的曲线步骤转成官方 HEX 帧。"""
    frames = codec.frames_from_steps(steps)
    return Waveform(name=name, frames=frames, source="drawn",
                    description="在软件内绘制生成")


def parse_waveform_text(text: str, filename: str = "") -> Waveform:
    """导入用户波形，自动识别 4 种常见格式。

    1. 我们的 .dgwave.json：{"name":..., "frames":[...]}
    2. 官方 HEX 数组：["0A0A0A0A64646464", ...]
    3. ``A:[...]`` / ``pulse-A:[...]`` 字符串
    4. 纯文本 / CSV：每行 ``freq,strength`` 或单个 16 位 HEX 帧
    """
    raw = text.strip()
    if not raw:
        raise ValueError("文件内容为空")
    name = Path(filename).stem or "导入波形"

    # 去掉 App 波形指令前缀：pulse-A:[...] / A:[...]
    if raw.startswith("pulse-"):
        raw = raw[6:]
    if len(raw) > 2 and raw[0] in "AB" and raw[1] == ":":
        raw = raw[2:].strip()

    # 1 / 2：JSON（我们的 .dgwave.json 或官方 HEX 数组）
    if raw.startswith("{") or raw.startswith("["):
        data = json.loads(raw)
        if isinstance(data, dict) and "frames" in data:
            wf = Waveform.from_dict(data)
            wf.source = "imported"
            return wf
        if isinstance(data, list):
            frames = [str(x).strip().upper() for x in data]
            _validate(frames)
            return Waveform(name, frames, "导入的官方 HEX 帧数组", source="imported")

    # 4：逐行文本 / CSV
    frames: list[str] = []
    for line in raw.splitlines():
        line = line.strip().rstrip(",")
        if not line or line.startswith(("#", "//", "freq", "频率")):
            continue
        if re.fullmatch(r"[0-9A-Fa-f]{16}", line):
            frames.append(line.upper())
            continue
        parts = [p.strip() for p in re.split(r"[,\t; ]+", line) if p.strip()]
        if len(parts) >= 2:
            try:
                freq, strength = float(parts[0]), float(parts[1])
                repeat = int(parts[2]) if len(parts) > 2 else 1
                frames.extend([_f(int(freq), int(strength))] * max(1, min(500, repeat)))
            except ValueError as exc:
                raise ValueError(f"无法解析行: {line}") from exc
        else:
            raise ValueError(f"无法解析行: {line}")
    if not frames:
        raise ValueError("没有解析到任何波形帧")
    _validate(frames)
    return Waveform(name, frames, "从文本/CSV 导入", source="imported")


def _validate(frames: list[str]) -> None:
    if not re.fullmatch(r"[0-9A-Fa-f]{16}", frames[0] or ""):
        raise ValueError("波形帧必须是 16 位 HEX（8 字节）")
    for frame in frames:
        if not re.fullmatch(r"[0-9A-Fa-f]{16}", frame):
            raise ValueError(f"非法波形帧: {frame}")


class WaveLibrary:
    """内置预设 + 用户波形目录（userdata/waveforms）。"""

    def __init__(self) -> None:
        USER_DIR.mkdir(parents=True, exist_ok=True)
        self._builtins = builtin_presets()
        self._ensure_builtin_files()

    def _ensure_builtin_files(self) -> None:
        """写出示例波形文件；打包版资源目录只读时安全跳过。"""
        try:
            BUILTIN_DIR.mkdir(parents=True, exist_ok=True)
            for key, wf in self._builtins.items():
                path = BUILTIN_DIR / f"{key}.json"
                if not path.exists():
                    path.write_text(json.dumps(wf.to_dict(), ensure_ascii=False, indent=2),
                                    encoding="utf-8")
        except OSError:
            pass

    def list(self) -> list[dict[str, Any]]:
        items = []
        for key, wf in self._builtins.items():
            items.append({**wf.to_dict(), "key": key})
        for path in sorted(USER_DIR.glob("*.json")):
            try:
                wf = Waveform.from_dict(json.loads(path.read_text(encoding="utf-8")))
                items.append({**wf.to_dict(), "key": path.stem})
            except (json.JSONDecodeError, TypeError, ValueError):
                continue
        return items

    def get(self, key: str) -> Waveform | None:
        if key in self._builtins:
            return self._builtins[key]
        path = USER_DIR / f"{Path(key).stem}.json"
        if path.exists():
            try:
                return Waveform.from_dict(json.loads(path.read_text(encoding="utf-8")))
            except (json.JSONDecodeError, TypeError, ValueError):
                return None
        return None

    def frames(self, key: str) -> list[str]:
        wf = self.get(key)
        if not wf:
            raise KeyError(f"波形不存在: {key}")
        return wf.frames

    def save(self, wf: Waveform, key: str | None = None) -> str:
        safe = re.sub(r"[^0-9A-Za-z_\-\u4e00-\u9fff]", "_", key or wf.name)
        wf.source = "drawn" if wf.source == "builtin" else wf.source
        path = USER_DIR / f"{safe}.json"
        path.write_text(json.dumps(wf.to_dict(), ensure_ascii=False, indent=2),
                        encoding="utf-8")
        return safe

    def delete(self, key: str) -> bool:
        if key in self._builtins:
            return False
        path = USER_DIR / f"{Path(key).stem}.json"
        if path.exists():
            path.unlink()
            return True
        return False

    def export(self, key: str, fmt: str = "json") -> str:
        wf = self.get(key)
        if not wf:
            raise KeyError(key)
        if fmt == "hex":
            return json.dumps(wf.frames, indent=2)
        if fmt == "pulse":
            return codec.pulse_payload(wf.channels[0], wf.frames)
        if fmt == "csv":
            lines = ["freq,strength,repeat"]
            for frame in wf.frames:
                freqs, powers = codec.frame_to_pairs(frame)
                lines.append(f"{freqs[0]},{powers[0]},1")
            return "\n".join(lines)
        return json.dumps(wf.to_dict(), ensure_ascii=False, indent=2)
