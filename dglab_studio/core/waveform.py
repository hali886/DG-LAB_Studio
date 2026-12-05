"""波形库：内置官方预设、.pulse / zip 批量导入、用户自定义分类、绘制与导出。

波形格式统一为官方 8 字节 HEX 帧数组（每帧 100ms = 4 个 25ms 子帧）：
  前 4 字节为压缩后的波形频率(10..240)，后 4 字节为波形强度(0..100)。
"""

from __future__ import annotations

import io
import json
import math
import re
import zipfile
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from ..protocols import codec
from .pulse import is_pulse, pulse_to_frames, split_bundle
from ..config import BUNDLE_ROOT, USERDATA

# 只读资源根（打包后位于 _MEIPASS）。预设同时保存在内存里，
# 磁盘只是给源码版提供可读的示例文件，写不进去不影响任何功能。
BUILTIN_DIR = BUNDLE_ROOT / "waveforms"
USER_DIR = USERDATA / "waveforms"
CATEGORY_PATH = USERDATA / "waveform_categories.json"
DEFAULT_CATEGORIES = ["未分类", "官方预设", "轻柔", "强烈", "节奏", "App 导入"]
IMPORT_EXT = (".pulse", ".json", ".txt", ".csv", ".hex", ".dgwave", ".dgwave.json")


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
    category: str = "未分类"

    def to_dict(self) -> dict[str, Any]:
        return {**asdict(self), "frame_count": len(self.frames),
                "duration": round(len(self.frames) / 10, 1)}

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Waveform":
        known = set(cls.__dataclass_fields__)
        return cls(**{k: v for k, v in data.items() if k in known})


def builtin_presets() -> dict[str, Waveform]:
    """内置预设，与 DG-MCP 的预设命名对齐。"""
    return {
        "breath": Waveform("呼吸", _official_breath(), "官方示例：缓慢起伏，从无到强再回落",
                           tags=["官方", "缓慢"], category="官方预设"),
        "tide": Waveform("潮汐", _official_tide(), "官方示例：频率渐变，波浪感",
                         tags=["官方", "渐变"], category="官方预设"),
        "pulse_low": Waveform("低脉冲", [_f(10, 25)] * 10, "轻柔持续",
                              tags=["轻柔"], category="轻柔"),
        "pulse_mid": Waveform("中脉冲", [_f(20, 55)] * 10, "中等持续",
                              tags=["中等"], category="轻柔"),
        "pulse_high": Waveform("高脉冲", [_f(30, 90)] * 10, "强烈持续",
                               tags=["强烈"], category="强烈"),
        "tap": Waveform("敲击", [_f(10, 90), _f(10, 0), _f(10, 0), _f(10, 0)] * 3,
                        "有节奏的间歇脉冲", tags=["节奏"], category="节奏"),
        "sine": Waveform("正弦起伏",
                         [_f(10 + i % 12, int(50 + 45 * math.sin(i / 3)))
                          for i in range(30)],
                         "频率与强度同步起伏", category="节奏"),
    }


def from_steps(steps: list[dict[str, Any]], name: str = "自定义波形") -> Waveform:
    """把编辑器里的曲线步骤转成官方 HEX 帧。"""
    frames = codec.frames_from_steps(steps)
    return Waveform(name=name, frames=frames, source="drawn",
                    description="在软件内绘制生成", category="未分类")


def parse_waveform_text(text: str, filename: str = "") -> Waveform:
    """导入用户波形，自动识别 5 种常见格式。

    1. 官方 App 导出的 ``.pulse``（``Dungeonlab+pulse:`` 文本）
    2. 我们的 .dgwave.json：{"name":..., "frames":[...]}
    3. 官方 HEX 数组：["0A0A0A0A64646464", ...]
    4. ``A:[...]`` / ``pulse-A:[...]`` 字符串
    5. 纯文本 / CSV：每行 ``freq,strength`` 或单个 16 位 HEX 帧
    """
    raw = text.strip()
    if not raw:
        raise ValueError("文件内容为空")
    name = Path(filename).stem or "导入波形"

    # 1：官方 App .pulse（必须在剥离前缀之前检测，兼容 preset-A: 包装）
    if is_pulse(raw):
        frames, meta = pulse_to_frames(raw)
        return Waveform(name, frames,
                        f"从官方 App .pulse 导入（{meta['sections']} 小节 · "
                        f"{meta['speed']}x · 休息 {meta['rest_seconds']}s）",
                        tags=["官方", ".pulse"], source="imported",
                        category="App 导入")

    # 去掉 App 波形指令前缀：pulse-A:[...] / A:[...]
    if raw.startswith("pulse-"):
        raw = raw[6:]
    if len(raw) > 2 and raw[0] in "AB" and raw[1] == ":":
        raw = raw[2:].strip()

    # 2 / 3：JSON（我们的 .dgwave.json 或官方 HEX 数组）
    if raw.startswith("{") or raw.startswith("["):
        data = json.loads(raw)
        if isinstance(data, dict) and "frames" in data:
            wf = Waveform.from_dict(data)
            wf.source = "imported"
            return wf
        if isinstance(data, list):
            frames = [str(x).strip().upper() for x in data]
            _validate(frames)
            return Waveform(name, frames, "导入的官方 HEX 帧数组", source="imported",
                            category="App 导入")

    # 5：逐行文本 / CSV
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
    return Waveform(name, frames, "从文本/CSV 导入", source="imported",
                    category="App 导入")


def _validate(frames: list[str]) -> None:
    if not re.fullmatch(r"[0-9A-Fa-f]{16}", frames[0] or ""):
        raise ValueError("波形帧必须是 16 位 HEX（8 字节）")
    for frame in frames:
        if not re.fullmatch(r"[0-9A-Fa-f]{16}", frame):
            raise ValueError(f"非法波形帧: {frame}")


class WaveLibrary:
    """内置预设 + 用户波形目录（userdata/waveforms）+ 自定义分类。"""

    def __init__(self) -> None:
        USER_DIR.mkdir(parents=True, exist_ok=True)
        self._builtins = builtin_presets()
        self._ensure_builtin_files()
        self._ensure_categories()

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

    # ---- 分类 -----------------------------------------------------
    def _ensure_categories(self) -> None:
        if not CATEGORY_PATH.exists():
            self._write_categories(DEFAULT_CATEGORIES)

    def _write_categories(self, items: list[str]) -> None:
        USERDATA.mkdir(parents=True, exist_ok=True)
        CATEGORY_PATH.write_text(json.dumps(items, ensure_ascii=False, indent=2),
                                 encoding="utf-8")

    def categories(self) -> list[str]:
        self._ensure_categories()
        try:
            data = json.loads(CATEGORY_PATH.read_text(encoding="utf-8"))
            return [str(x) for x in data] if isinstance(data, list) else list(DEFAULT_CATEGORIES)
        except (OSError, ValueError):
            return list(DEFAULT_CATEGORIES)

    def add_category(self, name: str) -> list[str]:
        name = (name or "").strip()[:24]
        if not name:
            raise ValueError("分类名不能为空")
        items = self.categories()
        if name not in items:
            items.append(name)
            self._write_categories(items)
        return items

    def rename_category(self, old: str, new: str) -> list[str]:
        new = (new or "").strip()[:24]
        if not new:
            raise ValueError("新分类名不能为空")
        items = [new if x == old else x for x in self.categories()]
        self._write_categories(items)
        for path in USER_DIR.glob("*.json"):
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
                if data.get("category") == old:
                    data["category"] = new
                    path.write_text(json.dumps(data, ensure_ascii=False, indent=2),
                                    encoding="utf-8")
            except (OSError, ValueError):
                continue
        return items

    def delete_category(self, name: str) -> list[str]:
        items = [x for x in self.categories() if x != name]
        self._write_categories(items)
        for path in USER_DIR.glob("*.json"):
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
                if data.get("category") == name:
                    data["category"] = "未分类"
                    path.write_text(json.dumps(data, ensure_ascii=False, indent=2),
                                    encoding="utf-8")
            except (OSError, ValueError):
                continue
        return items

    def set_category(self, key: str, category: str) -> bool:
        if key in self._builtins:
            return False
        path = USER_DIR / f"{Path(key).stem}.json"
        if not path.exists():
            return False
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return False
        data["category"] = category or "未分类"
        path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        return True

    # ---- 导入 -----------------------------------------------------
    @staticmethod
    def _supported(name: str) -> bool:
        low = name.lower()
        return low.endswith(IMPORT_EXT)

    def _ingest_text(self, text: str, filename: str, folder: str,
                     imported: list[dict[str, Any]], errors: list[str]) -> None:
        # 旧版批量集合 .txt（内含多条波形）
        bundle = split_bundle(text)
        candidates: list[tuple[str, str]] = bundle or [(Path(filename).stem or "导入波形", text)]
        for name, payload in candidates:
            try:
                wf = parse_waveform_text(payload, name)
                if folder and folder not in (".", ".."):
                    wf.category = folder[:24]
                    if wf.category not in self.categories():
                        self.add_category(wf.category)
                key = self.save(wf, name)
                imported.append({**wf.to_dict(), "key": key, "from": filename})
            except (ValueError, TypeError, json.JSONDecodeError) as exc:
                errors.append(f"{filename}: {exc}")

    def import_archive(self, data: bytes, filename: str = "") -> dict[str, Any]:
        """导入单个波形文件，或包含多个 .pulse 的 zip（DG-LAB 4 批量格式）。

        zip 内的一级目录名会自动成为波形分类，方便按包整理。
        """
        imported: list[dict[str, Any]] = []
        errors: list[str] = []
        if zipfile.is_zipfile(io.BytesIO(data)):
            with zipfile.ZipFile(io.BytesIO(data)) as archive:
                for info in archive.infolist():
                    if info.is_dir() or not self._supported(info.filename):
                        continue
                    if info.file_size > 2_000_000:
                        errors.append(f"{info.filename}: 文件过大，已跳过")
                        continue
                    try:
                        text = archive.read(info).decode("utf-8-sig")
                    except (UnicodeDecodeError, OSError) as exc:
                        errors.append(f"{info.filename}: {exc}")
                        continue
                    parts = Path(info.filename).parts
                    folder = parts[0] if len(parts) > 1 else ""
                    self._ingest_text(text, info.filename, folder, imported, errors)
            if not imported and not errors:
                errors.append("zip 中没有找到可导入的 .pulse / .json / .txt 波形文件")
        else:
            try:
                text = data.decode("utf-8-sig")
            except UnicodeDecodeError as exc:
                raise ValueError("文件不是 UTF-8 文本，也不是有效的 zip") from exc
            self._ingest_text(text, filename or "pasted", "", imported, errors)
        return {"count": len(imported), "imported": imported,
                "errors": errors, "categories": self.categories()}

    # ---- 查询 -----------------------------------------------------
    def list(self, category: str = "") -> list[dict[str, Any]]:
        items = []
        for key, wf in self._builtins.items():
            items.append({**wf.to_dict(), "key": key})
        for path in sorted(USER_DIR.glob("*.json")):
            try:
                wf = Waveform.from_dict(json.loads(path.read_text(encoding="utf-8")))
                items.append({**wf.to_dict(), "key": path.stem})
            except (json.JSONDecodeError, TypeError, ValueError):
                continue
        if category:
            items = [x for x in items if x.get("category", "未分类") == category]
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
