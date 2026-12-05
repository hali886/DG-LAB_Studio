#!/usr/bin/env python3
"""MCP (Model Context Protocol) stdio 桥 —— 让 Claude Desktop / Claude Code
等 AI 客户端直接控制本软件。

用法（先启动 DG-LAB Studio，再在 MCP 客户端里配置）：

    {
      "mcpServers": {
        "dglab-studio": {
          "command": "python",
          "args": ["/绝对路径/dglab-studio/mcp_server.py"]
        }
      }
    }

本进程只做 stdio JSON-RPC ↔ Studio HTTP API 的转发：
    tools/list  -> GET  /api/ai/tools
    tools/call  -> POST /api/ai/tools/call
设备访问统一走 Studio 内的 SafetyGuard，不会绕过安全限制。
"""

from __future__ import annotations

import json
import os
import sys
import urllib.error
import urllib.request

BASE_URL = os.environ.get("DG_STUDIO_URL", "http://127.0.0.1:8765").rstrip("/")
SERVER_INFO = {"name": "dglab-studio", "version": "0.1.0"}


def http(path: str, payload: dict | None = None) -> dict:
    url = BASE_URL + path
    data = json.dumps(payload or {}).encode("utf-8") if payload is not None else None
    req = urllib.request.Request(
        url, data=data,
        headers={"Content-Type": "application/json"},
        method="POST" if data is not None else "GET",
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        return {"error": f"HTTP {exc.code}: {exc.read().decode('utf-8', 'ignore')[:300]}"}
    except Exception as exc:
        return {"error": f"无法连接 Studio ({BASE_URL}): {exc}"}


def handle(req: dict) -> dict | None:
    method = req.get("method", "")
    params = req.get("params") or {}
    if method == "initialize":
        return {
            "protocolVersion": params.get("protocolVersion", "2024-11-05"),
            "capabilities": {"tools": {"listChanged": False}},
            "serverInfo": SERVER_INFO,
        }
    if method.startswith("notifications/") or method == "initialized":
        return None
    if method == "ping":
        return {}
    if method == "tools/list":
        data = http("/api/ai/tools")
        if "error" in data:
            return {"tools": [], "_error": data["error"]}
        return {"tools": data.get("tools", [])}
    if method == "tools/call":
        name = params.get("name", "")
        arguments = params.get("arguments") or {}
        data = http("/api/ai/tools/call", {"name": name, "arguments": arguments})
        if "error" in data:
            return {"content": [{"type": "text", "text": data["error"]}],
                    "isError": True}
        return data
    if method == "resources/list":
        return {"resources": []}
    if method == "prompts/list":
        return {"prompts": []}
    return {"error": f"未知方法: {method}"}


def main() -> None:
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            req = json.loads(line)
        except json.JSONDecodeError:
            continue
        result = handle(req)
        if result is None:
            continue
        response = {"jsonrpc": "2.0", "id": req.get("id"), "result": result}
        sys.stdout.write(json.dumps(response, ensure_ascii=False) + "\n")
        sys.stdout.flush()


if __name__ == "__main__":
    main()
