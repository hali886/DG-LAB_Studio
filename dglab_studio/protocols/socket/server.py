"""内置 WebSocket 中继服务端（V3 旧协议 + V4 新协议）。

这是「电脑没有蓝牙」时的主路线：软件作为控制方连本机中继，
DG-LAB 手机 App 扫码接入中继，由 App 通过蓝牙连接设备。

实现依据官方 dglab-websocket-server 的 v3-server.ts / v4-server.ts
以及 dglab-websocket-simple/socket/v2/README.md 的消息规范。
"""

from __future__ import annotations

import asyncio
import json
from typing import Any
from urllib.parse import parse_qs

try:  # websockets >= 14
    from websockets.asyncio.server import serve
except ImportError:  # pragma: no cover - 兼容旧版
    from websockets import serve  # type: ignore
from websockets.exceptions import ConnectionClosed

from .. import codec
from . import common


def _request_path(ws: Any, path: str | None) -> str:
    if path:
        return path
    request = getattr(ws, "request", None)
    return (getattr(request, "path", "") or "") if request else ""


async def _send(ws: Any, payload: dict[str, Any]) -> bool:
    try:
        text = json.dumps(payload, separators=(",", ":"), ensure_ascii=False)
        if len(text) > common.MAX_MESSAGE_LEN:
            return False
        await ws.send(text)
        return True
    except (ConnectionClosed, RuntimeError):
        return False


class RelayBase:
    version = ""

    def __init__(self, bus: Any, config: Any) -> None:
        self.bus = bus
        self.config = config
        self._heartbeat_task: asyncio.Task | None = None

    async def emit(self, topic: str, data: dict[str, Any]) -> None:
        await self.bus.emit(f"relay.{self.version}.{topic}", data, source="relay")

    async def start_heartbeat(self, interval: float) -> None:
        self._heartbeat_task = asyncio.create_task(self._heartbeat(interval))

    async def _heartbeat(self, interval: float) -> None:
        while True:
            await asyncio.sleep(interval)
            for ws in list(self.all_connections()):
                await _send(ws, {"type": "heartbeat", "message": "200"})

    def all_connections(self) -> list[Any]:
        return []

    async def stop(self) -> None:
        if self._heartbeat_task:
            self._heartbeat_task.cancel()
            self._heartbeat_task = None


class V3Relay(RelayBase):
    """旧 SOCKET 协议（端口 9999）：bind 配对、强度/波形指令转换、状态上报。"""

    version = "v3"

    def __init__(self, bus: Any, config: Any) -> None:
        super().__init__(bus, config)
        self.clients: dict[str, Any] = {}       # id -> ws
        self.pair: dict[str, str] = {}          # controller -> app
        self.reverse: dict[str, str] = {}       # app -> controller
        self.pulse_tasks: dict[tuple[str, str], asyncio.Task] = {}

    def all_connections(self) -> list[Any]:
        return list(self.clients.values())

    async def handler(self, ws: Any, path: str | None = None) -> None:
        cid = common.new_id()
        self.clients[cid] = ws
        await _send(ws, {"type": "bind", "clientId": cid,
                         "targetId": "", "message": "targetId"})
        await self.emit("connected", {"clientId": cid, "role": "unknown"})

        # App 扫码时 URL 路径里带控制方 clientId，直接建立配对
        peer = _request_path(ws, path).strip("/")
        if peer and peer in self.clients and peer != cid:
            await self.bind(controller=peer, app=cid)

        try:
            async for raw in ws:
                await self.on_message(cid, raw)
        except ConnectionClosed:
            pass
        finally:
            await self.on_close(cid)

    async def bind(self, controller: str, app: str) -> None:
        ws_c = self.clients.get(controller)
        ws_a = self.clients.get(app)
        if not ws_c or not ws_a:
            await self._error(app, "401")
            return
        if controller in self.pair or app in self.reverse:
            await self._error(app, "400")
            return
        self.pair[controller] = app
        self.reverse[app] = controller
        frame = {"type": "bind", "clientId": controller,
                 "targetId": app, "message": "200"}
        await _send(ws_c, frame)
        await _send(ws_a, frame)
        await self.emit("paired", {"controller": controller, "app": app})

    async def _error(self, target: str, code: str) -> None:
        ws = self.clients.get(target)
        if ws:
            await _send(ws, {"type": "error", "clientId": target, "targetId": "",
                             "message": code})
        await self.emit("error", {"code": code,
                                  "text": common.ERROR_TEXT.get(code, code),
                                  "clientId": target})

    async def on_message(self, cid: str, raw: str) -> None:
        if len(raw) > common.MAX_MESSAGE_LEN:
            await self._error(cid, "405")
            return
        try:
            frame = json.loads(raw)
        except json.JSONDecodeError:
            await self._error(cid, "403")
            return
        if not isinstance(frame, dict):
            await self._error(cid, "403")
            return

        ftype = frame.get("type")

        # 显式 bind 请求：App 用 targetId 指定控制方
        if ftype == "bind" and frame.get("message") != "200":
            target = str(frame.get("targetId") or "")
            if target in self.clients and target != cid:
                await self.bind(controller=target, app=cid)
            return
        if ftype == "heartbeat":
            return

        is_controller = cid in self.pair
        is_app = cid in self.reverse
        if not is_controller and not is_app:
            await self._error(cid, "402")
            return

        if is_controller:
            await self.from_controller(cid, frame)
        else:
            await self.from_app(cid, frame)

    async def from_controller(self, controller: str, frame: dict[str, Any]) -> None:
        app = self.pair.get(controller)
        if not app:
            return
        ftype = frame.get("type")
        if isinstance(ftype, str) and ftype.isdigit():
            ftype = int(ftype)
        channel = frame.get("channel")
        if ftype in (1, 2, 3):
            ch = "A" if str(channel) in ("A", "a", "1", 1) else "B"
            mode, value = {1: (0, 1), 2: (1, 1), 3: (2, frame.get("strength", 0))}[ftype]
            if "channel" not in frame:
                await self._error(controller, "406")
                return
            await self.to_app(controller, codec.strength_command(ch, mode, value))
        elif ftype == 4:
            # 官方：message 内容直接作为 APP 指令转发（clear-1 / clear-2）
            await self.to_app(controller, str(frame.get("message", "")))
        elif ftype == "clientMsg":
            await self.start_pulse(controller, str(channel or "A"),
                                   str(frame.get("message", "")),
                                   float(frame.get("time", 5) or 5))
        else:
            await self.to_app(controller, str(frame.get("message", "")))

    async def from_app(self, app: str, frame: dict[str, Any]) -> None:
        controller = self.reverse.get(app)
        if not controller:
            return
        message = frame.get("message", "")
        if not isinstance(message, str):
            message = json.dumps(message, ensure_ascii=False)
        await _send(self.clients[controller], {
            "type": "msg", "clientId": controller, "targetId": app,
            "message": message,
        })
        await self.emit("report", {"message": message[:120], "app": app})

    async def to_app(self, controller: str, message: str) -> None:
        app = self.pair.get(controller)
        if not app or app not in self.clients:
            await self._error(controller, "404")
            return
        await _send(self.clients[app], {
            "type": "msg", "clientId": controller, "targetId": app,
            "message": message,
        })

    async def start_pulse(self, controller: str, channel: str,
                          message: str, duration: float) -> None:
        try:
            ch, frames = codec.parse_pulse_payload(message)
        except (ValueError, json.JSONDecodeError):
            await self.emit("error", {"code": "pulse", "text": "波形数据解析失败"})
            return
        key = (controller, ch)
        old = self.pulse_tasks.get(key)
        if old:
            old.cancel()
        await self.to_app(controller, f"clear-{1 if ch == 'A' else 2}")
        self.pulse_tasks[key] = asyncio.create_task(
            self._pump_pulse(controller, ch, frames, duration))

    async def _pump_pulse(self, controller: str, channel: str,
                          frames: list[str], duration: float) -> None:
        """每包 10 帧（1 秒数据），按 1 秒间隔发给 App，结束后通知控制方。"""
        total = max(1, int(duration * 10))
        if not frames:
            return
        stream = (frames * ((total // len(frames)) + 1))[:total]
        try:
            for i in range(0, len(stream), 10):
                chunk = stream[i:i + 10]
                await self.to_app(controller,
                                  f"pulse-{channel}:{json.dumps(chunk, separators=(',', ':'))}")
                await asyncio.sleep(1.0)
            app = self.pair.get(controller)
            ws = self.clients.get(controller)
            if ws:
                await _send(ws, {"type": "notify", "clientId": controller,
                                 "targetId": app or "", "message": "发送完毕"})
            await self.emit("pulse_done", {"controller": controller, "channel": channel})
        except asyncio.CancelledError:
            pass
        finally:
            self.pulse_tasks.pop((controller, channel), None)

    async def on_close(self, cid: str) -> None:
        self.clients.pop(cid, None)
        if cid in self.pair:
            app = self.pair.pop(cid)
            self.reverse.pop(app, None)
            await self.emit("break", {"controller": cid, "app": app})
            ws = self.clients.get(app)
            if ws:
                await _send(ws, {"type": "break", "clientId": cid,
                                 "targetId": app, "message": "209"})
        elif cid in self.reverse:
            controller = self.reverse.pop(cid)
            self.pair.pop(controller, None)
            ws = self.clients.get(controller)
            if ws:
                await _send(ws, {"type": "break", "clientId": controller,
                                 "targetId": cid, "message": "209"})
            await self.emit("break", {"controller": controller, "app": cid})
        for key, task in list(self.pulse_tasks.items()):
            if key[0] == cid:
                task.cancel()
        await self.emit("disconnected", {"clientId": cid})

    def stats(self) -> dict[str, Any]:
        return {"clients": len(self.clients), "pairs": len(self.pair),
                "controllers": list(self.pair)}


class V4Relay(RelayBase):
    """新 V4 协议（端口 9998）：hello / client_attached / message 转发 / RPC 透传。

    服务端只处理外层 type / clientId / data，不解析设备指令（官方设计）。
    """

    version = "v4"

    def __init__(self, bus: Any, config: Any) -> None:
        super().__init__(bus, config)
        self.controllers: dict[str, Any] = {}
        self.apps: dict[str, Any] = {}
        self.owner: dict[str, str] = {}   # app -> controller

    def all_connections(self) -> list[Any]:
        return list(self.controllers.values()) + list(self.apps.values())

    async def handler(self, ws: Any, path: str | None = None) -> None:
        raw_path = _request_path(ws, path)
        base, _, query = raw_path.partition("?")
        tid = parse_qs(query).get("tid", [None])[0]

        app_id: str | None = None
        controller_id: str | None = None
        if tid:
            if tid not in self.controllers:
                await ws.close(common.V4_CLOSE_CONTROLLER_NOT_FOUND,
                               "controller_not_found")
                return
            app_id = common.new_id()
            controller_id = tid
            self.apps[app_id] = ws
            self.owner[app_id] = controller_id
            await _send(ws, {"type": "controller_attached", "clientId": controller_id})
            await _send(self.controllers[controller_id],
                        {"type": "client_attached", "clientId": app_id})
            await self.emit("paired", {"controller": controller_id, "app": app_id})
        else:
            controller_id = common.new_id()
            self.controllers[controller_id] = ws
            await _send(ws, {"type": "hello", "clientId": controller_id})
            await self.emit("connected", {"clientId": controller_id, "role": "controller"})

        try:
            async for raw in ws:
                await self.on_message(controller_id, app_id, raw)
        except ConnectionClosed:
            pass
        finally:
            await self.on_close(controller_id, app_id)

    async def on_message(self, controller_id: str | None, app_id: str | None,
                         raw: str) -> None:
        try:
            frame = json.loads(raw)
        except json.JSONDecodeError:
            return
        if not isinstance(frame, dict):
            return
        ftype = frame.get("type")
        if ftype == "ping":
            ws = self.controllers.get(controller_id or "") or self.apps.get(app_id or "")
            if ws:
                await _send(ws, {"type": "pong"})
            return
        if ftype == "heartbeat":
            return
        if ftype != "message":
            return

        data = frame.get("data")
        if app_id:
            # App → 控制器：补上来源 clientId
            owner = self.owner.get(app_id)
            ws = self.controllers.get(owner or "")
            if ws:
                await _send(ws, {"type": "message", "clientId": app_id, "data": data})
            await self.emit("upstream", {"app": app_id, "bytes": len(raw)})
        else:
            # 控制器 → 指定 App
            target = frame.get("clientId")
            ws = self.apps.get(target or "")
            if not ws:
                await self._error(controller_id, "client_not_found")
                return
            await _send(ws, {"type": "message", "data": data})
            await self.emit("downstream", {"controller": controller_id,
                                           "app": target, "bytes": len(raw)})

    async def _error(self, controller: str | None, code: str) -> None:
        ws = self.controllers.get(controller or "")
        if ws:
            await _send(ws, {"type": "error", "code": code})
        await self.emit("error", {"code": code, "controller": controller})

    async def on_close(self, controller_id: str | None, app_id: str | None) -> None:
        if app_id:
            self.apps.pop(app_id, None)
            owner = self.owner.pop(app_id, None)
            ws = self.controllers.get(owner or "")
            if ws:
                await _send(ws, {"type": "client_disconnected", "clientId": app_id})
            await self.emit("disconnected", {"app": app_id, "controller": owner})
        elif controller_id:
            self.controllers.pop(controller_id, None)
            for aid, owner in list(self.owner.items()):
                if owner == controller_id:
                    self.owner.pop(aid, None)
                    ws = self.apps.pop(aid, None)
                    if ws:
                        await ws.close(common.V4_CLOSE_CONTROLLER_GONE,
                                       "controller_disconnected")
            await self.emit("disconnected", {"controller": controller_id})

    def stats(self) -> dict[str, Any]:
        return {"controllers": len(self.controllers), "apps": len(self.apps),
                "attached": len(self.owner)}


class RelayServer:
    """同时提供 V3(9999) 与 V4(9998) 两个中继端口。"""

    def __init__(self, bus: Any, config: Any) -> None:
        self.bus = bus
        self.config = config
        self.v3 = V3Relay(bus, config)
        self.v4 = V4Relay(bus, config)
        self._servers: list[Any] = []
        self.running = False

    async def start(self) -> None:
        if self.running:
            return
        cfg = self.config.data.relay
        if not cfg.enabled:
            return
        self._servers.append(await serve(self.v3.handler, cfg.host, cfg.v3_port))
        self._servers.append(await serve(self.v4.handler, cfg.host, cfg.v4_port))
        await self.v3.start_heartbeat(60)
        await self.v4.start_heartbeat(30)
        self.running = True
        await self.bus.emit("relay.started",
                            {"v3_port": cfg.v3_port, "v4_port": cfg.v4_port},
                            source="relay")

    async def stop(self) -> None:
        await self.v3.stop()
        await self.v4.stop()
        for server in self._servers:
            server.close()
            await server.wait_closed()
        self._servers.clear()
        self.running = False

    def stats(self) -> dict[str, Any]:
        cfg = self.config.data.relay
        return {"running": self.running,
                "v3": {"port": cfg.v3_port, **self.v3.stats()},
                "v4": {"port": cfg.v4_port, **self.v4.stats()}}
