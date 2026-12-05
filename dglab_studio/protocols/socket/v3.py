"""SOCKET V2/V3 控制端客户端（旧协议，端口 9999）。

依据 dglab-websocket-simple/socket/v2/README.md 与
dglab-kit/src/socket/v3/index.ts：
  bind 分配 clientId / 配对成功 message=200
  type 1/2/3 强度增减与设置、type 4 直接转发 APP 指令、clientMsg 波形
  App 上报 strength-A+B+上限A+上限B 与 feedback-N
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

from .. import codec
from ..base import Transport, TransportError, registry
from ...models import TransportState
from . import common


@registry.register
class SocketV3Transport(Transport):
    key = "socket_v3"
    name = "DG-LAB App · SOCKET V2/V3 中继"
    kind = "socket"
    needs_bluetooth = False
    protocol_doc = "dglab-websocket-simple/socket/v2/README.md（旧协议，兼容郊狼 3.0）"
    note = "无需电脑蓝牙，手机 App 扫码接入；支持旧控制器"
    default_port = common.V3_PORT

    def __init__(self, bus: Any, safety: Any, config: Any) -> None:
        super().__init__(bus, safety, config)
        self.ws: Any = None
        self._recv_task: asyncio.Task | None = None
        self._hello = asyncio.Event()
        self.url = ""

    async def connect(self, url: str = "", **_: Any) -> None:
        await self.disconnect()
        self._closed = False
        cfg = self.config.data.relay
        self.url = url or cfg.external_v3_url or f"ws://127.0.0.1:{cfg.v3_port}"
        self.set_state(TransportState.CONNECTING, f"连接 {self.url}")
        try:
            self.ws = await ws_connect(self.url, max_size=None)
        except Exception as exc:
            self.set_state(TransportState.ERROR, str(exc))
            raise TransportError(f"无法连接 SOCKET 中继: {exc}") from exc
        self._hello.clear()
        self._recv_task = asyncio.create_task(self._recv_loop())
        try:
            await asyncio.wait_for(self._hello.wait(), timeout=6)
        except asyncio.TimeoutError as exc:
            raise TransportError("中继未下发 clientId") from exc
        self.set_state(TransportState.WAITING_PEER, "等待 App 扫码配对")

    async def _recv_loop(self) -> None:
        try:
            async for raw in self.ws:
                await self._handle(raw)
        except ConnectionClosed:
            pass
        except asyncio.CancelledError:
            return
        finally:
            if not self._closed:
                self.set_state(TransportState.ERROR, "中继连接已断开")
                await self.bus.emit("device.error", {"error": "SOCKET 连接断开"},
                                   source=self.key)

    async def _handle(self, raw: str) -> None:
        try:
            frame = json.loads(raw)
        except json.JSONDecodeError:
            return
        ftype = frame.get("type")
        if ftype == "bind":
            if not frame.get("targetId"):
                self.status.target_id = str(frame.get("clientId", ""))
                self._hello.set()
                await self.bus.emit("device.pair.ready",
                                    {"target_id": self.status.target_id}, source=self.key)
            elif frame.get("message") == "200":
                self.status.peer_ids = [str(frame.get("targetId", ""))]
                self.set_state(TransportState.PAIRED, "App 已接入")
                await self.bus.emit("device.paired",
                                    {"target_id": self.status.target_id,
                                     "app": self.status.peer_ids[0]}, source=self.key)
            else:
                await self.bus.emit("device.error",
                                    {"error": common.ERROR_TEXT.get(
                                        str(frame.get("message")), "配对失败")},
                                    source=self.key)
        elif ftype in ("msg", 4):
            message = str(frame.get("message", ""))
            report = codec.parse_strength_report(message)
            if report:
                self.status.a.strength = report["a"]
                self.status.b.strength = report["b"]
                self.status.a.soft_limit = report["limit_a"]
                self.status.b.soft_limit = report["limit_b"]
                self._publish_state()
            if message.startswith("feedback-"):
                await self.bus.emit("sensor.app.feedback",
                                    {"index": message.split("-")[-1]}, source=self.key)
            await self.bus.emit("device.report", {"message": message}, source=self.key)
        elif ftype == "break":
            self.status.peer_ids = []
            self.set_state(TransportState.WAITING_PEER, "App 已断开，等待重新扫码")
        elif ftype == "error":
            await self.bus.emit("device.error",
                                {"error": common.ERROR_TEXT.get(
                                    str(frame.get("message")), frame.get("message"))},
                                source=self.key)

    async def _send(self, **fields: Any) -> None:
        if not self.ws:
            raise TransportError("SOCKET 未连接")
        frame = {"clientId": self.status.target_id,
                 "targetId": self.status.peer_ids[0] if self.status.peer_ids else "",
                 **fields}
        text = json.dumps(frame, separators=(",", ":"), ensure_ascii=False)
        if len(text) > common.MAX_MESSAGE_LEN:
            raise TransportError("消息超过 1950 字符，App 会丢弃")
        await self.ws.send(text)

    async def set_strength(self, channel: str, value: int) -> None:
        ch = self.norm_channel(channel)
        checked = self.safety.check_strength(ch, value, self.status)
        await self._send(type=3, channel=1 if ch == "A" else 2,
                         strength=checked, message="set channel")
        self.set_strength_state(ch, checked)
        self._publish_state()

    async def add_strength(self, channel: str, delta: int) -> None:
        ch = self.norm_channel(channel)
        checked = self.safety.check_delta(ch, delta, self.status)
        steps = min(abs(checked), 200)
        for _ in range(steps):
            await self._send(type=2 if checked >= 0 else 1,
                             channel=1 if ch == "A" else 2, message="set channel")
        self.bump_strength_state(ch, checked)
        self._publish_state()

    async def clear_pulse(self, channel: str) -> None:
        ch = self.norm_channel(channel)
        await self._send(type=4, message=f"clear-{1 if ch == 'A' else 2}")

    async def send_pulse(self, channel: str, frames: list[str],
                         duration: float = 0.0, loop: bool = False) -> None:
        ch = self.norm_channel(channel)
        self.safety.check_frames(frames)
        seconds = duration or max(1.0, len(frames) / 10)
        # 官方限制：单条波形数组最多 100 帧（10 秒）
        payload = codec.pulse_payload(ch, frames[:100])
        await self._send(type="clientMsg", channel=ch, time=int(seconds),
                         message=payload)
        target = self.status.a if ch == "A" else self.status.b
        target.playing = f"{len(frames[:100])} 帧 · {int(seconds)}s"
        self._publish_state()

    async def stop_all(self) -> None:
        await self.clear_pulse("A")
        await self.clear_pulse("B")
        await self.set_strength("A", 0)
        await self.set_strength("B", 0)

    async def ping(self) -> None:
        return None

    def pair_info(self) -> dict[str, Any]:
        cfg = self.config.data.relay
        host = cfg.advertise_host or common.lan_ip()
        tid = self.status.target_id
        return {
            "version": "v3",
            "target_id": tid,
            "ws_url": common.v3_pair_url(host, cfg.v3_port, tid) if tid else "",
            "qrcode": common.v3_qrcode(host, cfg.v3_port, tid) if tid else "",
            "hint": "DG-LAB App → SOCKET 控制 → 扫描二维码",
        }

    async def disconnect(self) -> None:
        self._closed = True
        if self._recv_task:
            self._recv_task.cancel()
            self._recv_task = None
        if self.ws:
            try:
                await self.ws.close()
            except Exception:
                pass
            self.ws = None
        self.status.peer_ids = []
        self.set_state(TransportState.DISCONNECTED, "已断开")
