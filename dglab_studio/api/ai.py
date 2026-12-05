"""AI 控制 API：对话、MCP 工具、自定义 API、模型自动发现与人设（v0.2.5）。

v0.2.5 新增：
* ``GET  /api/ai/catalog``   厂商预设、内置人设、上下文档位
* ``GET  /api/ai/models``    缓存的模型列表
* ``POST /api/ai/models``    填入 Token 后自动拉取模型（只读，不改 provider）
* ``GET/POST/DELETE /api/ai/personas*``  自定义 AI 人设
* ``POST /api/ai/chat``      支持前端传入 history（多会话上下文）
* ``POST /api/ai/config``    支持人设、上下文轮数、回复多样性、模型缓存
"""

from __future__ import annotations

import asyncio
import time
import uuid
from typing import Any

import requests
from fastapi import APIRouter, Body, HTTPException

from .deps import context

router = APIRouter(prefix="/api/ai", tags=["ai"])


@router.get("/status")
async def ai_status() -> dict[str, Any]:
    return context().agent.as_dict()


@router.get("/catalog")
async def ai_catalog() -> dict[str, Any]:
    """设置界面初始化用：厂商预设、内置人设、上下文档位。"""
    from ..ai.catalog import MODEL_PROVIDERS, PERSONA_PRESETS

    ai = context().config.data.ai
    return {
        "providers": MODEL_PROVIDERS,
        "persona_presets": PERSONA_PRESETS,
        "custom_personas": list(getattr(ai, "personas", []) or []),
        "context_choices": [0, 3, 5, 10, 20],
    }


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
    history = body.get("history")
    if history is not None and not isinstance(history, list):
        raise HTTPException(400, "history 必须是数组")
    # 限制上下文长度，避免前端传超大数组
    if isinstance(history, list):
        history = history[-20:]
    return await context().agent.run(prompt, history)


@router.get("/history")
async def history() -> dict[str, Any]:
    return {"history": context().agent.history[-30:]}


@router.post("/config")
async def configure(body: dict[str, Any] = Body(...)) -> dict[str, Any]:
    if "provider" in body and body["provider"] not in ("local", "openai"):
        raise HTTPException(400, "provider 只能是 local 或 openai")
    allowed = ("provider", "base_url", "api_key", "model", "allow_control",
               "max_strength", "provider_preset", "persona", "persona_text",
               "context_rounds", "temperature", "models", "models_source")
    patch = {k: body[k] for k in allowed if k in body}
    # 空字符串 / 占位符表示不修改密钥（前端用 *** 占位）
    if patch.get("api_key") in ("***", ""):
        patch.pop("api_key", None)
    if "context_rounds" in patch:
        try:
            patch["context_rounds"] = max(0, min(20, int(patch["context_rounds"])))
        except (TypeError, ValueError) as exc:
            raise HTTPException(400, "context_rounds 无效") from exc
    if "temperature" in patch:
        try:
            patch["temperature"] = max(0.0, min(2.0, float(patch["temperature"])))
        except (TypeError, ValueError) as exc:
            raise HTTPException(400, "temperature 无效") from exc
    if "models" in patch:
        if not isinstance(patch["models"], list):
            raise HTTPException(400, "models 必须是数组")
        patch["models"] = [str(x) for x in patch["models"][:300]]
    if "persona_text" in patch:
        patch["persona_text"] = str(patch["persona_text"])[:4000]
    context().config.update({"ai": patch})
    context().agent.reload_provider()
    result = context().agent.as_dict()
    result["ok"] = True
    return result


# ---- 模型自动发现 -------------------------------------------------
@router.get("/models")
async def cached_models() -> dict[str, Any]:
    from ..ai.catalog import MODEL_PROVIDERS

    ai = context().config.data.ai
    models = list(getattr(ai, "models", []) or [])
    return {"ok": True, "models": models, "count": len(models),
            "models_source": getattr(ai, "models_source", ""),
            "providers": MODEL_PROVIDERS}


@router.post("/models")
async def discover_models(body: dict[str, Any] = Body(default={})) -> dict[str, Any]:
    """输入 API Token 后自动获取模型列表。

    只向目标端点发起一次只读的 ``GET /models``，不改动 provider、不保存密钥。
    成功时把模型列表缓存进配置，方便用户下次直接选择。
    """
    from ..ai.catalog import fetch_models

    ai = context().config.data.ai
    base_url = str(body.get("base_url") or ai.base_url or "").rstrip("/")
    key = str(body.get("api_key") or "")
    if key in ("***", ""):
        key = ai.api_key
    result = await asyncio.to_thread(fetch_models, base_url, key)
    result["base_url"] = base_url
    if result.get("ok"):
        context().config.update({"ai": {
            "models": result.get("models", []),
            "models_source": result.get("url", ""),
        }})
    return result


# ---- 自定义 AI 人设 -----------------------------------------------
@router.get("/personas")
async def list_personas() -> dict[str, Any]:
    from ..ai.catalog import PERSONA_PRESETS, resolve_persona

    ai = context().config.data.ai
    prompt, name = resolve_persona(ai)
    return {"presets": PERSONA_PRESETS,
            "custom": list(getattr(ai, "personas", []) or []),
            "current": getattr(ai, "persona", "default"),
            "current_name": name,
            "persona_text": getattr(ai, "persona_text", ""),
            "prompt": prompt}


@router.post("/personas")
async def save_persona(body: dict[str, Any] = Body(...)) -> dict[str, Any]:
    """新增或更新一个自定义人设。传 id 为更新，不传为新增。"""
    name = str(body.get("name") or "").strip()[:24]
    prompt = str(body.get("prompt") or "").strip()[:4000]
    if not name or not prompt:
        raise HTTPException(400, "请填写人设名称与 Prompt")
    ai = context().config.data.ai
    personas = [dict(p) for p in (getattr(ai, "personas", []) or [])
                if isinstance(p, dict)]
    pid = str(body.get("id") or "").strip()
    if pid:
        item = next((p for p in personas if p.get("id") == pid), None)
        if not item:
            raise HTTPException(404, "人设不存在")
        item.update({"name": name, "prompt": prompt,
                     "icon": str(body.get("icon") or "✎")})
    else:
        if len(personas) >= 30:
            raise HTTPException(400, "自定义人设最多 30 个")
        item = {"id": uuid.uuid4().hex[:8], "name": name, "prompt": prompt,
                "icon": str(body.get("icon") or "✎"), "builtin": False}
        personas.append(item)
    context().config.update({"ai": {"personas": personas}})
    return {"ok": True, "persona": item,
            "custom": list(context().config.data.ai.personas)}


@router.post("/personas/active")
async def set_active_persona(body: dict[str, Any] = Body(...)) -> dict[str, Any]:
    """选择当前生效的人设；也可直接给 persona_text 覆盖 system prompt。"""
    from ..ai.catalog import PERSONA_MAP, resolve_persona

    ai = context().config.data.ai
    pid = str(body.get("persona") or "default")
    text = str(body.get("persona_text") or "")[:4000]
    valid = (pid == "default" or pid in PERSONA_MAP or any(
        isinstance(p, dict) and p.get("id") == pid
        for p in (getattr(ai, "personas", []) or [])))
    if not valid:
        raise HTTPException(400, "未知人设")
    context().config.update({"ai": {"persona": pid, "persona_text": text}})
    prompt, name = resolve_persona(context().config.data.ai)
    return {"ok": True, "persona": pid, "persona_name": name, "prompt": prompt}


@router.delete("/personas/{persona_id}")
async def delete_persona(persona_id: str) -> dict[str, Any]:
    ai = context().config.data.ai
    old = [dict(p) for p in (getattr(ai, "personas", []) or [])
           if isinstance(p, dict)]
    personas = [p for p in old if p.get("id") != persona_id]
    if len(personas) == len(old):
        raise HTTPException(404, "人设不存在")
    patch: dict[str, Any] = {"personas": personas}
    if getattr(ai, "persona", "") == persona_id:
        patch["persona"] = "default"
    context().config.update({"ai": patch})
    return {"ok": True, "custom": list(context().config.data.ai.personas)}


# ---- 连通性测试 ---------------------------------------------------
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
    headers = {"Content-Type": "application/json"}
    if key:
        headers["Authorization"] = f"Bearer {key}"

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
