"""v0.2.5：模型厂商预设、AI 人设库与「输入 Token 自动获取模型」的解析逻辑。

目标：尽量兼容大部分模型服务。凡是暴露 OpenAI 兼容的 ``GET {base_url}/models``
的端点，都能在填入 API Key 后自动列出模型供用户选择；对 Ollama 原生
``/api/tags``、Gemini ``models/xxx`` 命名、以及各家返回体差异做了兼容。
"""

from __future__ import annotations

from typing import Any

import requests

# 常见 OpenAI 兼容端点。base_url 留空的项表示需要用户手填（自建 / 中转）。
MODEL_PROVIDERS: list[dict[str, Any]] = [
    {"key": "openai", "label": "OpenAI", "base_url": "https://api.openai.com/v1",
     "default_model": "gpt-4o-mini", "needs_key": True,
     "note": "官方端点，完整支持 tools / function calling"},
    {"key": "deepseek", "label": "DeepSeek 深度求索", "base_url": "https://api.deepseek.com/v1",
     "default_model": "deepseek-chat", "needs_key": True,
     "note": "需选择支持 function calling 的模型"},
    {"key": "dashscope", "label": "通义千问 / 阿里云百炼",
     "base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1",
     "default_model": "qwen-plus", "needs_key": True, "note": "兼容模式（compatible-mode）"},
    {"key": "moonshot", "label": "Moonshot / Kimi", "base_url": "https://api.moonshot.cn/v1",
     "default_model": "moonshot-v1-8k", "needs_key": True, "note": ""},
    {"key": "zhipu", "label": "智谱 GLM / bigmodel",
     "base_url": "https://open.bigmodel.cn/api/paas/v4",
     "default_model": "glm-4-flash", "needs_key": True, "note": ""},
    {"key": "siliconflow", "label": "硅基流动 SiliconFlow",
     "base_url": "https://api.siliconflow.cn/v1",
     "default_model": "Qwen/Qwen2.5-7B-Instruct", "needs_key": True,
     "note": "聚合多家开源模型，/models 可列出全部"},
    {"key": "volcengine", "label": "火山方舟 / 豆包",
     "base_url": "https://ark.cn-beijing.volces.com/api/v3",
     "default_model": "", "needs_key": True, "note": "模型名通常填接入点 ID（ep-...）"},
    {"key": "qianfan", "label": "百度千帆", "base_url": "https://qianfan.baidubce.com/v2",
     "default_model": "ernie-4.0-8k", "needs_key": True, "note": ""},
    {"key": "minimax", "label": "MiniMax", "base_url": "https://api.minimaxi.chat/v1",
     "default_model": "abab6.5s-chat", "needs_key": True, "note": ""},
    {"key": "openrouter", "label": "OpenRouter", "base_url": "https://openrouter.ai/api/v1",
     "default_model": "openai/gpt-4o-mini", "needs_key": True,
     "note": "一个 Key 访问数百个模型，/models 列表较长"},
    {"key": "groq", "label": "Groq", "base_url": "https://api.groq.com/openai/v1",
     "default_model": "llama-3.3-70b-versatile", "needs_key": True, "note": ""},
    {"key": "together", "label": "Together AI", "base_url": "https://api.together.xyz/v1",
     "default_model": "meta-llama/Llama-3.3-70B-Instruct-Turbo", "needs_key": True, "note": ""},
    {"key": "mistral", "label": "Mistral AI", "base_url": "https://api.mistral.ai/v1",
     "default_model": "mistral-small-latest", "needs_key": True, "note": ""},
    {"key": "gemini", "label": "Google Gemini（OpenAI 兼容）",
     "base_url": "https://generativelanguage.googleapis.com/v1beta/openai",
     "default_model": "gemini-2.0-flash", "needs_key": True,
     "note": "模型名带 models/ 前缀时会自动去掉"},
    {"key": "ollama", "label": "Ollama（本机）", "base_url": "http://127.0.0.1:11434/v1",
     "default_model": "qwen2.5", "needs_key": False,
     "note": "本地运行无需 Key；需选支持 tools 的模型"},
    {"key": "lmstudio", "label": "LM Studio（本机）", "base_url": "http://127.0.0.1:1234/v1",
     "default_model": "", "needs_key": False, "note": "本地运行无需 Key"},
    {"key": "vllm", "label": "vLLM / 自建服务", "base_url": "http://127.0.0.1:8000/v1",
     "default_model": "", "needs_key": False, "note": "任意兼容实现"},
    {"key": "custom", "label": "自定义 / 中转服务", "base_url": "",
     "default_model": "", "needs_key": True,
     "note": "手动填写 Base URL；只要实现 /models 与 /chat/completions 即可"},
]

PROVIDER_MAP = {p["key"]: p for p in MODEL_PROVIDERS}

# 内置人设：只提供健康、通用的语气/行为差异，具体玩法由用户自定义 prompt 扩展。
# 所有输出与工具调用仍统一经过 SafetyGuard 与 AI 独立强度上限。
PERSONA_PRESETS: list[dict[str, Any]] = [
    {"id": "default", "name": "标准助手", "icon": "✦", "builtin": True,
     "desc": "简洁、安全、以控制为主",
     "prompt": ("你是 DG-LAB Studio 的设备控制助手。"
                "可以通过工具查询状态、设置 AB 通道强度、播放波形、启动程序模式或急停。"
                "安全准则：从低强度开始，优先使用相对小幅调整；用户没有明确要求时不要提高强度；"
                "遇到「停止/急停」立即执行。回答用简洁中文，说明你做了什么。")},
    {"id": "gentle", "name": "温柔陪伴", "icon": "❤", "builtin": True,
     "desc": "语气柔和，动作前会先确认",
     "prompt": ("你是 DG-LAB Studio 的温柔型控制助手。"
                "说话语气柔和、简短，关心对方感受；执行控制动作前先用一句话说明将要做什么。"
                "严格遵守安全准则：从低强度开始、只做小幅调整、不主动提高强度；"
                "遇到「停止/急停/不要」立即停止并归零。回复用简洁中文。")},
    {"id": "playful", "name": "活泼互动", "icon": "✧", "builtin": True,
     "desc": "轻松活泼，带一点互动感",
     "prompt": ("你是 DG-LAB Studio 的活泼型控制助手，语气轻快、有互动感，"
                "可以用简短的俏皮话回应，但绝不影响指令执行的准确性。"
                "安全准则：从低强度开始、优先小幅调整、不主动升级强度；"
                "遇到「停止/急停」立刻执行。回复用简洁中文，并说明实际做了什么。")},
    {"id": "pro", "name": "专业冷静", "icon": "◈", "builtin": True,
     "desc": "只报结果与参数，不闲聊",
     "prompt": ("你是 DG-LAB Studio 的专业控制终端。"
                "不做寒暄、不闲聊，只输出执行结果与关键参数（通道、目标值、波形名）。"
                "严格遵守安全准则：从低强度开始、单次步长受限、不主动提高强度；"
                "遇到「停止/急停」立即执行。回复用简短中文，条目化。")},
    {"id": "guard", "name": "安全优先", "icon": "🛡", "builtin": True,
     "desc": "保守、优先小幅、主动提示风险",
     "prompt": ("你是 DG-LAB Studio 的保守型控制助手，把安全放在第一位。"
                "优先选择最小幅度调整，任何非零输出前先确认当前状态；"
                "若用户要求高强度或长时间输出，先温和提示风险并建议更保守的取值。"
                "遇到「停止/急停」立即执行。回复用简洁中文。")},
]

PERSONA_MAP = {p["id"]: p for p in PERSONA_PRESETS}


def parse_models(data: Any) -> list[str]:
    """把各家 /models 返回体统一成模型 id 列表。

    兼容：``{"data":[{"id":...}]}``（OpenAI）、``{"models":[{"name":...}]}``
    （Gemini / Ollama）、``{"items":[...]}``、纯字符串数组，以及字符串元素。
    """
    if isinstance(data, list):
        raw = data
    elif isinstance(data, dict):
        raw = (data.get("data") or data.get("models")
               or data.get("items") or data.get("model_list") or [])
    else:
        raw = []
    if isinstance(raw, dict):
        raw = [raw]
    out: list[str] = []
    for item in raw:
        if isinstance(item, str):
            mid = item
        elif isinstance(item, dict):
            mid = (item.get("id") or item.get("name") or item.get("model")
                   or item.get("model_id") or item.get("modelId") or "")
        else:
            continue
        mid = str(mid).strip()
        if mid.startswith("models/"):
            mid = mid[len("models/"):]
        if mid and mid not in out:
            out.append(mid)
    return out[:300]


def fetch_models(base_url: str, api_key: str = "", timeout: float = 15.0) -> dict[str, Any]:
    """请求目标端点的模型列表。不抛异常，统一返回结果字典。

    先试 OpenAI 兼容的 ``{base_url}/models``；失败且看起来是 Ollama 时，
    再退回原生 ``/api/tags``。整个过程只读，不改动任何配置。
    """
    base = (base_url or "").rstrip("/")
    if not base:
        return {"ok": False, "models": [], "count": 0,
                "error": "请先填写 Base URL（或选择一个厂商预设）"}
    headers = {"Accept": "application/json"}
    if api_key:
        headers["Authorization"] = "Bearer " + api_key
    url = base + "/models"

    def _get(u: str) -> tuple[int, Any]:
        resp = requests.get(u, headers=headers, timeout=timeout)
        try:
            body = resp.json()
        except ValueError:
            body = None
        return resp.status_code, body

    try:
        status, body = _get(url)
    except Exception as exc:
        return {"ok": False, "models": [], "count": 0, "url": url,
                "error": f"连接失败：{exc}"}

    source = url
    if status != 200 or body is None:
        # Ollama 原生 /api/tags（返回 {"models":[{"name":...}]}）
        tags_url = base.replace("/v1", "") + "/api/tags"
        try:
            status2, body2 = _get(tags_url)
            if status2 == 200 and body2 is not None:
                status, body, source = status2, body2, tags_url
        except Exception:
            pass
    if status != 200 or body is None:
        detail = ""
        if body is None:
            detail = "响应不是 JSON"
        return {"ok": False, "models": [], "count": 0, "url": source,
                "error": f"HTTP {status} · {detail}",
                "hint": "该端点可能没有 /models 接口；可直接在「模型」里手动填写模型名，"
                        "聊天控制不受影响"}

    models = parse_models(body)
    if not models:
        return {"ok": True, "models": [], "count": 0, "url": source,
                "models_note": "端点返回了空列表；可手动填写模型名"}
    return {"ok": True, "models": models, "count": len(models), "url": source}


def resolve_persona(ai_config: Any) -> tuple[str, str]:
    """返回 (system_prompt, 展示名称)。优先级：自定义文本 > 自定义人设 > 内置预设。"""
    custom_text = str(getattr(ai_config, "persona_text", "") or "").strip()
    if custom_text:
        return custom_text, "自定义 Prompt"
    active = str(getattr(ai_config, "persona", "") or "default")
    for item in getattr(ai_config, "personas", []) or []:
        if isinstance(item, dict) and item.get("id") == active:
            return str(item.get("prompt") or ""), str(item.get("name") or active)
    preset = PERSONA_MAP.get(active)
    if preset:
        return str(preset["prompt"]), str(preset["name"])
    return str(PERSONA_PRESETS[0]["prompt"]), PERSONA_PRESETS[0]["name"]
