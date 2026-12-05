# 贡献指南

感谢你愿意为 DG-LAB Studio 做点什么。这是一个基于 DG-LAB 官方公开协议重新实现的本地控制工作台，纯 Python + 原生前端，没有构建步骤，也不依赖任何云端服务。

> 涉及电刺激设备，请始终以安全为先。本项目所有控制指令都必须经过 `SafetyGuard` 与急停机制，任何 PR 都不应绕过它们。

## 1. 开发环境

需要 Python **3.10+**（CI 覆盖 3.10 / 3.11 / 3.12）。

```bash
git clone https://github.com/hali886/DG-LAB_Studio.git
cd DG-LAB_Studio
python -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -e ".[dev]"                                # 含 pytest / httpx
dglab-studio --demo                                    # 演示模式，无需硬件
```

打开 `http://127.0.0.1:8765/`。`--demo` 会自动连上内置的模拟传输，可以完整体验控制台、波形、插件、AI 与主题。

真实 BLE 直连才需要额外依赖：`pip install -e ".[ble]"`（[bleak](https://github.com/hbldh/bleak)）。未安装时后端会自动降级为模拟后端，不影响其余功能。

## 2. 测试

```bash
python -m compileall -q dglab_studio mcp_server.py tests
python -m pytest tests/ -q                 # 协议字节级单测

# 端到端冒烟：需先启动服务（另一个终端）
dglab-studio --demo --no-browser --http-port 8765
python tests/smoke.py                      # HTTP API + V3/V4 中继真实 WebSocket 帧
```

CI 会在 push / PR 时自动执行上述全部检查（见 `.github/workflows/ci.yml`）。**提交前请至少跑一遍 `pytest` 与 `smoke.py`**；新增协议或改动编解码时，请同步补 `tests/test_codec.py` 里的字节级断言。

## 3. 代码结构

| 目录 | 职责 |
| --- | --- |
| `dglab_studio/protocols/` | 协议与传输层：BLE V2/V3、配件、SOCKET V2/V3/V4、内置中继、编解码 `codec.py` |
| `dglab_studio/core/` | 控制器门面、安全护栏、波形库、程序化模式 |
| `dglab_studio/plugins/` | 插件基类、管理器与内置插件；用户插件放仓库根的 `plugins/` |
| `dglab_studio/ai/` | AI 工具集、Provider、Agent |
| `dglab_studio/api/` | FastAPI 路由（HTTP / WebSocket） |
| `dglab_studio/web/` | 单页界面（HTML / CSS / JS，无构建） |
| `tests/` | 单测与端到端冒烟 |

分层原则：**上层只依赖 `Transport` 抽象与 `DeviceController`**，协议层之间不互相引用；跨模块通信走 `EventBus` 事件，不要直接互相 import。

## 4. 常见扩展方式

### 新增一种传输协议

在 `dglab_studio/protocols/` 下新建模块，继承 `protocols.base.Transport` 并用 `@registry.register` 注册，实现 `connect` / `disconnect` / `set_strength` / `add_strength` / `send_pulse` / `clear_pulse` / `stop_all` / `describe` 等接口，最后在 `protocols/__init__.py` 的导入链里带上它。

要点：

- 强度写入前调用 `self.safety.check_strength()`，波形帧用 `check_frames()` 校验（必须匹配 `^[0-9A-Fa-f]{16}$`，每帧代表 100ms）。
- 状态变化通过 `bus.emit()` 发事件，UI / 插件 / AI 才能感知。
- 连接流程要能在无硬件时失败并给出可读提示，不要让启动崩掉。

### 写一个插件

把单个 `.py` 文件放进仓库根目录的 `plugins/`，刷新插件管理页即可自动发现。

```python
from dglab_studio.plugins.base import Plugin, PluginManifest

class MyPlugin(Plugin):
    manifest = PluginManifest(id="my_plugin", name="我的联动", version="0.1.0")

    async def on_enable(self) -> None:
        self.ctx.log("插件已启用")

    async def on_event(self, event: dict) -> None:
        if event.get("topic") == "device.strength":
            await self.ctx.controller.add_strength("A", 1)

    async def tick(self) -> None: ...
```

可用生命周期：`on_load` / `on_enable` / `on_disable` / `on_unload` / `on_event` / `tick`。插件还能提供 `commands()`（自定义命令）和 `panel_html()`（管理页面板）。请**通过 `self.ctx.controller` 操作设备**，不要直接碰传输对象或绕过安全护栏。

### 自定义 AI Provider

两种层次，按需选择：

1. **不改代码**：任何兼容 OpenAI Chat Completions 且支持 `tools` / `tool_choice`（function calling）的端点都可以直接用 —— 在「AI 助手 → AI 配置」里填 `Base URL` / `API Key` / `模型`，或用环境变量 `DG_STUDIO_AI_BASE_URL` / `DG_STUDIO_AI_API_KEY` / `DG_STUDIO_AI_MODEL` / `DG_STUDIO_AI_PROVIDER`。见 README「自定义 AI API」。
2. **改代码**：在 `dglab_studio/ai/providers.py` 里继承 `AIProvider` 实现 `plan()`，返回 `{"tool_calls": [...]}` 或 `{"content": "..."}`，再在 `make_provider()` 中接入。工具 schema 来自 `AITools.list_tools()`，请勿在 Provider 内直接下发控制指令 —— 工具调用统一由 `AIAgent` 执行并经过 `SafetyGuard.ai_check()`。

### 新增 API

在 `dglab_studio/api/` 下建 `APIRouter`，从 `.deps` 取 `context()`，并在 `api/__init__.py` 中导出。前端统一通过 `api()` / `post()` 调用，遵循 `/api/<模块>/<动作>` 命名。

## 5. 提交与 PR 规范

提交信息使用 [Conventional Commits](https://www.conventionalcommits.org/)：

```
feat(protocols): 新增 XX 设备传输
fix(plugins): 修复热重载后配置丢失
docs: 补充自定义 API 说明
ci: 收紧矩阵版本
```

类型：`feat` / `fix` / `docs` / `test` / `refactor` / `perf` / `ci` / `chore` / `build` / `revert`。破坏性改动在类型后加 `!`（如 `feat(api)!: 调整响应结构`）。

PR 自动标签工作流会依据**标题类型**、**改动路径**和**改动规模**打标签，并随着标题编辑、代码更新而同步。`size/*` 标签会自动替换成最新的。

PR 清单：

- [ ] 关联相关 Issue（如有）
- [ ] 一个 PR 只做一件事，改动尽量小
- [ ] `pytest` 与 `smoke.py` 通过
- [ ] 没有绕过 `SafetyGuard`，新增控制入口都设了上限
- [ ] 没有提交 `.env`、`userdata/`、`__pycache__/`、API Key 或任何凭据
- [ ] 涉及协议字节的代码附了字节级单测
- [ ] 界面改动在演示模式下实际点过

## 6. 标签说明

| 标签 | 触发条件 |
| --- | --- |
| `protocol` / `bluetooth` / `websocket` | 改动 `dglab_studio/protocols/` 下对应子目录 |
| `core` / `plugins` / `ai` / `api` / `frontend` | 改动对应模块目录 |
| `tests` / `ci` / `documentation` / `dependencies` | 改动测试、`.github/`、Markdown、依赖清单 |
| `enhancement` / `bug` / `refactor` / `performance` | PR 标题前缀 `feat` / `fix` / `refactor` / `perf` |
| `breaking-change` | 标题含 `!` 或 `breaking` |
| `size/XS` … `size/XL` | 按 `additions + deletions` 自动计算 |
| `wip` | Draft PR |

规则定义在 `.github/workflows/pr-labeler.yml`，想调整映射直接改该文件里的常量即可。该工作流已在真实 PR 上验证：`fix:` 标题 + Markdown 改动 + 1 行规模 → `bug` / `documentation` / `size/XS`。

> **公开仓库注意**：GitHub 自 2026-12-02 起默认禁止公开仓库使用 `pull_request_target`。本仓库已通过仓库级 Actions event policy 精确放行 `pr-labeler.yml`（Settings → Actions → Policies），工作流才能运行。若你 fork 后看到该工作流 `startup_failure` 且 `0 jobs`，请同样配置策略；也可改用 `pull_request` 事件，但来自 fork 的 PR 令牌是只读的，将无法写入标签。

## 7. 安全与合规

- **密钥**：`userdata/`、`userdata/config.json`、`.env`、`*token*`、`*.pat` 均被 `.gitignore` 排除。API Key 与 GitHub Token 只允许通过环境变量或运行时配置注入，绝不写盘、绝不进提交。若你怀疑自己误提交了凭据，请立即撤销并轮换，并在 Issue 里说明（不要贴出内容）。
- **安全漏洞**：请不要开公开 Issue，改为私下联系维护者。
- **协议版权**：官方协议文档与 SDK 版权归 DG-LAB 所有，协议文档未经授权不得商用。本项目只重新实现了协议交互逻辑，**请勿把官方文档原文或官方 SDK 源码复制进仓库**。新增协议实现时请注明依据的公开文档链接。
- **使用免责**：本项目为第三方开源实现，与 DG-LAB 官方无隶属关系；请遵守设备厂商安全指引，从低强度开始，理性、安全使用。

## 8. 许可证

本项目代码采用 MIT License。贡献即表示你同意你的贡献以同样许可证发布，并确认你有权提交这些代码。
