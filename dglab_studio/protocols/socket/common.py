"""WebSocket / SOCKET 路线公共定义与二维码生成。

依据：
  dglab-websocket-simple/socket/v2/README.md           旧 V2/V3 SOCKET 协议
  dglab-websocket-server/README.md                     官方 V3/V4 中继服务端
  dglab-kit/src/socket/v4/types.ts                     V4 RPC 帧
"""

from __future__ import annotations

import socket as _socket
import uuid
from urllib.parse import quote

MAX_MESSAGE_LEN = 1950  # 官方：APP 会丢弃超过 1950 字符的 JSON

V3_PORT = 9999
V4_PORT = 9998

# V3 服务端 → APP 的错误码
ERROR_TEXT = {
    "200": "成功", "209": "对方客户端已断开", "210": "二维码中没有有效的 clientID",
    "211": "连接成功但服务器未下发 APP 端 ID", "400": "此 ID 已被其他客户端绑定",
    "401": "要绑定的目标客户端不存在", "402": "收信方和寄信方不是绑定关系",
    "403": "发送的内容不是标准 JSON 对象", "404": "未找到收信人（离线）",
    "405": "下发的 message 长度大于 1950", "406": "缺少 channel 字段",
    "500": "服务器内部异常",
}

# V4 业务错误码 / 关闭码
V4_CLOSE_CONTROLLER_GONE = 4000
V4_CLOSE_CONTROLLER_NOT_FOUND = 4001
V4_CLOSE_IDLE_TIMEOUT = 4002


def new_id() -> str:
    return str(uuid.uuid4())


def lan_ip() -> str:
    """探测一个可用于二维码的局域网地址。"""
    s = _socket.socket(_socket.AF_INET, _socket.SOCK_DGRAM)
    try:
        s.connect(("8.8.8.8", 80))
        return s.getsockname()[0]
    except OSError:
        return "127.0.0.1"
    finally:
        s.close()


def v3_pair_url(host: str, port: int, target_id: str, wss: bool = False) -> str:
    scheme = "wss" if wss else "ws"
    return f"{scheme}://{host}:{port}/{target_id}"


def v3_qrcode(host: str, port: int, target_id: str, wss: bool = False) -> str:
    """旧 SOCKET 二维码：必须有且仅有两个 # 分隔三段。"""
    return ("https://www.dungeon-lab.com/app-download.php#DGLAB-SOCKET#"
            + v3_pair_url(host, port, target_id, wss))


def v4_pair_url(host: str, port: int, target_id: str,
                wss: bool = False, prefix: str = "") -> str:
    scheme = "wss" if wss else "ws"
    base = f"{scheme}://{host}:{port}{prefix}"
    return f"{base}?tid={quote(target_id, safe='')}"


def v4_qrcode(host: str, port: int, target_id: str,
              wss: bool = False, prefix: str = "") -> str:
    """DG-LAB 4 App 的 V4 Socket 控制二维码。"""
    return ("https://dungeon-lab.cn/s/?v=1&action=socket&url="
            + quote(v4_pair_url(host, port, target_id, wss, prefix), safe=""))
