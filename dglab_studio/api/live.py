"""实时事件流与二维码。"""

from __future__ import annotations

import asyncio
import io

from fastapi import APIRouter, Query, WebSocket, WebSocketDisconnect
from fastapi.responses import Response

from .deps import context

router = APIRouter(tags=["live"])


@router.websocket("/api/live")
async def live(websocket: WebSocket) -> None:
    await websocket.accept()
    bus = context().bus
    queue = bus.stream()
    try:
        await websocket.send_json({"topic": "hello", "data": context().controller.status()})
        while True:
            try:
                event = await asyncio.wait_for(queue.get(), timeout=15)
            except asyncio.TimeoutError:
                await websocket.send_json({"topic": "ping", "data": {}})
                continue
            await websocket.send_json(event)
    except (WebSocketDisconnect, RuntimeError, ConnectionError):
        pass
    finally:
        bus.unstream(queue)


@router.get("/api/events")
async def history(limit: int = Query(100, ge=1, le=300)) -> dict:
    return {"events": context().bus.history(limit)}


@router.get("/api/qr.png")
async def qr_png(data: str = Query("", max_length=2000)) -> Response:
    """生成配对二维码（qrcode + Pillow），供手机 App 扫码。"""
    if not data:
        data = "https://github.com/dungeonlab-open"
    try:
        import qrcode
        img = qrcode.make(data, box_size=8, border=2)
        buf = io.BytesIO()
        img.save(buf, format="PNG")
        return Response(buf.getvalue(), media_type="image/png")
    except ImportError:
        return Response("qrcode 未安装", status_code=503, media_type="text/plain")
