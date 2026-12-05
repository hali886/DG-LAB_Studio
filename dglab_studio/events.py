"""轻量事件总线：让协议层、插件、AI、界面之间只通过事件耦合。"""

from __future__ import annotations

import asyncio
import inspect
import time
from collections import deque
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable

Handler = Callable[[dict[str, Any]], Any | Awaitable[Any]]


@dataclass
class Event:
    topic: str
    data: dict[str, Any] = field(default_factory=dict)
    ts: float = field(default_factory=time.time)
    source: str = ""

    def as_dict(self) -> dict[str, Any]:
        return {"topic": self.topic, "data": self.data, "ts": self.ts, "source": self.source}


class EventBus:
    def __init__(self, history_size: int = 300) -> None:
        self._handlers: dict[str, list[Handler]] = {}
        self._history: deque[Event] = deque(maxlen=history_size)
        self._subscribers: list[asyncio.Queue] = []

    def subscribe(self, topic: str, handler: Handler) -> Callable[[], None]:
        """topic 支持 ``*`` 通配与 ``device.*`` 前缀匹配。"""
        self._handlers.setdefault(topic, []).append(handler)

        def unsubscribe() -> None:
            if handler in self._handlers.get(topic, []):
                self._handlers[topic].remove(handler)

        return unsubscribe

    def stream(self) -> asyncio.Queue:
        q: asyncio.Queue = asyncio.Queue(maxsize=200)
        self._subscribers.append(q)
        return q

    def unstream(self, q: asyncio.Queue) -> None:
        if q in self._subscribers:
            self._subscribers.remove(q)

    async def emit(self, topic: str, data: dict[str, Any] | None = None, source: str = "") -> None:
        event = Event(topic=topic, data=data or {}, source=source)
        self._history.append(event)
        for q in list(self._subscribers):
            try:
                q.put_nowait(event.as_dict())
            except asyncio.QueueFull:
                pass
        for pattern, handlers in list(self._handlers.items()):
            if not self._match(pattern, topic):
                continue
            for handler in list(handlers):
                try:
                    result = handler(event.as_dict())
                    if inspect.isawaitable(result):
                        await result
                except Exception as exc:  # 插件不应拖垮总线
                    await self.emit("system.error", {"handler": getattr(handler, "__name__", "?"),
                                                     "error": str(exc)}, source="bus")

    @staticmethod
    def _match(pattern: str, topic: str) -> bool:
        if pattern == "*" or pattern == topic:
            return True
        return pattern.endswith(".*") and topic.startswith(pattern[:-1])

    def history(self, limit: int = 100) -> list[dict[str, Any]]:
        return [e.as_dict() for e in list(self._history)[-limit:]]


bus = EventBus()
