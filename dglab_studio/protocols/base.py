"""传输层抽象。

上层（core / api / plugins / ai）只依赖这里的接口，不关心底层是
蓝牙直连、WebSocket 中继还是模拟后端。新增一种协议只需实现 Transport
并注册到 registry，无需改动任何界面或控制代码。
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any, TYPE_CHECKING

from ..models import DeviceStatus, TransportInfo, TransportState

if TYPE_CHECKING:
    from ..core.safety import SafetyGuard
    from ..events import EventBus


class TransportError(RuntimeError):
    pass


class Transport(ABC):
    key: str = "base"
    name: str = "抽象传输"
    kind: str = "abstract"
    needs_bluetooth: bool = False
    protocol_doc: str = ""
    note: str = ""
    default_port: int | None = None

    def __init__(self, bus: "EventBus", safety: "SafetyGuard", config: Any) -> None:
        self.bus = bus
        self.safety = safety
        self.config = config
        self.status = DeviceStatus(transport=self.key)
        self._closed = False

    # ---- 生命周期 -------------------------------------------------
    @abstractmethod
    async def connect(self, **kwargs: Any) -> None:
        ...

    @abstractmethod
    async def disconnect(self) -> None:
        ...

    # ---- 统一控制接口 ---------------------------------------------
    @abstractmethod
    async def set_strength(self, channel: str, value: int) -> None:
        """设置绝对强度（0..200）。"""

    @abstractmethod
    async def add_strength(self, channel: str, delta: int) -> None:
        """相对增减强度。"""

    @abstractmethod
    async def clear_pulse(self, channel: str) -> None:
        """清空该通道波形队列。"""

    @abstractmethod
    async def send_pulse(self, channel: str, frames: list[str],
                         duration: float = 0.0, loop: bool = False) -> None:
        """下发波形帧（每帧 8 字节 HEX，代表 100ms）。"""

    @abstractmethod
    async def stop_all(self) -> None:
        """急停：强度归零 + 清空所有波形任务。"""

    # ---- 可选能力 -------------------------------------------------
    async def scan(self, timeout: float = 5.0) -> list[dict[str, Any]]:
        raise TransportError(f"{self.name} 不支持扫描")

    async def set_soft_limit(self, a: int, b: int) -> None:
        raise TransportError(f"{self.name} 不支持设置软上限")

    async def ping(self) -> None:
        return None

    def describe(self) -> dict[str, Any]:
        return TransportInfo(
            key=self.key, name=self.name, kind=self.kind,
            needs_bluetooth=self.needs_bluetooth, protocol_doc=self.protocol_doc,
            available=self.is_available(), note=self.note,
            default_port=self.default_port,
        ).as_dict()

    def is_available(self) -> bool:
        return True

    # ---- 状态辅助 -------------------------------------------------
    def set_state(self, state: TransportState, detail: str = "") -> None:
        self.status.state = state
        self.status.detail = detail
        self._publish_state()

    def set_strength_state(self, channel: str, value: int) -> None:
        ch = self.status.a if channel.upper() == "A" else self.status.b
        ch.strength = max(0, min(200, int(value)))

    def bump_strength_state(self, channel: str, delta: int) -> None:
        ch = self.status.a if channel.upper() == "A" else self.status.b
        ch.strength = max(0, min(200, ch.strength + int(delta)))

    def _publish_state(self) -> None:
        # 同步入队，由 app 生命周期中的 emit 任务消费
        import asyncio
        try:
            loop = asyncio.get_running_loop()
            loop.create_task(self.bus.emit("device.state", self.status.as_dict(), source=self.key))
        except RuntimeError:
            pass

    @staticmethod
    def norm_channel(channel: str | int) -> str:
        if isinstance(channel, int):
            return "A" if channel in (0, 1) else "B"
        c = str(channel).strip().upper()
        if c in ("1", "A"):
            return "A"
        if c in ("2", "B"):
            return "B"
        raise TransportError(f"非法通道: {channel}")


class TransportRegistry:
    def __init__(self) -> None:
        self._classes: dict[str, type[Transport]] = {}

    def register(self, cls: type[Transport]) -> type[Transport]:
        self._classes[cls.key] = cls
        return cls

    def keys(self) -> list[str]:
        return list(self._classes)

    def create(self, key: str, bus: "EventBus", safety: "SafetyGuard",
               config: Any) -> Transport:
        cls = self._classes.get(key)
        if not cls:
            raise TransportError(f"未知传输方式: {key}，可用: {', '.join(self.keys())}")
        return cls(bus, safety, config)

    def catalog(self, bus: "EventBus", safety: "SafetyGuard", config: Any) -> list[dict[str, Any]]:
        return [self.create(k, bus, safety, config).describe() for k in self.keys()]


registry = TransportRegistry()
