"""端到端冒烟测试（需要先启动服务：python -m dglab_studio --demo --no-browser）。

运行：python tests/smoke.py
覆盖：HTTP API、插件、AI、波形、主题、更新渠道、二维码，
以及内置 V3/V4 中继的真实 WebSocket 帧转发。
"""

from __future__ import annotations

import asyncio
import json
import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import requests

BASE = "http://127.0.0.1:8765"
PASS, FAIL = [], []


def check(name: str, cond: bool, detail: str = "") -> None:
    (PASS if cond else FAIL).append(name)
    print(("  ✓ " if cond else "  ✗ ") + name + (f"  {detail}" if detail else ""))


def get(path: str):
    r = requests.get(BASE + path, timeout=10)
    r.raise_for_status()
    return r.json() if "json" in r.headers.get("content-type", "") else r.content


def post(path: str, body: dict | None = None):
    r = requests.post(BASE + path, json=body or {}, timeout=10)
    r.raise_for_status()
    return r.json() if "json" in r.headers.get("content-type", "") else r.content


def test_http() -> None:
    print("\n[HTTP API]")
    health = get("/health")
    check("健康检查 / 8 种协议注册", health["ok"] and len(health["protocols"]) == 8,
          ",".join(health["protocols"]))

    status = get("/api/device/status")
    check("演示模式已连接", status["state"] == "paired", status["transport_key"])

    transports = get("/api/device/transports")["transports"]
    keys = {t["key"] for t in transports}
    need = {"ble_v3", "ble_v2", "ble_pawprints", "ble_civet",
            "ble_opossum", "socket_v3", "socket_v4", "mock"}
    check("全部官方协议可列举", need <= keys, f"{len(transports)} 个")
    check("无蓝牙路线存在", any(not t["needs_bluetooth"] and t["kind"] == "socket"
                            for t in transports))

    s = post("/api/device/strength", {"channel": "A", "value": 25})
    check("设置强度并受安全限制", s["a"]["strength"] == 25)
    s = post("/api/device/add", {"channel": "A", "delta": 5})
    check("相对增减强度", s["a"]["strength"] == 30)
    s = post("/api/device/strength", {"channel": "B", "value": 999})
    check("超上限自动夹紧到 100", s["b"]["strength"] == 100)

    waves = get("/api/waveforms")["waveforms"]
    check("内置波形（含官方呼吸/潮汐）", any(w["key"] == "breath" for w in waves)
          and any(w["key"] == "tide" for w in waves), f"{len(waves)} 个")

    imported = post("/api/waveforms/import-text", {
        "text": '["0A0A0A0A64646464","0A0A0A0A00000000"]',
        "filename": "unit.json",
    })
    check("导入官方 HEX 帧数组", imported["frame_count"] == 2)
    saved = post("/api/waveforms", {
        "name": "测试绘制波形",
        "frames": ["0A0A0A0A32323232"] * 4,
    })
    check("保存编辑器波形", saved["frame_count"] == 4)
    exported = requests.get(BASE + f"/api/waveforms/{saved['key']}/export?fmt=pulse",
                            timeout=10).text
    check("导出 pulse-A:[...] 格式", exported.startswith("A:["))
    check("非法波形帧被拒绝",
          requests.post(BASE + "/api/waveforms/import-text",
                        json={"text": "NOT_HEX"}).status_code == 400)

    s = post("/api/device/play", {"key": "breath", "channel": "A"})
    check("播放波形", bool(s["a"]["playing"]))

    plugins = get("/api/plugins")["plugins"]
    check("插件被发现", len(plugins) >= 2, ",".join(p["id"] for p in plugins))
    check("内置插件默认启用", any(p["id"] == "game_link" and p["enabled"] for p in plugins))
    panel = requests.get(BASE + "/api/plugins/game_link/panel", timeout=10)
    check("插件自定义面板", panel.status_code == 200 and "POST" in panel.text)
    ev = post("/api/plugins/game_link/command/event",
              {"type": "damage", "amount": 30})
    check("插件命令：游戏事件映射", ev["ok"] and ev["result"]["actions"])

    tools = get("/api/ai/tools")["tools"]
    check("MCP 风格工具集 >= 15 个", len(tools) >= 15, f"{len(tools)} 个")
    chat = post("/api/ai/chat", {"prompt": "把 A 设到 18"})
    check("离线 AI 规则引擎", any(a["tool"] == "set_strength" for a in chat["actions"]))
    chat2 = post("/api/ai/chat", {"prompt": "播放呼吸波形"})
    check("离线 AI 波形意图", any(a["tool"] == "send_wave" for a in chat2["actions"]))
    tool_call = post("/api/ai/tools/call", {"name": "get_status", "arguments": {}})
    check("MCP tools/call 结果格式", tool_call.get("isError") is False
          and "content" in tool_call)

    ai_status = get("/api/ai/status")
    check("AI 状态区分配置值 / 生效值 / 警告",
          all(k in ai_status for k in ("provider", "configured_provider",
                                       "warnings", "has_api_key", "base_url")))
    miss = post("/api/ai/test", {"base_url": "http://127.0.0.1:1/v1",
                                 "api_key": "", "model": "x"})
    expected = "API Key" if not ai_status["has_api_key"] else "连接失败"
    check("自定义 API 测试端点：异常配置明确报错",
          miss["ok"] is False and expected in miss["error"])
    unreachable = post("/api/ai/test", {"base_url": "http://127.0.0.1:1/v1",
                                        "api_key": "dummy-key", "model": "x"})
    check("自定义 API 测试端点：不可达端点返回失败",
          unreachable["ok"] is False and "连接失败" in unreachable["error"])

    # 自定义 API 端到端：本地 OpenAI 兼容 mock，验证 AI 控制真的走用户自己的端点
    hits: list[dict] = []

    class MockLLM(BaseHTTPRequestHandler):
        def do_POST(self):  # noqa: N802
            n = int(self.headers.get("Content-Length", 0))
            hits.append(json.loads(self.rfile.read(n) or b"{}"))
            out = json.dumps({"choices": [{"message": {
                "role": "assistant", "content": "",
                "tool_calls": [{"id": "1", "type": "function", "function": {
                    "name": "set_strength",
                    "arguments": '{"channel":"A","value":12}'}}]},
                "finish_reason": "tool_calls"}]}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(out)))
            self.end_headers()
            self.wfile.write(out)

        def log_message(self, *args):  # 静默
            pass

    mock_srv = HTTPServer(("127.0.0.1", 0), MockLLM)
    mock_thread = threading.Thread(target=mock_srv.serve_forever, daemon=True)
    mock_thread.start()
    try:
        base = f"http://127.0.0.1:{mock_srv.server_port}/v1"
        post("/api/ai/config", {"provider": "openai", "base_url": base,
                                "api_key": "smoke-test-key", "model": "mock-model"})
        check("自定义 API 配置后立即生效",
              get("/api/ai/status")["provider"] == "openai")
        custom_chat = post("/api/ai/chat", {"prompt": "把 A 设到 12"})
        check("自定义 API 驱动工具调用",
              bool(hits) and any(a["tool"] == "set_strength"
                                 for a in custom_chat["actions"]))
        check("自定义 API 请求携带 tools 与自定义模型",
              bool(hits) and hits[-1].get("model") == "mock-model"
              and hits[-1].get("tool_choice") == "auto"
              and any(t.get("function", {}).get("name") == "set_strength"
                      for t in hits[-1].get("tools", [])))
    finally:
        post("/api/ai/config", {"provider": "local", "base_url": "", "model": ""})
        mock_srv.shutdown()
        mock_srv.server_close()
        mock_thread.join(timeout=2)

    cfg = get("/api/config")
    check("配置脱敏（不返回密钥）", cfg["ai"]["api_key"] in ("", "***"))
    post("/api/config", {"theme": {"accent": "#ff8800"}})
    check("主题色可自定义", get("/api/config")["theme"]["accent"] == "#ff8800")
    post("/api/config", {"theme": {"accent": "#6c8cff"}})

    upd = get("/api/update/info")
    check("默认不检查更新", upd["check_on_startup"] is False
          and upd["startup_policy"]["skipped"])
    check("更新渠道可配置", "repo" in upd and "channel" in upd)

    qr = requests.get(BASE + "/api/qr.png?data=test", timeout=10)
    check("二维码生成", qr.status_code == 200 and qr.content[:8] == b"\x89PNG\r\n\x1a\n")

    s = post("/api/device/program/start", {"mode": "ramp", "params": {"interval": 0.3}})
    check("程序化模式启动", s["program"]["running"])
    post("/api/device/program/stop")

    s = post("/api/device/estop", {"engage": True})
    check("急停触发", s["safety"]["estop"] and s["a"]["strength"] == 0)
    s = post("/api/device/estop", {"engage": False})
    check("解除急停", not s["safety"]["estop"])


async def _recv(ws, timeout: float = 3.0) -> dict:
    return json.loads(await asyncio.wait_for(ws.recv(), timeout))


async def _recv_until(ws, predicate, maxn: int = 5) -> dict:
    """跳过初始 bind / heartbeat 等帧，直到满足条件。"""
    last = {}
    for _ in range(maxn):
        last = await _recv(ws)
        if predicate(last):
            return last
    return last


async def test_relay_v4() -> None:
    print("\n[V4 中继真实帧]")
    from websockets.asyncio.client import connect
    async with connect("ws://127.0.0.1:9998") as controller:
        hello = await _recv(controller)
        check("V4 hello 分配 controllerId", hello["type"] == "hello"
              and bool(hello.get("clientId")), hello.get("clientId", "")[:8])
        cid = hello["clientId"]
        async with connect(f"ws://127.0.0.1:9998?tid={cid}") as app:
            attached = await _recv(controller)
            check("App 接入通知 client_attached", attached["type"] == "client_attached")
            app_hello = await _recv(app)
            check("App 收到 controller_attached",
                  app_hello["type"] == "controller_attached")
            app_id = attached["clientId"]
            await controller.send(json.dumps({
                "type": "message", "clientId": app_id,
                "data": {"t": "req", "reqId": "1", "m": "device.op",
                         "data": {"t": 7, "v": 20, "c": 0, "s": "slot"}},
            }))
            got = await _recv(app)
            check("控制器 RPC 透传到 App", got["type"] == "message"
                  and got["data"]["m"] == "device.op")
            await app.send(json.dumps({
                "type": "message",
                "data": {"t": "resp", "reqId": "1", "result": {"ok": True}},
            }))
            resp = await _recv(controller)
            check("App 响应回传并补 clientId", resp["type"] == "message"
                  and resp.get("clientId") == app_id
                  and resp["data"]["t"] == "resp")
            await controller.send(json.dumps({"type": "ping"}))
            pong = await _recv(controller)
            check("V4 ping/pong", pong["type"] == "pong")


async def test_relay_v3() -> None:
    print("\n[V3 中继真实帧（旧协议）]")
    from websockets.asyncio.client import connect
    async with connect("ws://127.0.0.1:9999") as controller:
        bind = await _recv(controller)
        check("V3 bind 分配 clientId", bind["type"] == "bind"
              and bind.get("message") == "targetId")
        cid = bind["clientId"]
        async with connect(f"ws://127.0.0.1:9999/{cid}") as app:
            # 服务端先给 App 分配 targetId（初始 bind），再广播配对成功(200)
            ok_a = await _recv_until(app, lambda m: m.get("message") == "200")
            ok_c = await _recv_until(controller, lambda m: m.get("message") == "200")
            check("扫码自动配对成功 (200)", ok_c.get("message") == "200"
                  and ok_a.get("message") == "200")
            await controller.send(json.dumps({
                "type": 3, "channel": 1, "strength": 35,
                "message": "set channel", "clientId": cid,
            }))
            strength = await _recv(app)
            check("type:3 转成 strength-1+2+35 给 App",
                  strength.get("message") == "strength-1+2+35",
                  strength.get("message"))
            await controller.send(json.dumps({
                "type": 4, "message": "clear-1", "clientId": cid,
            }))
            cleared = await _recv(app)
            check("type:4 直接转发 clear-1", cleared.get("message") == "clear-1")
            await app.send(json.dumps({
                "type": "msg", "message": "strength-11+7+100+35",
                "clientId": cid, "targetId": "app",
            }))
            report = await _recv(controller)
            check("App 强度上报转发给控制器",
                  report.get("message") == "strength-11+7+100+35")


async def test_socket_transport() -> None:
    print("\n[SOCKET V4 控制端]")
    from websockets.asyncio.client import connect
    post("/api/device/connect", {"transport": "socket_v4"})
    async with connect("ws://127.0.0.1:9998?tid=nonexistent") as probe:
        # 该连接会被 4001 关闭，仅用于确认服务端运行；随后检查我们的控制器状态
        pass
    status = get("/api/device/status")
    check("软件 V4 控制器连上中继并等待配对",
          status["state"] == "waiting_peer" and bool(status["target_id"]),
          status["state"])
    post("/api/device/connect", {"transport": "mock"})


def main() -> int:
    try:
        test_http()
        asyncio.run(test_relay_v4())
        asyncio.run(test_relay_v3())
        asyncio.run(test_socket_transport())
    except Exception as exc:
        print(f"\n运行异常: {exc}")
        FAIL.append("未捕获异常: " + str(exc))
    print(f"\n通过 {len(PASS)} 项，失败 {len(FAIL)} 项")
    if FAIL:
        print("失败项：" + ", ".join(FAIL))
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
