"""BLE 后端适配层。

电脑有蓝牙时走 bleak；没有蓝牙（或只是想先跑通逻辑）时走 MockBackend，
这样 UI、插件、AI、波形编辑器在无蓝牙的机器上依然可以完整使用与测试。
"""

from __future__ import annotations

import asyncio
import importlib.util
from abc import ABC, abstractmethod
from typing import Any, Awaitable, Callable

from .. import codec

NotifyCallback = Callable[[str, bytes], Awaitable[None] | None]


def bleak_available() -> bool:
    return importlib.util.find_spec("bleak") is not None


class BLEBackend(ABC):
    @abstractmethod
    async def scan(self, timeout: float = 5.0) -> list[dict[str, Any]]: ...

    @abstractmethod
    async def connect(self, address: str, notify_uuid: str,
                      on_notify: NotifyCallback) -> None: ...

    @abstractmethod
    async def write(self, char_uuid: str, data: bytes, response: bool = False) -> None: ...

    @abstractmethod
    async def read(self, char_uuid: str) -> bytes: ...

    @abstractmethod
    async def disconnect(self) -> None: ...

    @property
    @abstractmethod
    def connected(self) -> bool: ...


class BleakBackend(BLEBackend):
    """真实蓝牙后端（需要 ``pip install bleak`` 与可用适配器）。"""

    def __init__(self) -> None:
        if not bleak_available():
            raise RuntimeError(
                "未安装 bleak。请执行 `pip install bleak`，或在连接时选择「模拟后端」。"
            )
        from bleak import BleakClient, BleakScanner  # 延迟导入
        self._client_cls = BleakClient
        self._scanner_cls = BleakScanner
        self._client: Any = None

    async def scan(self, timeout: float = 5.0) -> list[dict[str, Any]]:
        devices = await self._scanner_cls.discover(timeout=timeout)
        return [
            {"name": d.name or "", "address": d.address,
             "rssi": getattr(d, "rssi", None)}
            for d in devices
        ]

    async def connect(self, address: str, notify_uuid: str,
                      on_notify: NotifyCallback) -> None:
        client = self._client_cls(address)

        def _handler(_sender: Any, data: bytearray) -> None:
            result = on_notify(notify_uuid, bytes(data))
            if asyncio.iscoroutine(result):
                asyncio.create_task(result)

        await client.connect()
        self._client = client
        await client.start_notify(notify_uuid, _handler)

    async def write(self, char_uuid: str, data: bytes, response: bool = False) -> None:
        if not self._client:
            raise RuntimeError("BLE 未连接")
        await self._client.write_gatt_char(char_uuid, data, response=response)

    async def read(self, char_uuid: str) -> bytes:
        if not self._client:
            raise RuntimeError("BLE 未连接")
        return bytes(await self._client.read_gatt_char(char_uuid))

    async def disconnect(self) -> None:
        if self._client:
            await self._client.disconnect()
            self._client = None

    @property
    def connected(self) -> bool:
        return bool(self._client and self._client.is_connected)


class MockBackend(BLEBackend):
    """无蓝牙环境下的模拟后端：记录全部写入，回放 B1 强度回应与电量。

    用于演示、CI 单测和协议字节校验；上位机逻辑与真实后端完全一致。
    """

    def __init__(self, on_notify: NotifyCallback | None = None) -> None:
        self.writes: list[tuple[str, bytes]] = []
        self._on_notify = on_notify
        self._connected = False

    async def scan(self, timeout: float = 5.0) -> list[dict[str, Any]]:
        await asyncio.sleep(0.05)
        return [
            {"name": names[0], "address": f"MOCK-{key.upper()}", "rssi": -55}
            for key, names in codec.DEVICE_NAMES.items()
        ]

    async def connect(self, address: str, notify_uuid: str,
                      on_notify: NotifyCallback) -> None:
        self._on_notify = on_notify
        self._connected = True
        if self._on_notify:
            result = self._on_notify(codec.BATTERY_LEVEL, bytes([88]))
            if asyncio.iscoroutine(result):
                await result

    async def write(self, char_uuid: str, data: bytes, response: bool = False) -> None:
        self.writes.append((char_uuid, data))
        # 模拟设备对带序列号的 B0 指令回 B1
        if data and data[0] == 0xB0 and (data[1] >> 4) and self._on_notify:
            reply = bytes([0xB1, data[1] >> 4, data[2], data[3]])
            result = self._on_notify(codec.V3_NOTIFY, reply)
            if asyncio.iscoroutine(result):
                await result

    async def read(self, char_uuid: str) -> bytes:
        return bytes([88])

    async def disconnect(self) -> None:
        self._connected = False

    @property
    def connected(self) -> bool:
        return self._connected


def create_backend(use_mock: bool, on_notify: NotifyCallback | None = None) -> BLEBackend:
    if use_mock or not bleak_available():
        return MockBackend(on_notify)
    return BleakBackend()
