"""SOCKET V4 控制端客户端（官方推荐新协议，端口 9998）。

依据 dglab-kit/src/socket/v4/types.ts、rpc.ts、index.ts 与
dglab-websocket-server/README.md：
  hello 分配 controller clientId；App 用 ?tid= 接入后收到 client_attached
  所有设备指令通过 message.data 里的 RPC 请求承载：
    {"t":"req","reqId":"1","m":"device.op","data":{...}}
  V4ActionType: AppendPulseData=0 / AddIntensity=3 / SetTempIntensity=4 / SetIntensity=7
  V4Channel: A=0 / B=1
  device.op.clear 清理任务；devices.get 获取设备列表；ping 探测服务端
"""

from __future__ import annotations

import asyncio
import json
from typing import Any

try:
    from websockets.asyncio.client import connect as ws_connect
except ImportError:  # pragma: no cover
    from websockets import connect as ws_connect  # type: ignore
from websockets.exceptions import ConnectionClosed

from ..base import Transport, TransportError, registry
from ...models import TransportState
from . import common

# 与官方 V4ActionType / V4Channel 对应
APPEND_PULSE_DATA = 0
ADD_INTENSITY = 3
SET_TEMP_INTENSITY = 4
SET_INTENSITY = 7
CHANNEL_INDEX = {"A": 0, "B": 1}


@registry.register
class SocketV4Transport(Transport):
    key = "socket_v4"
    name = "DG-LAB App · SOCKET V4 中继（推荐）"
    kind = "socket"
    needs_bluetooth = False
    protocol_doc = "dglab-websocket-server/README.md + dglab-kit/src/socket/v4/types.ts"
    note = "新协议：一个控制器可接多个 App，支持设备发现与 RPC 响应"
    default_port = common.V4_PORT

    def __init__(self, bus: Any, safety: Any, config: Any) -> None:
        super().__init__(bus, safety, config)
        self.ws: Any = None
        self._recv_task: asyncio.Task | None = None
        self._ping_task: asyncio.Task | None = None
        self._hello = asyncio.Event()
        self._req_counter = 0
        self._pending: dict[str, asyncio.Future] = {}
        self._auto_slot = ""
        self.url = ""

    async def connect(self, url: str = "", **_: Any) -> None:
        await self.disconnect()
        self._closed = False
        cfg = self.config.data.relay
        self.url = url or cfg.external_v4_url or f"ws://127.0.0.1:{cfg.v4_port}"
        self.set_state(TransportState.CONNECTING, f"连接 {self.url}")
        try:
            self.ws = await ws_connect(self.url, max_size=None)
        except Exception as exc:
            self.set_state(TransportState.ERROR, str(exc))
            raise TransportError(f"无法连接 V4 中继: {exc}") from exc
        self._hello.clear()
        self._recv_task = asyncio.create_task(self._recv_loop())
        self._ping_task = asyncio.create_task(self._ping_loop())
        try:
            await asyncio.wait_for(self._hello.wait(), timeout=6)
        except asyncio.TimeoutError as exc:
            raise TransportError("V4 中继未下发 hello") from exc
        self.set_state(TransportState.WAITING_PEER, "等待 App 扫码接入")

    async def _recv_loop(self) -> None:
        try:
            async for raw in self.ws:
                await self._handle(raw)
        except ConnectionClosed:
            pass
        except asyncio.CancelledError:
            return
        finally:
            for future in self._pending.values():
                if not future.done():
                    future.cancel()
            self._pending.clear()
            if not self._closed:
                self.set_state(TransportState.ERROR, "V4 中继连接已断开")
                await self.bus.emit("device.error", {"error": "V4 连接断开"},
                                   source=self.key)

    async def _handle(self, raw: str) -> None:
        try:
            frame = json.loads(raw)
        except json.JSONDecodeError:
            return
        ftype = frame.get("type")
        if ftype == "hello":
            self.status.target_id = str(frame.get("clientId", ""))
            self._hello.set()
            await self.bus.emit("device.pair.ready",
                                {"target_id": self.status.target_id}, source=self.key)
        elif ftype == "client_attached":
            app = str(frame.get("clientId", ""))
            if app and app not in self.status.peer_ids:
                self.status.peer_ids.append(app)
            self.set_state(TransportState.PAIRED, f"已接入 {len(self.status.peer_ids)} 个 App")
            await self.bus.emit("device.paired", {"app": app}, source=self.key)
            await self.request_devices()
        elif ftype == "client_disconnected":
            app = str(frame.get("clientId", ""))
            if app in self.status.peer_ids:
                self.status.peer_ids.remove(app)
            if not self.status.peer_ids:
                self.set_state(TransportState.WAITING_PEER, "App 已断开")
        elif ftype == "pong" or ftype == "heartbeat":
            return
        elif ftype == "error":
            await self.bus.emit("device.error",
                                {"error": frame.get("message") or frame.get("code")},
                                source=self.key)
        elif ftype == "message":
            await self._handle_data(frame.get("clientId", ""), frame.get("data"))

    async def _handle_data(self, source: str, data: Any) -> None:
        if not isinstance(data, dict):
            return
        if data.get("t") == "resp":
            req_id = str(data.get("reqId") or data.get("requestId") or "")
            future = self._pending.pop(req_id, None)
            if future and not future.done():
                future.set_result(data.get("result") if not data.get("error") else None)
            if data.get("error"):
                await self.bus.emit("device.error", {"error": data["error"]}, source=self.key)
            return
        if data.get("t") == "ev":
            event = data.get("ev")
            if event in ("devices.snapshot", "devices.patch"):
                devices = data.get("devices") or data.get("added") or []
                if isinstance(devices, list) and devices:
                    self.status.devices = [d for d in devices if isinstance(d, dict)]
                    self._auto_slot = str(self.status.devices[0].get("slotId", ""))
                    self._publish_state()
                    await self.bus.emit("device.devices",
                                        {"devices": self.status.devices}, source=self.key)
            elif event == "custom.action":
                await self.bus.emit("sensor.app.action",
                                    {"action": data.get("action")}, source=self.key)
            elif event == "slots.patch":
                await self.bus.emit("device.slots",
                                    {"slots": data.get("slots", [])}, source=self.key)
        await self.bus.emit("device.upstream", {"source": source, "data": data},
                            source=self.key)

    async def _ping_loop(self) -> None:
        while not self._closed:
            await asyncio.sleep(2)
            if self.ws:
                try:
                    await self.ws.send(json.dumps({"type": "ping"}))
                except Exception:
                    return

    def _next_req_id(self) -> str:
        self._req_counter += 1
        return str(self._req_counter)

    def _slot(self) -> str:
        return self.config.data.v4_slot_id or self._auto_slot or "0"

    def _app(self) -> str:
        if not self.status.peer_ids:
            raise TransportError("App 尚未接入，请先扫码配对")
        return self.status.peer_ids[0]

    async def rpc(self, method: str, data: Any = None,
                  wait: bool = False, timeout: float = 2.0) -> Any:
        req_id = self._next_req_id()
        payload = {"t": "req", "reqId": req_id, "m": method}
        if data is not None:
            payload["data"] = data
        frame = {"type": "message", "clientId": self._app(), "data": payload}
        if not self.ws:
            raise TransportError("V4 未连接")
        future: asyncio.Future | None = None
        if wait:
            future = asyncio.get_running_loop().create_future()
            self._pending[req_id] = future
        await self.ws.send(json.dumps(frame, separators=(",", ":"), ensure_ascii=False))
        if future:
            try:
                return await asyncio.wait_for(future, timeout=timeout)
            except (asyncio.TimeoutError, asyncio.CancelledError):
                self._pending.pop(req_id, None)
                return None
        return None

    async def request_devices(self) -> None:
        result = await self.rpc("devices.get", wait=True)
        if isinstance(result, dict) and isinstance(result.get("devices"), list):
            self.status.devices = result["devices"]
            if result["devices"]:
                self._auto_slot = str(result["devices"][0].get("slotId", ""))
            self._publish_state()

    def _operate(self, channel: str, action: int, value: Any,
                 duration_ms: int | None = None, **extra: Any) -> dict[str, Any]:
        op: dict[str, Any] = {
            "s": self._slot(), "c": CHANNEL_INDEX[self.norm_channel(channel)],
            "t": action, "v": value,
        }
        if duration_ms is not None:
            op["d"] = int(duration_ms)
        op.update(extra)
        return op

    async def set_strength(self, channel: str, value: int) -> None:
        ch = self.norm_channel(channel)
        checked = self.safety.check_strength(ch, value, self.status)
        await self.rpc("device.op", self._operate(ch, SET_INTENSITY, checked))
        self.set_strength_state(ch, checked)
        self._publish_state()

    async def add_strength(self, channel: str, delta: int) -> None:
        ch = self.norm_channel(channel)
        checked = self.safety.check_delta(ch, delta, self.status)
        await self.rpc("device.op", self._operate(ch, ADD_INTENSITY, checked))
        self.bump_strength_state(ch, checked)
        self._publish_state()

    async def set_temp_strength(self, channel: str, value: int,
                                duration_ms: int = 3000) -> None:
        ch = self.norm_channel(channel)
        checked = self.safety.check_strength(ch, value, self.status)
        await self.rpc("device.op",
                       self._operate(ch, SET_TEMP_INTENSITY, checked, duration_ms))

    async def clear_pulse(self, channel: str) -> None:
        ch = self.norm_channel(channel)
        await self.rpc("device.op.clear",
                       {"s": self._slot(), "c": CHANNEL_INDEX[ch]})

    async def send_pulse(self, channel: str, frames: list[str],
                         duration: float = 0.0, loop: bool = False) -> None:
        ch = self.norm_channel(channel)
        self.safety.check_frames(frames)
        frames = frames[:100]
        duration_ms = int((duration or len(frames) / 10) * 1000)
        await self.rpc("device.op",
                       self._operate(ch, APPEND_PULSE_DATA, frames, duration_ms))
        target = self.status.a if ch == "A" else self.status.b
        target.playing = f"{len(frames)} 帧 · {duration_ms}ms"
        self._publish_state()

    async def stop_all(self) -> None:
        await self.rpc("device.op.clear")
        await self.set_strength("A", 0)
        await self.set_strength("B", 0)

    async def ping(self) -> None:
        await self.rpc("ping")

    def pair_info(self) -> dict[str, Any]:
        cfg = self.config.data.relay
        host = cfg.advertise_host or common.lan_ip()
        tid = self.status.target_id
        return {
            "version": "v4",
            "target_id": tid,
            "ws_url": common.v4_pair_url(host, cfg.v4_port, tid) if tid else "",
            "qrcode": common.v4_qrcode(host, cfg.v4_port, tid) if tid else "",
            "slot_id": self._slot(),
            "hint": "DG-LAB 4 App → Socket 控制 → 扫描二维码",
        }

    async def disconnect(self) -> None:
        self._closed = True
        for task in (self._recv_task, self._ping_task):
            if task:
                task.cancel()
        self._recv_task = self._ping_task = None
        if self.ws:
            try:
                await self.ws.close()
            except Exception:
                pass
            self.ws = None
        self.status.peer_ids = []
        self.set_state(TransportState.DISCONNECTED, "已断开")
