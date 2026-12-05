"""AI 控制 API：自然语言指令 + MCP 工具调用端点。"""

from __future__ import annotations

from typing import Any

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
    patch = {k: body[k] for k in ("provider", "base_url", "api_key", "model",
                                  "allow_control", "max_strength") if k in body}
    # 空字符串表示不修改密钥（前端用 *** 占位）
    if patch.get("api_key") in ("***", ""):
        patch.pop("api_key", None)
    context().config.update({"ai": patch})
    context().agent.reload_provider()
    return context().agent.as_dict()
