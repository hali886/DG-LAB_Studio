"""AI 控制代理：把一句话变成一组受安全约束的工具调用。"""

from __future__ import annotations

import json
from typing import Any

from .catalog import PERSONA_PRESETS, resolve_persona
from .providers import (DEFAULT_BASE_URL, DEFAULT_MODEL, SYSTEM_PROMPT,
                        keyless_local_allowed, make_provider)
from .tools import AITools


class AIAgent:
    def __init__(self, tools: AITools, config: Any, bus: Any) -> None:
        self.tools = tools
        self.config = config
        self.bus = bus
        self.provider = make_provider(config)
        self.history: list[dict[str, Any]] = []

    def reload_provider(self) -> None:
        self.provider = make_provider(self.config)

    def as_dict(self) -> dict[str, Any]:
        """给前端的状态：区分「用户配置的」与「实际生效的」提供者。"""
        ai = self.config.data.ai
        warnings: list[str] = []
        if ai.provider == "openai":
            # v0.2.5：本地服务预设（Ollama / LM Studio / vLLM）无 Key 也能直连，
            # 此时不再误报「已回落离线引擎」。
            if not ai.api_key and not keyless_local_allowed(ai):
                warnings.append("未填写 API Key，已回落到离线规则引擎")
            if not ai.base_url:
                warnings.append(f"未填写 Base URL，使用默认端点 {DEFAULT_BASE_URL}")
        elif ai.provider not in ("local", "openai"):
            warnings.append(f"未知提供者 {ai.provider!r}，当前使用离线规则引擎")
        persona_prompt, persona_name = resolve_persona(ai)
        return {
            "provider": self.provider.name,
            "configured_provider": ai.provider,
            "model": ai.model or (DEFAULT_MODEL if ai.provider == "openai" else ""),
            "base_url": ai.base_url or (DEFAULT_BASE_URL if ai.provider == "openai" else ""),
            "has_api_key": bool(ai.api_key),
            "warnings": warnings,
            "allow_control": ai.allow_control,
            "max_strength": ai.max_strength,
            "tools": len(self.tools.list_tools()),
            # --- v0.2.5 ---
            "provider_preset": getattr(ai, "provider_preset", ""),
            "persona": getattr(ai, "persona", "default"),
            "persona_name": persona_name,
            "persona_text": getattr(ai, "persona_text", ""),
            "persona_prompt": persona_prompt,
            "personas": list(getattr(ai, "personas", []) or []),
            "persona_presets": PERSONA_PRESETS,
            "context_rounds": getattr(ai, "context_rounds", 5),
            "temperature": getattr(ai, "temperature", 0.7),
            "models": list(getattr(ai, "models", []) or []),
            "models_source": getattr(ai, "models_source", ""),
        }

    async def run(self, prompt: str,
                  history: list[dict[str, Any]] | None = None) -> dict[str, Any]:
        if not prompt.strip():
            return {"reply": "请输入指令", "actions": []}
        tools = self.tools.list_tools()
        plan = await self.provider.plan(prompt, tools, self._messages(prompt, history))
        calls = list(plan.get("tool_calls") or [])
        if not calls and plan.get("fallback"):
            calls = plan["fallback"]

        actions: list[dict[str, Any]] = []
        for call in calls[:6]:
            result = await self.tools.call(call["name"], call.get("arguments") or {})
            actions.append({"tool": call["name"], "arguments": call.get("arguments") or {},
                            "ok": not result.get("isError"),
                            "text": result["content"][0]["text"][:500]})

        reply = await self._final_reply(plan, actions, prompt)
        entry = {"prompt": prompt, "reply": reply, "actions": actions}
        self.history.append(entry)
        if len(self.history) > 50:
            self.history.pop(0)
        await self.bus.emit("ai.message", entry, source="ai")
        return entry

    def _messages(self, prompt: str,
                  history: list[dict[str, Any]] | None = None) -> list[dict[str, Any]]:
        """构建对话上下文：人设 system prompt + 可配置轮数的历史。

        ``history`` 由前端传入时可支持多个独立会话；不传则沿用服务端 history。
        """
        system_prompt, _ = resolve_persona(self.config.data.ai)
        rounds = max(0, min(20, int(getattr(self.config.data.ai, "context_rounds", 5))))
        source = history if history is not None else self.history
        messages: list[dict[str, Any]] = [{"role": "system", "content": system_prompt}]
        for item in (source[-rounds:] if rounds else []):
            if not isinstance(item, dict):
                continue
            messages.append({"role": "user", "content": str(item.get("prompt") or "")})
            messages.append({"role": "assistant", "content": str(item.get("reply") or "")})
        messages.append({"role": "user", "content": prompt})
        return messages

    async def _final_reply(self, plan: dict[str, Any],
                           actions: list[dict[str, Any]], prompt: str) -> str:
        if actions:
            done = [f"{a['tool']}({json.dumps(a['arguments'], ensure_ascii=False)})"
                    for a in actions]
            return "已执行：" + "；".join(done)
        return plan.get("content") or "没有可执行的动作。"
