"""AI 控制 API：自然语言指令 + MCP 工具调用端点 + 自定义 API 连通性测试。"""

from __future__ import annotations

import asyncio
import time
from typing import Any

import requests
from fastapi import APIRouter, Body, HTTPException

from .deps import context

router = APIRouter(prefix="/api/ai", tags=["ai"])


@router.get("/status")
async def ai_status() -> dict[str, Any]:
    return context().agent.as_dict()


@router.get("/tools")
async def list_tools() -> dict[str, Any]:
    """MCP server 的 tools/list 数据源。"""
    return {"tools": context().tools.list_tools()}


@router.post("/tools/call")
async def call_tool(body: dict[str, Any] = Body(...)) -> dict[str, Any]:
    """MCP server 的 tools/call 端点，返回 MCP 风格结果。"""
    name = body.get("name")
    if not name:
        raise HTTPException(400, "缺少 name")
    return await context().tools.call(name, body.get("arguments") or {})


@router.post("/chat")
async def chat(body: dict[str, Any] = Body(...)) -> dict[str, Any]:
    prompt = str(body.get("prompt", ""))
    return await context().agent.run(prompt)


@router.get("/history")
async def history() -> dict[str, Any]:
    return {"history": context().agent.history[-30:]}


@router.post("/config")
async def configure(body: dict[str, Any] = Body(...)) -> dict[str, Any]:
    if "provider" in body and body["provider"] not in ("local", "openai"):
        raise HTTPException(400, "provider 只能是 local 或 openai")
    patch = {k: body[k] for k in ("provider", "base_url", "api_key", "model",
                                  "allow_control", "max_strength") if k in body}
    # 空字符串 / 占位符表示不修改密钥（前端用 *** 占位）
    if patch.get("api_key") in ("***", ""):
        patch.pop("api_key", None)
    context().config.update({"ai": patch})
    context().agent.reload_provider()
    result = context().agent.as_dict()
    result["ok"] = True
    return result


@router.post("/test")
async def test_connection(body: dict[str, Any] = Body(default={})) -> dict[str, Any]:
    """用自定义 API 端点发一次最小请求，验证连通性与 function calling 支持。

    ``base_url`` / ``api_key`` / ``model`` 可由请求体临时覆盖，仅用于本次测试，
    不改动、也不持久化当前配置。``api_key`` 留空或传 ``***`` 时沿用内存中
    已配置的密钥。注意：会向目标端点发起一次真实请求，可能产生少量费用。
    """
    from ..ai.providers import DEFAULT_BASE_URL, DEFAULT_MODEL

    ai = context().config.data.ai
    base_url = str(body.get("base_url") or ai.base_url or DEFAULT_BASE_URL).rstrip("/")
    key = str(body.get("api_key") or "")
    if key in ("***", ""):
        key = ai.api_key
    model = str(body.get("model") or ai.model or DEFAULT_MODEL)
    if not key:
        return {"ok": False, "base_url": base_url, "model": model,
                "error": "缺少 API Key：请填写后重试，或先保存配置"}

    payload: dict[str, Any] = {
        "model": model,
        "messages": [{"role": "user", "content": "ping"}],
        "tools": [{"type": "function", "function": {
            "name": "get_status", "description": "查询设备状态",
            "parameters": {"type": "object", "properties": {}},
        }}],
        "tool_choice": "auto",
    }
    url = f"{base_url}/chat/completions"
    headers = {"Authorization": f"Bearer {key}",
               "Content-Type": "application/json"}

    def _post() -> tuple[Any, float]:
        started = time.perf_counter()
        resp = requests.post(url, json=payload, headers=headers, timeout=20)
        return resp, (time.perf_counter() - started) * 1000

    try:
        resp, elapsed = await asyncio.to_thread(_post)
    except Exception as exc:
        return {"ok": False, "base_url": base_url, "model": model,
                "error": f"连接失败：{exc}"}

    if resp.status_code != 200:
        detail = resp.text[:300]
        hint = ""
        if resp.status_code in (400, 404, 422) and "tool" in detail.lower():
            hint = "该端点可能不支持 tools / function calling，AI 控制将无法调用工具。"
        return {"ok": False, "base_url": base_url, "model": model,
                "error": f"HTTP {resp.status_code}: {detail}", "hint": hint}
    try:
        data = resp.json()
    except ValueError:
        return {"ok": False, "base_url": base_url, "model": model,
                "error": "响应不是合法 JSON，该地址可能不是 OpenAI 兼容端点"}

    choice = (data.get("choices") or [{}])[0]
    message = choice.get("message") or {}
    return {
        "ok": True,
        "base_url": base_url,
        "model": model,
        "latency_ms": round(elapsed, 1),
        "tools_accepted": True,  # 带 tools 的请求已被接受
        "reply": str(message.get("content") or "")[:120],
        "has_tool_calls": bool(message.get("tool_calls")),
        "finish_reason": choice.get("finish_reason"),
    }
