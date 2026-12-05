"""WebSocket / SOCKET 协议族注册入口。

导入即注册：
  socket_v4  官方 V4 中继（推荐）
  socket_v3  旧 V2/V3 SOCKET 兼容协议
并提供 RelayServer（内置中继服务端）与二维码工具。
"""

from . import common, server, v3, v4  # noqa: F401
from .server import RelayServer  # noqa: F401

__all__ = ["common", "server", "v3", "v4", "RelayServer"]
