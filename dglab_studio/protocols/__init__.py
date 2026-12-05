"""协议层：注册全部官方协议实现。

导入本包会完成 TransportRegistry 的注册：
  BLE    ble_v3 / ble_v2 / ble_pawprints / ble_civet / ble_opossum
  SOCKET socket_v4 / socket_v3
  MOCK   mock
"""

from . import ble, mock, socket  # noqa: F401  触发各传输方式注册
from .base import Transport, TransportError, TransportRegistry, registry  # noqa: F401
from .codec import *  # noqa: F401,F403  常用编解码函数

__all__ = ["registry", "Transport", "TransportError", "TransportRegistry",
           "ble", "socket", "mock"]
