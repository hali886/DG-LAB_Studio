"""API 层共享的应用上下文（由 app.py 在启动时组装）。"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass
class AppContext:
    bus: Any
    config: Any
    safety: Any
    registry: Any
    relay: Any
    controller: Any
    plugins: Any
    tools: Any
    agent: Any
    updater: Any


_context: AppContext | None = None


def set_context(ctx: AppContext) -> None:
    global _context
    _context = ctx


def context() -> AppContext:
    if _context is None:
        raise RuntimeError("应用上下文尚未初始化")
    return _context
