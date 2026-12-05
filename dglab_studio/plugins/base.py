"""插件基类与运行时上下文。

用户只需在 ``plugins/`` 目录放一个 .py 文件，继承 Plugin、填写 manifest，
即可被自动发现。插件拿到的 ctx.controller 与界面用的是同一套安全限制。
"""

from __future__ import annotations

import logging
from dataclasses import asdict, dataclass, field
from typing import Any, Awaitable, Callable

CommandHandler = Callable[[dict[str, Any]], Any | Awaitable[Any]]


@dataclass
class PluginManifest:
    id: str
    name: str
    version: str = "1.0.0"
    description: str = ""
    author: str = ""
    permissions: list[str] = field(default_factory=list)
    config_schema: dict[str, Any] = field(default_factory=dict)
    homepage: str = ""

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


class PluginContext:
    """插件与宿主之间的唯一接口。"""

    def __init__(self, controller: Any, bus: Any, config: Any,
                 logger: logging.Logger) -> None:
        self.controller = controller
        self.bus = bus
        self.config = config
        self.log = logger

    async def emit(self, topic: str, data: dict[str, Any] | None = None) -> None:
        await self.bus.emit(topic, data or {}, source="plugin")

    def status(self) -> dict[str, Any]:
        return self.controller.status()

    # 便捷控制（全部经过 SafetyGuard）
    async def set_strength(self, channel: str, value: int) -> None:
        await self.controller.set_strength(channel, value)

    async def play(self, waveform: str, channel: str = "A",
                   loop: bool = False) -> None:
        await self.controller.play_waveform(waveform, channel, loop)

    async def stop(self) -> None:
        await self.controller.stop_all()


class Plugin:
    """插件基类。子类按需覆盖钩子。"""

    manifest = PluginManifest(id="base", name="基础插件")
    tick_interval: float = 0  # >0 时宿主会周期性调用 tick()

    def __init__(self, ctx: PluginContext, settings: dict[str, Any] | None = None) -> None:
        self.ctx = ctx
        self.settings: dict[str, Any] = settings or {}
        self.enabled = False
        self._event_log: list[dict[str, Any]] = []

    # ---- 生命周期 -------------------------------------------------
    async def on_load(self) -> None:
        """加载时调用一次。"""

    async def on_enable(self) -> None:
        """启用时调用。"""

    async def on_disable(self) -> None:
        """禁用时调用，应清理自己创建的资源。"""

    async def on_unload(self) -> None:
        """热重载前调用。"""

    # ---- 能力 -----------------------------------------------------
    async def on_event(self, event: dict[str, Any]) -> None:
        """接收事件总线上的全部事件（可用 topic 过滤）。"""

    async def tick(self) -> None:
        """可选周期任务。"""

    def commands(self) -> dict[str, CommandHandler]:
        """暴露给 REST / UI 的自定义命令。"""
        return {}

    def panel_html(self) -> str:
        """插件管理页里显示的自定义面板（HTML 片段，可选）。"""
        return ""

    def public_state(self) -> dict[str, Any]:
        return {"settings": self.settings,
                "recent": self._event_log[-10:]}

    def record(self, text: str) -> None:
        self._event_log.append({"text": text, "ts": __import__("time").time()})
        if len(self._event_log) > 50:
            self._event_log.pop(0)
