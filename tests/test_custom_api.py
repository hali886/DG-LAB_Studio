"""自定义 AI API 单元测试：验证任意 OpenAI 兼容端点可被正确驱动。

全部用标准库 + 本地 mock HTTP 服务，不访问外网、不需要真实 API Key。
可直接运行：python tests/test_custom_api.py
也可用：pytest tests/test_custom_api.py
"""

from __future__ import annotations

import asyncio
import json
import os
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from dglab_studio import config  # noqa: E402
from dglab_studio.ai.providers import (  # noqa: E402
    DEFAULT_BASE_URL, DEFAULT_MODEL, LocalProvider, OpenAIProvider, make_provider,
)


def _tools() -> list[dict]:
    return [{
        "name": "set_strength",
        "description": "设置通道强度",
        "inputSchema": {"type": "object", "properties": {
            "channel": {"type": "string"}, "value": {"type": "integer"},
        }},
    }]


def test_custom_endpoint_function_calling():
    """自定义 base_url / api_key / model 生效，且 tool_calls 被正确解析。"""
    captured: dict = {}

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):  # noqa: N802
            length = int(self.headers.get("Content-Length", 0))
            captured["path"] = self.path
            captured["auth"] = self.headers.get("Authorization")
            captured["body"] = json.loads(self.rfile.read(length) or b"{}")
            out = json.dumps({
                "choices": [{
                    "message": {
                        "role": "assistant", "content": "",
                        "tool_calls": [{
                            "id": "call_1", "type": "function",
                            "function": {
                                "name": "set_strength",
                                "arguments": '{"channel":"A","value":20}',
                            },
                        }],
                    },
                    "finish_reason": "tool_calls",
                }],
            }).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(out)))
            self.end_headers()
            self.wfile.write(out)

        def log_message(self, *args):  # 静默
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        base = f"http://127.0.0.1:{server.server_port}/v1"
        provider = OpenAIProvider(base, "my-secret-key", "my-custom-model")
        plan = asyncio.run(provider.plan("把 A 设到 20", _tools()))

        assert captured["path"] == "/v1/chat/completions"
        assert captured["auth"] == "Bearer my-secret-key"
        assert captured["body"]["model"] == "my-custom-model"
        assert captured["body"]["tool_choice"] == "auto"
        assert captured["body"]["tools"][0]["function"]["name"] == "set_strength"
        assert plan["tool_calls"] == [
            {"name": "set_strength", "arguments": {"channel": "A", "value": 20}}
        ]
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_make_provider_selection():
    """有 Key 即启用自定义端点；缺 Key / 显式 local 回落离线；缺省值兜底。"""
    ai = SimpleNamespace(provider="openai", base_url="http://127.0.0.1:9999/v1",
                         api_key="k", model="m")
    cfg = SimpleNamespace(data=SimpleNamespace(ai=ai))

    provider = make_provider(cfg)
    assert isinstance(provider, OpenAIProvider)
    assert (provider.base_url, provider.model, provider.api_key) == (
        "http://127.0.0.1:9999/v1", "m", "k")

    ai.api_key = ""
    assert isinstance(make_provider(cfg), LocalProvider)

    ai.api_key = "k"
    ai.provider = "local"
    assert isinstance(make_provider(cfg), LocalProvider)

    ai.provider = "openai"
    ai.base_url = ""
    ai.model = ""
    provider = make_provider(cfg)
    assert isinstance(provider, OpenAIProvider)
    assert provider.base_url == DEFAULT_BASE_URL
    assert provider.model == DEFAULT_MODEL


def test_dotenv_auto_enables_custom_api():
    """.env 能被加载、行尾注释能去掉、填了 Key 后自动切到自定义 API。"""
    keys = ("DG_STUDIO_AI_API_KEY", "DG_STUDIO_AI_BASE_URL",
            "DG_STUDIO_AI_MODEL", "DG_STUDIO_AI_PROVIDER")
    saved = {k: os.environ.pop(k, None) for k in keys}
    try:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / ".env").write_text(
                "# 注释行\n"
                "DG_STUDIO_AI_API_KEY=test-key-123\n"
                "DG_STUDIO_AI_BASE_URL=http://127.0.0.1:1234/v1\n"
                "DG_STUDIO_AI_MODEL=my-model  # 行尾注释\n"
                "DG_STUDIO_AI_PROVIDER=\n",
                encoding="utf-8",
            )
            with mock.patch.object(config, "ROOT", root):
                config.load_dotenv()
                assert os.environ["DG_STUDIO_AI_API_KEY"] == "test-key-123"
                assert os.environ["DG_STUDIO_AI_MODEL"] == "my-model"
                store = config.ConfigStore(path=root / "userdata" / "config.json")

            ai = store.data.ai
            assert ai.provider == "openai", ai.provider
            assert ai.api_key == "test-key-123"
            assert ai.base_url == "http://127.0.0.1:1234/v1"
            assert ai.model == "my-model"

            provider = make_provider(store)
            assert isinstance(provider, OpenAIProvider)
            assert (provider.base_url, provider.model, provider.api_key) == (
                "http://127.0.0.1:1234/v1", "my-model", "test-key-123")
    finally:
        for k, v in saved.items():
            os.environ.pop(k, None)
            if v is not None:
                os.environ[k] = v


def test_dotenv_respects_real_environment():
    """真实环境变量优先于 .env 里的占位值。"""
    keys = ("DG_STUDIO_AI_API_KEY",)
    saved = {k: os.environ.pop(k, None) for k in keys}
    try:
        os.environ["DG_STUDIO_AI_API_KEY"] = "from-real-env"
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / ".env").write_text("DG_STUDIO_AI_API_KEY=from-dotenv\n",
                                       encoding="utf-8")
            config.load_dotenv(root / ".env")
        assert os.environ["DG_STUDIO_AI_API_KEY"] == "from-real-env"
    finally:
        for k, v in saved.items():
            os.environ.pop(k, None)
            if v is not None:
                os.environ[k] = v


if __name__ == "__main__":
    for fn in (
        test_custom_endpoint_function_calling,
        test_make_provider_selection,
        test_dotenv_auto_enables_custom_api,
        test_dotenv_respects_real_environment,
    ):
        fn()
        print(f"  PASS  {fn.__name__}")
    print("自定义 AI API 单测全部通过")
