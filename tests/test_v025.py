"""v0.2.5 专项测试：模型自动发现 / 多厂商预设 / AI 人设 / 上下文 / 可视化规则目录。"""

from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from dglab_studio import __version__
from dglab_studio.ai import catalog
from dglab_studio.ai.agent import AIAgent
from dglab_studio.ai.providers import LocalProvider, OpenAIProvider, make_provider
from dglab_studio.app import app
from dglab_studio.config import AIConfig
from dglab_studio.core.automation import (
    ACTION_CATALOG, ACTION_TYPES, CONDITION_OPS, RULE_TEMPLATES, TRIGGER_CATALOG,
)


def _fake_config(**overrides):
    ai = SimpleNamespace(
        provider="local", base_url="", api_key="", model="",
        allow_control=True, max_strength=60, provider_preset="",
        personas=[], persona="pro", persona_text="",
        context_rounds=2, temperature=0.3, models=[], models_source="",
    )
    for k, v in overrides.items():
        setattr(ai, k, v)
    return SimpleNamespace(data=SimpleNamespace(ai=ai))


class _FakeTools:
    def list_tools(self):
        return []


def test_version():
    assert __version__ == "0.2.5"


def test_provider_catalog():
    providers = catalog.MODEL_PROVIDERS
    assert len(providers) >= 18
    keys = [p["key"] for p in providers]
    assert len(keys) == len(set(keys)), "厂商 key 不应重复"
    for p in providers:
        assert all(k in p for k in ("key", "label", "base_url",
                                    "default_model", "needs_key", "note"))
    assert {"openai", "deepseek", "dashscope", "siliconflow", "openrouter",
            "ollama", "lmstudio", "vllm", "custom"} <= set(keys)
    assert catalog.PROVIDER_MAP["ollama"]["needs_key"] is False


def test_parse_models_variants():
    assert catalog.parse_models({"data": [{"id": "gpt-4o"}, {"id": "o1"}]}) == ["gpt-4o", "o1"]
    assert catalog.parse_models({"models": [{"name": "models/gemini-2.0-flash"}]}) == ["gemini-2.0-flash"]
    assert catalog.parse_models(["llama3", {"name": "qwen2.5:latest"}]) == ["llama3", "qwen2.5:latest"]
    assert catalog.parse_models({"data": [{"id": "a"}, {"id": "a"}]}) == ["a"]
    assert catalog.parse_models({"unknown": 1}) == []
    assert catalog.parse_models({"model_list": [{"model": "m-1"}]}) == ["m-1"]


def test_fetch_models_with_token():
    class Resp:
        status_code = 200

        def json(self):
            return {"data": [{"id": "m1"}, {"id": "m2"}]}

    with patch("dglab_studio.ai.catalog.requests.get", return_value=Resp()) as m:
        r = catalog.fetch_models("https://api.example.com/v1", "sk-test")
    assert r["ok"] and r["models"] == ["m1", "m2"] and r["count"] == 2
    assert m.call_args[0][0] == "https://api.example.com/v1/models"
    assert m.call_args[1]["headers"]["Authorization"] == "Bearer sk-test"


def test_fetch_models_without_base_url():
    r = catalog.fetch_models("", "sk-test")
    assert not r["ok"] and "Base URL" in r["error"]


def test_persona_presets():
    assert len(catalog.PERSONA_PRESETS) == 5
    ids = [p["id"] for p in catalog.PERSONA_PRESETS]
    assert "default" in ids and "gentle" in ids
    for p in catalog.PERSONA_PRESETS:
        assert p["id"] and p["name"] and p["prompt"] and p["icon"]
        assert "安全" in p["prompt"] or "停止" in p["prompt"], "人设应保留安全约束"


def test_resolve_persona_priority():
    cfg = SimpleNamespace(persona="gentle", persona_text="", personas=[])
    prompt, name = catalog.resolve_persona(cfg)
    assert name == "温柔陪伴" and "温柔" in prompt

    cfg.persona_text = "直接覆盖的 Prompt"
    assert catalog.resolve_persona(cfg)[0] == "直接覆盖的 Prompt"

    cfg.persona_text = ""
    cfg.personas = [{"id": "c1", "name": "我的人设", "prompt": "自定义内容"}]
    cfg.persona = "c1"
    assert catalog.resolve_persona(cfg) == ("自定义内容", "我的人设")


def test_ai_config_new_defaults():
    ai = AIConfig()
    assert ai.context_rounds == 5
    assert ai.temperature == 0.7
    assert ai.persona == "default"
    assert ai.personas == [] and ai.models == []
    assert ai.provider_preset == "" and ai.models_source == ""


def test_agent_messages_use_persona_and_context():
    agent = AIAgent(_FakeTools(), _fake_config(), SimpleNamespace())
    hist = [{"prompt": f"p{i}", "reply": f"r{i}"} for i in range(6)]
    msgs = agent._messages("现在", hist)
    assert msgs[0]["role"] == "system" and "专业控制终端" in msgs[0]["content"]
    # system + 2 轮历史(4 条) + 当前 = 6；历史成对为 p4/r4、p5/r5
    assert len(msgs) == 6
    assert msgs[-3]["content"] == "p5" and msgs[-2]["content"] == "r5"
    assert msgs[-1]["content"] == "现在"

    zero = AIAgent(_FakeTools(), _fake_config(context_rounds=0), SimpleNamespace())
    assert len(zero._messages("hi", hist)) == 2  # 仅 system + 当前


def test_agent_status_exposes_v025_fields():
    agent = AIAgent(_FakeTools(), _fake_config(models=["m1", "m2"]), SimpleNamespace())
    d = agent.as_dict()
    assert d["persona"] == "pro"
    assert d["context_rounds"] == 2 and d["temperature"] == 0.3
    assert d["models"] == ["m1", "m2"]
    assert len(d["persona_presets"]) == 5
    assert d["persona_name"] == "专业冷静"


def test_make_provider_keyless_local_preset():
    """本地服务预设允许无 Key 直连；未选预设的旧配置仍回落离线引擎。"""
    def _cfg(**kw):
        ai = SimpleNamespace(provider="openai", base_url="", api_key="", model="m",
                             provider_preset="", temperature=0.7)
        for k, v in kw.items():
            setattr(ai, k, v)
        return SimpleNamespace(data=SimpleNamespace(ai=ai))

    # 显式 Ollama 本地端点 + 无 Key → 直连 OpenAI 兼容端点
    assert isinstance(make_provider(_cfg(
        provider_preset="ollama", base_url="http://127.0.0.1:11434/v1")),
        OpenAIProvider)
    assert isinstance(make_provider(_cfg(
        provider_preset="vllm", base_url="http://localhost:8000/v1")),
        OpenAIProvider)

    # 未选预设 + 本地端点 + 无 Key → 回落 LocalProvider（兼容旧契约）
    assert isinstance(make_provider(_cfg(base_url="http://127.0.0.1:9999/v1")),
                      LocalProvider)

    # 远端预设即使指向本机地址也不放行（必须显式本地预设）
    assert isinstance(make_provider(_cfg(
        provider_preset="openai", base_url="https://api.openai.com/v1")),
        LocalProvider)

    # 有 Key 时无论预设都启用自定义端点
    assert isinstance(make_provider(_cfg(api_key="sk-x")), OpenAIProvider)


def test_rule_catalog():
    assert len(TRIGGER_CATALOG) >= 14
    assert len(ACTION_CATALOG) == 8
    assert len(RULE_TEMPLATES) == 5
    assert len(CONDITION_OPS) >= 7
    for t in TRIGGER_CATALOG:
        assert t["id"] and t["label"] and t["group"]
        assert isinstance(t["trigger"], dict) and t["trigger"].get("topic")
    for a in ACTION_CATALOG:
        assert a["type"] in ACTION_TYPES
        assert a["label"] and a["group"] and isinstance(a["params"], list)
    for tpl in RULE_TEMPLATES:
        assert tpl["id"] and tpl["name"] and tpl["rules"]
        for rule in tpl["rules"]:
            assert rule["action"]["type"] in ACTION_TYPES
            assert rule["trigger"]["topic"]


def test_openapi_v025_routes():
    paths = app.openapi()["paths"]
    for path in ("/api/ai/catalog", "/api/ai/models", "/api/ai/personas",
                 "/api/ai/personas/active", "/api/ai/personas/{persona_id}",
                 "/api/links/template", "/api/ai/chat", "/api/ai/config"):
        assert path in paths, f"缺少路由 {path}"


def test_frontend_assets_contain_v025_ui():
    root = Path(__file__).resolve().parent.parent / "dglab_studio" / "web"
    html = (root / "index.html").read_text(encoding="utf-8")
    js = (root / "app.js").read_text(encoding="utf-8")
    css = (root / "app.css").read_text(encoding="utf-8")
    for needle in ("agent-shell", "card-ai-settings", "btn-ai-fetch-models",
                   "ai-persona-prompt", "rule-editor-card", "rule-templates"):
        assert needle in html, f"index.html 缺少 {needle}"
    # 设置恢复为独立页面：不应再有弹窗 DOM
    assert "settings-modal" not in html, "设置已恢复独立页面，不应存在 settings-modal 弹窗"
    for needle in ("fetchAIModels", "renderAIPersonas",
                   "renderRuleActionParams", "loadAgentSessions"):
        assert needle in js, f"app.js 缺少 {needle}"
    assert "settings-modal" not in js, "app.js 不应再引用 settings-modal"
    for needle in ("#card-ai-settings", ".agent-composer", ".rule-editor"):
        assert needle in css, f"app.css 缺少 {needle}"
