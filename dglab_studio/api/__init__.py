"""HTTP / WebSocket API 层。"""

from . import ai, device, extras, live, plugins, theme, update, waveform  # noqa: F401

ROUTERS = [device.router, waveform.router, plugins.router, ai.router,
           theme.router, update.router, live.router, extras.router]

__all__ = ["ROUTERS"]
