"""配置持久化。

配置保存在 ``userdata/config.json``（已被 .gitignore 忽略），
敏感值优先从环境变量读取，不写进配置文件。
"""

from __future__ import annotations

import json
import os
import sys
import threading
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

# --- 运行时路径 -----------------------------------------------------
# 源码运行：资源根 = 项目根，用户数据 = 项目根/userdata。
# PyInstaller 打包运行：__file__ 指向 _MEIPASS（onefile 时是临时解包目录，
# 重启即清空；onedir 时可能位于只读的 Program Files），因此必须把
# 「只读资源根」和「可写数据根」拆开，否则配置/波形/背景图会写入
# 临时目录或直接写失败。
IS_FROZEN = bool(getattr(sys, "frozen", False))


def _bundle_root() -> Path:
    if IS_FROZEN:
        meipass = getattr(sys, "_MEIPASS", None)
        return Path(meipass).resolve() if meipass else Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


def _app_dir() -> Path:
    """exe 所在目录（便携版把 .env / plugins 放在这里）。"""
    return Path(sys.executable).resolve().parent if IS_FROZEN else _bundle_root()


def _data_root() -> Path:
    """可写数据根：优先 exe 同目录，不可写时回退到用户应用数据目录。"""
    base = _app_dir()
    if not IS_FROZEN:
        return base
    try:
        probe = base / "userdata"
        probe.mkdir(parents=True, exist_ok=True)
        marker = probe / ".write_test"
        marker.write_text("ok", encoding="utf-8")
        marker.unlink()
        return base
    except OSError:
        home = Path(os.environ.get("APPDATA") or str(Path.home() / ".config"))
        fallback = home / "DG-LAB Studio"
        fallback.mkdir(parents=True, exist_ok=True)
        return fallback


BUNDLE_ROOT = _bundle_root()          # 只读资源：dglab_studio/web、waveforms、内置插件
APP_DIR = _app_dir()                  # exe 同目录（或项目根）
DATA_ROOT = _data_root()              # 可写：userdata/、plugins/
ROOT = BUNDLE_ROOT                    # 兼容既有引用，语义 = 资源根
USERDATA = DATA_ROOT / "userdata"
USER_PLUGIN_DIR = DATA_ROOT / "plugins"   # 用户插件（可写，不再是资源根下的目录）
CONFIG_PATH = USERDATA / "config.json"


def env(name: str, default: str = "") -> str:
    return os.environ.get(name, default)


def ensure_utf8_console() -> None:
    """把 Windows 标准流切到 UTF-8，避免中文输出导致启动即崩溃。

    PyInstaller 的 console 程序在英文版 Windows 上会继承 cp1252 代码页，
    此时任何中文 ``print`` / ``logging`` 都会抛 UnicodeEncodeError
    （表现为双击后窗口一闪而过）。源码版在 cmd 里运行同样受益。
    """
    if os.name != "nt":
        return
    for name in ("stdout", "stderr"):
        stream = getattr(sys, name, None)
        if stream is None:
            continue
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure:
            try:
                reconfigure(encoding="utf-8", errors="replace")
            except (OSError, ValueError):
                pass
    try:
        import ctypes
        kernel32 = ctypes.windll.kernel32
        kernel32.SetConsoleOutputCP(65001)
        kernel32.SetConsoleCP(65001)
    except Exception:
        pass


def load_dotenv(path: Path | None = None) -> None:
    """轻量加载 ``.env``（无第三方依赖，重复调用安全）。

    已存在的真实环境变量优先（``setdefault``），因此 CI / 容器注入的值
    永远覆盖文件里的占位值。``.env`` 本身被 .gitignore 排除，不入 git。
    打包版按「exe 同目录 → 用户数据目录 → 资源根」的顺序依次加载，
    方便用户把自定义 AI API 的 Key 放在 exe 旁边而不必改环境变量。
    """
    candidates = [path] if path else [APP_DIR / ".env", USERDATA / ".env",
                                      ROOT / ".env"]
    for dotenv in candidates:
        if not dotenv or not dotenv.is_file():
            continue
        try:
            lines = dotenv.read_text(encoding="utf-8").splitlines()
        except OSError:
            continue
        for line in lines:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, _, value = line.partition("=")
            key = key.strip()
            if not key or not key.replace("_", "").isalnum():
                continue
            value = value.strip()
            # 仅当 # 前有空白时才当作行尾注释，避免误伤含 # 的 URL / Key
            if " #" in value:
                value = value.split(" #", 1)[0].strip()
            if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
                value = value[1:-1]
            os.environ.setdefault(key, value)


@dataclass
class ThemeConfig:
    """界面主题。所有颜色都是 CSS 变量值，前端直接注入 :root。"""

    preset: str = "aurora"
    accent: str = "#6c8cff"
    accent_soft: str = "#8aa2ff"
    bg: str = "#0b0e17"
    surface: str = "#141927"
    surface_alt: str = "#1b2233"
    text: str = "#eef2ff"
    text_muted: str = "#8d97b0"
    danger: str = "#ff5b6e"
    success: str = "#38d39f"
    radius: int = 16
    background_image: str = ""  # /static/user/<file> 或 data: URL
    background_blur: int = 0
    background_opacity: float = 0.18


@dataclass
class SafetyConfig:
    """安全限制，任何控制来源（手动 / AI / 插件）都会经过这里。"""

    max_strength_a: int = 100
    max_strength_b: int = 100
    max_step: int = 20           # 单次强度变化上限
    max_session_minutes: int = 0  # 0 = 不限制
    require_confirm_above: int = 0  # 0 = 不要求确认


@dataclass
class RelayConfig:
    host: str = "0.0.0.0"
    v3_port: int = 9999
    v4_port: int = 9998
    enabled: bool = True
    advertise_host: str = ""     # 二维码里显示的局域网地址，留空自动探测
    external_v3_url: str = ""    # 连接外部中继时填写
    external_v4_url: str = ""


@dataclass
class AIConfig:
    provider: str = "local"      # local | openai
    base_url: str = ""
    api_key: str = ""            # 仅内存，不写入 config.json
    model: str = ""
    allow_control: bool = True   # 是否允许 AI 真的下发控制指令
    max_strength: int = 60       # AI 独立上限
    # --- v0.2.5 ---
    provider_preset: str = ""    # MODEL_PROVIDERS 的 key，仅用于 UI 记住选择
    personas: list = field(default_factory=list)  # 用户自定义人设 [{id,name,prompt,icon}]
    persona: str = "default"     # 当前人设 id（内置或自定义）
    persona_text: str = ""       # 直接覆盖的自定义 system prompt（优先于人设）
    context_rounds: int = 5      # 上下文轮数 0/3/5/10/20
    temperature: float = 0.7     # 回复多样性 0~1.5
    models: list = field(default_factory=list)    # 自动获取到的模型列表（缓存）
    models_source: str = ""      # 上次获取模型的 URL，便于 UI 展示


@dataclass
class UpdateConfig:
    repo: str = ""               # owner/repo，为空表示未配置渠道
    channel: str = "stable"
    check_on_startup: bool = False  # 默认不检查更新
    token: str = ""              # 仅内存
    last_checked: str = ""
    last_seen_version: str = ""


@dataclass
class AppConfig:
    theme: ThemeConfig = field(default_factory=ThemeConfig)
    safety: SafetyConfig = field(default_factory=SafetyConfig)
    relay: RelayConfig = field(default_factory=RelayConfig)
    ai: AIConfig = field(default_factory=AIConfig)
    update: UpdateConfig = field(default_factory=UpdateConfig)
    default_transport: str = "socket_v4"  # socket_v4 | socket_v3 | ble_v3 | ble_v2 | mock
    device_address: str = ""
    v4_slot_id: str = ""
    active_plugin: str = ""
    language: str = "zh-CN"

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class ConfigStore:
    """线程安全的配置读写。"""

    def __init__(self, path: Path = CONFIG_PATH) -> None:
        self.path = path
        self._lock = threading.RLock()
        self._data = AppConfig()
        self.load()

    def load(self) -> None:
        load_dotenv()  # 让 .env.example 承诺的配置方式真正生效
        USERDATA.mkdir(parents=True, exist_ok=True)
        if self.path.exists():
            try:
                raw = json.loads(self.path.read_text(encoding="utf-8"))
                self._data = self._from_dict(raw)
            except (json.JSONDecodeError, TypeError, ValueError):
                self._data = AppConfig()
        self._apply_env()

    def _from_dict(self, raw: dict[str, Any]) -> AppConfig:
        cfg = AppConfig()
        sections = {
            "theme": ThemeConfig, "safety": SafetyConfig, "relay": RelayConfig,
            "ai": AIConfig, "update": UpdateConfig,
        }
        for key, cls in sections.items():
            value = raw.get(key)
            if isinstance(value, dict):
                known = {f for f in cls.__dataclass_fields__}
                setattr(cfg, key, cls(**{k: v for k, v in value.items() if k in known}))
        for key in ("default_transport", "device_address", "v4_slot_id",
                    "active_plugin", "language"):
            if key in raw:
                setattr(cfg, key, raw[key])
        return cfg

    def _apply_env(self) -> None:
        """敏感值只从环境变量注入，不落盘。"""
        c = self._data
        c.ai.base_url = c.ai.base_url or env("DG_STUDIO_AI_BASE_URL")
        c.ai.api_key = env("DG_STUDIO_AI_API_KEY") or c.ai.api_key
        c.ai.model = c.ai.model or env("DG_STUDIO_AI_MODEL")

        # 自定义 API：显式 DG_STUDIO_AI_PROVIDER 优先；否则只要提供了 API Key
        # 就自动从离线引擎切到远程提供者，无需再进 UI 手动选一次。
        explicit = env("DG_STUDIO_AI_PROVIDER")
        if explicit:
            c.ai.provider = explicit
        elif c.ai.api_key and c.ai.provider == "local":
            c.ai.provider = "openai"

        c.update.token = env("DG_STUDIO_GITHUB_TOKEN")
        c.update.repo = c.update.repo or env("DG_STUDIO_UPDATE_REPO")
        c.update.channel = env("DG_STUDIO_UPDATE_CHANNEL") or c.update.channel
        c.relay.v3_port = int(env("DG_STUDIO_V3_PORT", str(c.relay.v3_port)))
        c.relay.v4_port = int(env("DG_STUDIO_V4_PORT", str(c.relay.v4_port)))

    def reload_env(self) -> None:
        """命令行参数写入环境变量后重新应用。

        ``store`` 在模块导入时就完成了初始化，启动器后设置的
        ``DG_STUDIO_V3_PORT`` / ``DG_STUDIO_V4_PORT`` 等需要显式重新注入，
        否则 ``--v3-port`` / ``--v4-port`` 参数不会生效。
        """
        with self._lock:
            self._apply_env()

    @property
    def data(self) -> AppConfig:
        with self._lock:
            return self._data

    def public_dict(self) -> dict[str, Any]:
        """返回给前端的配置（剔除密钥）。"""
        data = self.data.to_dict()
        data["ai"]["api_key"] = "***" if self.data.ai.api_key else ""
        data["update"]["token"] = "***" if self.data.update.token else ""
        data["version"] = __import__("dglab_studio").__version__
        return data

    def update(self, patch: dict[str, Any]) -> AppConfig:
        """按节合并局部更新并持久化。"""
        with self._lock:
            raw = self._data.to_dict()
            for key, value in patch.items():
                if isinstance(value, dict) and isinstance(raw.get(key), dict):
                    raw[key].update(value)
                elif key in raw:
                    raw[key] = value
            # 前端回传的占位密钥不应覆盖真实值
            for section, field_name in (("ai", "api_key"), ("update", "token")):
                if raw.get(section, {}).get(field_name) == "***":
                    raw[section][field_name] = getattr(self._data, section).__dict__[field_name]
            self._data = self._from_dict(raw)
            self._data.ai.api_key = self._data.ai.api_key or env("DG_STUDIO_AI_API_KEY")
            self._data.update.token = self._data.update.token or env("DG_STUDIO_GITHUB_TOKEN")
            self.save()
            return self._data

    def save(self) -> None:
        USERDATA.mkdir(parents=True, exist_ok=True)
        raw = self._data.to_dict()
        # 密钥永不写盘
        raw["ai"]["api_key"] = ""
        raw["update"]["token"] = ""
        self.path.write_text(json.dumps(raw, ensure_ascii=False, indent=2), encoding="utf-8")


store = ConfigStore()
