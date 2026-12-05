"""AI 提供者：离线规则引擎（默认）与任意 OpenAI 兼容的自定义 API。

默认使用 LocalProvider，无需任何 API Key / 网络即可演示 AI 控制；
配置 DG_STUDIO_AI_API_KEY（或在 UI 里填 Base URL / Key / 模型）后会自动
切换到支持 function calling 的自定义端点。端点可以是官方 OpenAI、第三方
大模型、本地 Ollama / LM Studio / vLLM，或你自己实现的兼容服务。
"""

from __future__ import annotations

import asyncio
import json
import re
from typing import Any

import requests

DEFAULT_BASE_URL = "https://api.openai.com/v1"
DEFAULT_MODEL = "gpt-4o-mini"

WAVE_ALIASES = {
    "呼吸": "breath", "breath": "breath",
    "潮汐": "tide", "tide": "tide",
    "敲击": "tap", "tap": "tap",
    "低脉冲": "pulse_low", "轻柔": "pulse_low",
    "中脉冲": "pulse_mid", "高脉冲": "pulse_high", "强烈": "pulse_high",
    "正弦": "sine",
}

PROGRAM_ALIASES = {
    "渐变": "ramp", "ramp": "ramp",
    "随机": "random", "random": "random",
    "呼吸模式": "breathe", "breathe": "breathe",
    "节奏": "pulse_train", "平台": "plateau",
}

SYSTEM_PROMPT = """你是 DG-LAB Studio 的设备控制助手。
可以通过工具查询状态、设置 AB 通道强度、播放波形、启动程序模式或急停。
安全准则：从低强度开始，优先使用相对小幅调整；用户没有明确要求时不要提高强度；
遇到「停止/急停」立即执行。回答用简洁中文，说明你做了什么。"""


class AIProvider:
    name = "base"

    async def plan(self, prompt: str, tools: list[dict[str, Any]],
                   messages: list[dict[str, Any]] | None = None) -> dict[str, Any]:
        """返回 {"tool_calls": [...]} 或 {"content": "..."}。"""
        raise NotImplementedError


class LocalProvider(AIProvider):
    """关键词/正则规则引擎：把自然语言翻译成工具调用。"""

    name = "local"

    async def plan(self, prompt: str, tools: list[dict[str, Any]],
                   messages: list[dict[str, Any]] | None = None) -> dict[str, Any]:
        calls = self.parse(prompt)
        return {"tool_calls": [{"name": c["name"], "arguments": c["arguments"]}
                              for c in calls]} if calls else {
            "content": ("我可以帮你：查询状态、设置/增减 AB 通道强度、播放波形、"
                        "启动程序模式、急停。例如：『把 A 设到 20』『播放呼吸波形』"
                        "『A 加 5』『急停』。")}

    @staticmethod
    def parse(prompt: str) -> list[dict[str, Any]]:
        text = prompt.strip()
        low = text.lower()

        if any(k in low for k in ("急停", "紧急停止", "emergency", "estop")):
            return [{"name": "emergency_stop", "arguments": {}}]
        if "解除急停" in text or "取消急停" in text:
            return [{"name": "emergency_stop", "arguments": {"release": True}}]
        if any(k in low for k in ("状态", "status", "查询设备", "当前")):
            return [{"name": "get_status", "arguments": {}}]
        if any(k in low for k in ("列出协议", "协议列表", "transports", "传输方式")):
            return [{"name": "list_transports", "arguments": {}}]
        if any(k in low for k in ("波形列表", "有哪些波形", "list wave")):
            return [{"name": "list_waveforms", "arguments": {}}]
        if any(k in low for k in ("停止程序", "stop program", "关闭程序")):
            return [{"name": "stop_program", "arguments": {}}]

        channel = "B" if re.search(r"\bb\b|b\s*通道|通道\s*b", low) else "A"

        for alias, mode in PROGRAM_ALIASES.items():
            if alias in low and any(k in low for k in ("模式", "程序", "启动", "start")):
                return [{"name": "start_program", "arguments": {"mode": mode}}]

        for alias, preset in WAVE_ALIASES.items():
            if alias in low and any(k in low for k in ("波", "wave", "播放", "play")):
                return [{"name": "send_wave", "arguments": {
                    "channel": channel, "preset": preset,
                    "loop": "循环" in text or "loop" in low}}]

        if any(k in low for k in ("停止", "stop", "归零", "清零", "清空")):
            return [{"name": "stop_wave", "arguments": {}}]

        number = re.search(r"(\d{1,3})", text)
        if number:
            value = min(200, int(number.group(1)))
            if any(k in low for k in ("加", "增加", "提高", "+", "increment", "add")):
                return [{"name": "add_strength", "arguments": {
                    "channel": channel, "delta": value}}]
            if any(k in low for k in ("减", "降低", "减少", "-", "decrease")):
                return [{"name": "add_strength", "arguments": {
                    "channel": channel, "delta": -value}}]
            if any(k in low for k in ("设", "设置", "到", "为", "set", "=", "调")):
                return [{"name": "set_strength", "arguments": {
                    "channel": channel, "value": value}}]
        return []


class OpenAIProvider(AIProvider):
    """任何兼容 OpenAI Chat Completions + function calling 的服务。"""

    name = "openai"

    def __init__(self, base_url: str, api_key: str, model: str,
                 temperature: float = 0.7) -> None:
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.model = model
        self.temperature = max(0.0, min(2.0, float(temperature)))

    async def plan(self, prompt: str, tools: list[dict[str, Any]],
                   messages: list[dict[str, Any]] | None = None) -> dict[str, Any]:
        convo = messages or [{"role": "system", "content": SYSTEM_PROMPT},
                             {"role": "user", "content": prompt}]
        payload = {
            "model": self.model,
            "messages": convo,
            "tools": [{"type": "function", "function": {
                "name": t["name"], "description": t["description"],
                "parameters": t["inputSchema"],
            }} for t in tools],
            "tool_choice": "auto",
            "temperature": self.temperature,
        }
        url = f"{self.base_url}/chat/completions"
        headers = {"Authorization": f"Bearer {self.api_key}",
                   "Content-Type": "application/json"}

        def _post() -> dict[str, Any]:
            resp = requests.post(url, json=payload, headers=headers, timeout=45)
            resp.raise_for_status()
            return resp.json()

        try:
            data = await asyncio.to_thread(_post)
        except Exception as exc:
            return {"content": f"AI 服务调用失败：{exc}（已切换为本地规则引擎建议）",
                    "fallback": [{"name": c["name"], "arguments": c["arguments"]}
                                 for c in LocalProvider.parse(prompt)]}
        message = data["choices"][0]["message"]
        calls = []
        for call in message.get("tool_calls") or []:
            fn = call.get("function", {})
            try:
                arguments = json.loads(fn.get("arguments") or "{}")
            except json.JSONDecodeError:
                arguments = {}
            calls.append({"name": fn.get("name"), "arguments": arguments})
        return {"tool_calls": calls, "content": message.get("content") or "",
                "assistant_message": message}


# 无需 API Key 的本地服务预设（v0.2.5）。只有显式选择这些预设、且 Base URL
# 指向本机时才允许无 Key 直连；其余情况一律要求 Key，避免误连或回落异常。
KEYLESS_PRESETS = frozenset({"ollama", "lmstudio", "vllm"})


def keyless_local_allowed(ai: Any) -> bool:
    """显式选择本地服务预设、且端点指向本机时，允许不带 API Key。"""
    preset = str(getattr(ai, "provider_preset", "") or "")
    base_url = str(getattr(ai, "base_url", "") or "")
    local = "://127.0.0.1" in base_url or "://localhost" in base_url
    return preset in KEYLESS_PRESETS and local


def make_provider(config: Any) -> AIProvider:
    """按配置选择提供者。

    只要有 API Key 且 provider 不是 ``local`` 就启用自定义端点；未填
    Base URL / 模型时回落到默认值，避免用户「填了 Key 却没生效」。
    v0.2.5：显式选择本地服务预设（Ollama / LM Studio / vLLM）且端点指向
    本机时，允许无 Key 直连本地端点；其余缺少 Key 的情况回落离线引擎，
    保持与旧版本一致的行为契约。
    """
    ai = config.data.ai
    if ai.provider == "openai" and (ai.api_key or keyless_local_allowed(ai)):
        return OpenAIProvider(ai.base_url or DEFAULT_BASE_URL, ai.api_key,
                              ai.model or DEFAULT_MODEL,
                              getattr(ai, "temperature", 0.7))
    return LocalProvider()
