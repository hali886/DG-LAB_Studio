"""共享数据模型。"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any


class TransportState(str, Enum):
    DISCONNECTED = "disconnected"
    SCANNING = "scanning"
    CONNECTING = "connecting"
    WAITING_PEER = "waiting_peer"   # 已连中继，等待 App 扫码接入
    PAIRED = "paired"               # 可下发指令
    ERROR = "error"


class ControlMode(str, Enum):
    MANUAL = "manual"
    PROGRAM = "program"
    WAVEFORM = "waveform"
    AI = "ai"
    PLUGIN = "plugin"


@dataclass
class ChannelState:
    strength: int = 0
    soft_limit: int = 200
    playing: str = ""

    def as_dict(self) -> dict[str, Any]:
        return {"strength": self.strength, "soft_limit": self.soft_limit, "playing": self.playing}


@dataclass
class DeviceStatus:
    transport: str = ""
    state: TransportState = TransportState.DISCONNECTED
    detail: str = ""
    target_id: str = ""
    peer_ids: list[str] = field(default_factory=list)
    battery: int | None = None
    a: ChannelState = field(default_factory=ChannelState)
    b: ChannelState = field(default_factory=ChannelState)
    devices: list[dict[str, Any]] = field(default_factory=list)
    mode: ControlMode = ControlMode.MANUAL
    emergency_stop: bool = False

    def as_dict(self) -> dict[str, Any]:
        return {
            "transport": self.transport,
            "state": self.state.value,
            "detail": self.detail,
            "target_id": self.target_id,
            "peer_ids": list(self.peer_ids),
            "battery": self.battery,
            "a": self.a.as_dict(),
            "b": self.b.as_dict(),
            "devices": list(self.devices),
            "mode": self.mode.value,
            "emergency_stop": self.emergency_stop,
        }


@dataclass
class TransportInfo:
    key: str
    name: str
    kind: str                 # ble | socket | mock
    needs_bluetooth: bool
    protocol_doc: str
    available: bool = True
    note: str = ""
    default_port: int | None = None

    def as_dict(self) -> dict[str, Any]:
        return {
            "key": self.key, "name": self.name, "kind": self.kind,
            "needs_bluetooth": self.needs_bluetooth,
            "protocol_doc": self.protocol_doc, "available": self.available,
            "note": self.note, "default_port": self.default_port,
        }
