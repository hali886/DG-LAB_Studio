# DG-LAB Studio

[![CI](https://github.com/hali886/DG-LAB_Studio/actions/workflows/ci.yml/badge.svg)](https://github.com/hali886/DG-LAB_Studio/actions/workflows/ci.yml)
[![Python](https://img.shields.io/badge/Python-3.10%2B-blue.svg)](https://www.python.org/)
[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)

> 基于 DG-LAB 官方全协议的**模块化 Python 控制工作台**。
> 有蓝牙可直连设备；**没有蓝牙也能用** —— 通过 DG-LAB App + WebSocket 中继控制。

一个本地运行的 Web 应用（FastAPI + 原生前端，无构建步骤）：把 DG-LAB 官方公开的 BLE、SOCKET 协议统一封装成一套传输层，在此之上提供手动控制、波形工坊、插件联动、AI 控制与主题定制。所有控制指令都经过同一套安全护栏与急停机制。

---

## 特性

- **全协议覆盖**：郊狼 3.0 / 2.0、爪印、灵猫、负鼠、旧 SOCKET V2/V3、官方 WebSocket V4，以及无设备的演示模式。
- **没有蓝牙也能用**：内置 V3(9999) / V4(9998) 中继服务端，DG-LAB App 扫码即可接入；控制端也可连接外部中继。
- **强模块化**：传输层 / 控制器 / 插件 / AI / API / UI 分层隔离，插件丢进 `plugins/` 即自动发现。
- **插件管理页**：启用、禁用、热重载、配置持久化、自定义命令与自定义面板。
- **AI 控制**（v0.2.5 增强）：MCP 风格工具集（15 个工具）+ 离线规则引擎（无需 API Key）/ 兼容 18 家模型服务的自定义 API，Agent 聊天式界面、Token 自动获取模型、自定义人设，附 stdio MCP 桥。
- **波形工坊**：内置官方呼吸/潮汐波形，支持导入官方 App `.pulse`、**zip 批量导入**、Canvas 绘制、导出为官方 8 字节 HEX 帧；波形可**自定义分类**。
- **多设备并发**（v0.2.4）：同时连接多台主机与配件，切换活动设备、单独断开，急停作用于全部设备。
- **AB 通道同步**（v0.2.4）：强度同步（同值 / 镜像）与波形同步（同值 / 镜像 / 偏移），对齐官方安卓 App。
- **一键开火**（v0.2.4）：按住输出自定义强度或波形，松开自动恢复按下前的状态，带最长按住保护与失焦自动释放。
- **设备联动与配件页**（v0.2.4）：事件规则引擎（如爪印按下 → 开火）、爪印 / 灵猫 / 负鼠具名指令，无硬件也能模拟验证。
- **关于与赞助**（v0.2.4）：作者信息、仓库、GitHub 主页、邮箱、B 站与爱发电入口。
- **Agent 聊天式 AI 界面**（v0.2.5）：左侧多会话栏、欢迎区人设切换、底部居中大输入框；会话保存在浏览器本地，可新建 / 切换 / 删除。
- **独立设置页**（v0.2.5）：设置保持为左侧导航的独立页面，原有外观 / 安全 / 更新渠道不变，并在同页新增「AI 助手设置」卡片。
- **模型自动发现**（v0.2.5）：内置 18 家服务预设，填入 API Token 后自动拉取 `/models` 并下拉选择；兼容 Ollama / LM Studio / vLLM 等本地无 Key 端点。
- **自定义 AI 人设**（v0.2.5）：5 套内置 + 自定义 CRUD，上下文轮数与回复多样性可调；人设不影响安全护栏。
- **可视化联动规则**（v0.2.5）：官方 App 风格触发器 / 条件 / 动作参数编辑器与 5 套可一键套用的玩法模板。
- **程序化模式**：线性渐变、正弦呼吸、随机、节奏波形、平台维持。
- **界面可定制**：CSS 变量主题、5 套预设、自定义配色、背景图 / 模糊 / 透明度。
- **更新渠道走 GitHub**：**默认不检查更新**，仅在设置页手动触发。
- **Windows 单文件 EXE**：无需 Python 环境，Release 直接下载，用户数据便携持久化。
- **安全优先**：A/B 通道上限、单次步长、会话时长、急停、AI 独立强度上限、波形帧合法性校验、密钥不落盘。

---

## 协议覆盖

| 传输 key | 协议 / 设备 | 需要电脑蓝牙 | 说明 |
|---|---|---|---|
| `ble_v3` | 郊狼 3.0 · BLE V3（`B0`/`BF`/`B1`） | 是 | 官方推荐，`0x180C` / 写 `0x150A` / 通知 `0x150B`，每 100ms 写 20 字节 |
| `ble_v2` | 郊狼 2.0 · BLE V2（`PWM_AB2`/`A34`/`B34`） | 是 | 兼容旧设备，V3 波形自动降级为 X/Y/Z |
| `ble_pawprints` | 爪印无线按钮 V1.1 | 是 | 输入型配件，按键 / 姿态 / 触发事件 |
| `ble_civet` | 灵猫边缘控制传感器 V1 | 是 | 输入型配件，气压上报 |
| `ble_opossum` | 负鼠振动控制器 V1 | 是 | 输出型配件，振动波形与按键状态 |
| `socket_v4` | 官方 WebSocket V4 RPC | **否** | 推荐的无蓝牙路线，走 DG-LAB App 中继 |
| `socket_v3` | 旧 SOCKET V2/V3 | **否** | 兼容旧版 App / 旧协议 |
| `mock` | 演示模式 · 无设备模拟 | **否** | 完整体验界面、插件、AI 与波形逻辑 |

> 未安装 `bleak` 或电脑无蓝牙时，BLE 后端会自动降级为模拟后端，程序仍可正常启动。

---

## Windows 免安装版（EXE）

不想装 Python？直接下载打包好的单文件程序：

- 前往 [Releases](https://github.com/hali886/DG-LAB_Studio/releases) 下载
  `DG-LAB_Studio-v0.2.5-win64.exe`（单文件）或
  `DG-LAB_Studio-v0.2.5-win64.zip`（便携包，含使用说明与 `.env.example`）。
- 双击运行，稍等几秒后浏览器自动打开 `http://127.0.0.1:8765/`；
  **黑色控制台窗口是服务进程，关闭它即退出程序**。
- 首次运行会在 exe 同目录生成 `userdata/`（配置、背景图、自制波形）与
  `plugins/`（放单个 `.py` 插件）。升级时只替换 exe，用户数据不会丢。
- 自定义 AI API：把 `.env.example` 复制为 `.env` 填写 Key / Base URL / 模型，
  或直接在「⚙ 设置 → AI」里填写并测试连接；细节见 `README_WINDOWS.txt`。
- EXE 由 [Build Windows EXE 工作流](.github/workflows/build-exe.yml) 在
  `windows-latest` 上构建，上传前会做启动自检；Release 附带
  `SHA256SUMS.txt` 用于校验下载完整性。

> EXE 版不打包 `bleak`，因此「BLE 直连」会自动降级为模拟后端；请优先使用
> **DG-LAB App + WebSocket 中继**（不需要电脑蓝牙）。确实需要蓝牙直连时，
> 请用下面的 Python 源码版并额外安装 `bleak`。
>
> v0.2.5 便携版内置 Agent 聊天式 AI 界面、独立设置页（含 AI 助手设置卡片）、模型自动获取与
> 可视化联动规则；v0.2.4 起的「同步与开火」「设备与联动」「关于与赞助」页面及
> 官方 `.pulse` / zip 批量导入同样可用。完整更新内容见
> [CHANGELOG.md](CHANGELOG.md)。

想自己构建（在哪个平台构建就产出哪个平台的可执行文件）：

```bash
pip install -r requirements.txt "pyinstaller>=6.3,<7"
python -m PyInstaller --clean --noconfirm --distpath dist --workpath build packaging/dglab_studio.spec
```

> 注意：PyInstaller 不支持交叉编译，Windows EXE 只能在 Windows 上生成；
> Linux 上执行上面的命令会得到 Linux 可执行文件。

---

## 安装

需要 **Python >= 3.10**。

```bash
git clone https://github.com/hali886/DG-LAB_Studio.git
cd DG-LAB_Studio

# 方式一：可编辑安装（推荐）
pip install -e .

# 方式二：仅装依赖
pip install -r requirements.txt

# 需要真实 BLE 直连时，额外安装可选依赖
pip install -e ".[ble]"        # 或 pip install bleak>=0.22

# 需要跑测试 / 本地开发时
pip install -e ".[dev]"
```

> 二维码配对依赖 `qrcode[pil]`（已列入核心依赖），BLE 依赖 `bleak` 始终可选 —— 没装也能启动，BLE 后端会自动降级为模拟后端。

---

## 快速开始

```bash
# 演示模式（无需任何硬件，启动后自动打开浏览器）
dglab-studio --demo
# 或
python -m dglab_studio --demo
```

浏览器打开 **http://127.0.0.1:8765/** ，左侧导航包含：控制台、连接与协议、波形工坊、插件管理、AI 助手、同步与开火、设备与联动、设置与更新、关于与赞助；左侧「设置与更新」进入独立设置页，v0.2.5 的 AI 助手设置已并入该页。

常用参数：

```bash
dglab-studio --demo --no-browser --http-port 8765   # 不自动开浏览器
dglab-studio --host 0.0.0.0 --v4-port 9998 --v3-port 9999
```

中继服务随主程序一起启动：V4 在 `9998`、V3 在 `9999`（可在设置或环境变量中修改）。

---

## 三种连接路线

**① 有蓝牙 · 直连设备（V3 推荐）**
在「连接与协议」页选择 `ble_v3` → 扫描 → 连接。程序会按官方要求重连后重新写入 `BF` 软上限。

**② 无蓝牙 · 通过 DG-LAB App 中继（推荐给台式机）**
1. 选择 `socket_v4`（或 `socket_v3`）并连接；
2. 页面会显示配对二维码（也可由 `/api/qr.png` 生成）；
3. 用 DG-LAB App 扫码连接；手机通过蓝牙连设备，电脑完全不需要蓝牙；
4. 二维码里的局域网地址需保证手机与电脑在同一网络。

**③ 无硬件 · 演示模式**
`--demo` 或选择 `mock`，所有控制仍经过安全护栏与事件总线，适合开发插件和调试界面。

---

## 波形

- 内置官方「呼吸」「潮汐」及脉冲、正弦、轻敲等波形（`waveforms/`）。
- 「波形工坊」用 Canvas 拖动绘制强度曲线，自动生成官方 8 字节 HEX 帧（每帧 100ms，4 组 25ms 子帧）。
- **官方 App `.pulse`**（v0.2.4）：手机 App 导出的 `.pulse` 文本可直接导入，程序解析休息时长、播放速率、小节与强度锚点，近似换算为官方 HEX 帧（对齐官方 50 秒队列，最多 500 帧）；兼容 URL 编码、base64 与 `preset-A:` 包装。
- **zip 批量导入**（v0.2.4）：直接导入 App 批量导出的压缩包，**zip 内一级目录名自动成为分类**；单个 `.pulse` 文件同样支持。
- **自定义分类**（v0.2.4）：新增 / 重命名 / 删除分类，把波形归入分类并按分类筛选。
- 支持导入 / 导出：JSON、官方 HEX 数组、`A:[...]` / `pulse-A:[...]`、CSV / 文本、旧版集合 `.txt`。
- 帧格式示例（频率 10、强度 100）：`0A0A0A0A64646464`。

REST 示例：

```bash
# 导入官方 App .pulse 单文件，或 zip 批量包
curl -X POST http://127.0.0.1:8765/api/waveforms/import-archive -F 'file=@my.pulse'
curl -X POST http://127.0.0.1:8765/api/waveforms/import-archive -F 'file=@批量导出.zip'

# 分类：查看 / 新增 / 归入 / 筛选
curl http://127.0.0.1:8765/api/waveforms/categories
curl -X POST http://127.0.0.1:8765/api/waveforms/categories \
  -H 'Content-Type: application/json' -d '{"name":"我的分类"}'
curl -X PUT http://127.0.0.1:8765/api/waveforms/breath/category \
  -H 'Content-Type: application/json' -d '{"category":"我的分类"}'
curl 'http://127.0.0.1:8765/api/waveforms?category=我的分类'

# 文本导入（HEX 数组）
curl -X POST http://127.0.0.1:8765/api/waveforms/import-text \
  -H 'Content-Type: application/json' \
  -d '{"text":"[\"0A0A0A0A64646464\",\"0A0A0A0A00000000\"]","filename":"my.json"}'
```

---

## 插件开发

在**项目根目录的 `plugins/`** 放一个 `.py` 文件即可被自动发现（内置示例见 `dglab_studio/plugins/builtin/`）。插件拿到的 `ctx.controller` 与界面走的是**同一套安全限制**。

```python
# plugins/hello.py
from dglab_studio.plugins.base import Plugin, PluginManifest

class HelloPlugin(Plugin):
    manifest = PluginManifest(
        id="hello", name="示例插件", version="1.0.0",
        description="收到游戏事件时播放一段波形", author="you",
        permissions=["device.control"],
    )

    async def on_enable(self):
        self.ctx.log.info("hello 已启用")

    async def on_event(self, event: dict):
        # 订阅事件总线上的全部事件（可用 event["topic"] 过滤）
        if event.get("topic") == "game.damage":
            await self.ctx.play("tap", channel="A")

    def commands(self):
        # 暴露给 REST / UI：POST /api/plugins/hello/command/ping
        return {"ping": lambda payload: {"pong": True}}

    def panel_html(self):
        return "<p>插件管理页里的自定义面板</p>"
```

- 生命周期钩子：`on_load` / `on_enable` / `on_disable` / `on_unload` / `on_event` / `tick`（设 `tick_interval > 0` 启用周期任务）。
- 便捷方法：`ctx.set_strength()`、`ctx.play()`、`ctx.stop()`、`ctx.emit()`、`ctx.status()`。
- 管理页支持启用 / 禁用 / **热重载** / 配置持久化；配置写在 `userdata/plugins.json`（不入库）。

内置插件：`game_link`（HTTP / JSONL 游戏事件联动）、`sensor_bridge`（爪印 / 灵猫 / 负鼠 / App 反馈联动）。

---

## AI 控制与 MCP

- 内置 **15 个 MCP 风格工具**：状态查询、协议列举、扫描、连接、强度、波形、程序模式、急停等。
- 默认使用**离线规则引擎**（`local`），无需 API Key；也可接入**任意自定义 API**（OpenAI 兼容端点，见下节）。
- `allow_control=false` 时 AI 只返回计划、不下发指令；AI 有**独立强度上限**（默认 60）。
- v0.2.5 起支持 Agent 聊天式界面、多会话、模型自动发现、自定义人设、上下文轮数与回复多样性，详见下方 [v0.2.5 章节](#v025ai-界面模型自动发现与可视化联动)。
- 附 `mcp_server.py`（stdio JSON-RPC 桥），可接入 Claude Desktop / Claude Code 等 MCP 客户端：

```json
{
  "mcpServers": {
    "dglab-studio": {
      "command": "python",
      "args": ["/绝对路径/DG-LAB_Studio/mcp_server.py"]
    }
  }
}
```

> 桥接只转发到 Studio 的 HTTP API，**不绕过**安全护栏。工具设计参考了社区项目 `iflow-mcp/0xnullai-dg-mcp` 并做了扩展。

---

## 自定义 AI API

**可以用你自己的 API。** AI 控制不绑定任何厂商：凡是兼容 OpenAI `Chat Completions` 且支持 `tools` / `tool_choice`（function calling）的端点都能直接接入 —— 官方 OpenAI、第三方大模型、本地 Ollama / LM Studio / vLLM，或你自己写的兼容服务都行。

### 方式一：界面配置（推荐）

「⚙ 设置 → AI」：从 **18 家服务预设**里选一个（自动填 Base URL 与推荐模型），填入 `API Key`，点 **自动获取模型** 后从下拉列表选择（也可手填或搜索），再点 **保存配置**。配置立即生效，无需重启。v0.2.5 起还可在这里自定义人设、上下文轮数与回复多样性。

`API Key` 只保存在进程内存里，**不写盘、不进 git**；已配置时输入框会提示「留空保持不变」。若配置不完整（例如漏填 Key），状态区会明确提示已回落到离线引擎，而不是静默失效。**显式选择 Ollama / LM Studio / vLLM 本地预设时无需 API Key** 即可直连本机端点。

### 方式二：`.env` / 环境变量

复制 `.env.example` 为 `.env` 后填写：

```env
DG_STUDIO_AI_PROVIDER=openai        # local = 强制离线；openai = 自定义 API；留空则填了 Key 就自动启用
DG_STUDIO_AI_BASE_URL=https://api.openai.com/v1
DG_STUDIO_AI_API_KEY=sk-你的密钥
DG_STUDIO_AI_MODEL=gpt-4o-mini
```

只填 `DG_STUDIO_AI_API_KEY` 也会自动切换到自定义 API（未指定 `Base URL` 时默认 OpenAI 端点）。真实环境变量优先于 `.env` 里的值，两种方式可混用；界面配置不会写回 `.env`。

### 常见兼容端点

| 服务 | Base URL | 备注 |
| --- | --- | --- |
| OpenAI | `https://api.openai.com/v1` | 默认值 |
| DeepSeek | `https://api.deepseek.com/v1` | 需选支持 function calling 的模型 |
| 通义千问 | `https://dashscope.aliyuncs.com/compatible-mode/v1` | 兼容模式 |
| Moonshot | `https://api.moonshot.cn/v1` | |
| 智谱 GLM | `https://open.bigmodel.cn/api/paas/v4` | |
| 硅基流动 | `https://api.siliconflow.cn/v1` | `/models` 可列出全部开源模型 |
| OpenRouter | `https://openrouter.ai/api/v1` | 一个 Key 访问数百个模型 |
| Google Gemini | `https://generativelanguage.googleapis.com/v1beta/openai` | 兼容模式，`models/` 前缀自动去掉 |
| Ollama（本机） | `http://127.0.0.1:11434/v1` | 需选支持 tools 的模型，无需 Key |
| LM Studio（本机） | `http://127.0.0.1:1234/v1` | 无需 Key |
| 自建 / vLLM | `http://<host>:<port>/v1` | 任意兼容实现 |

> 端点只需实现 `POST {base_url}/chat/completions`，接受 `model` / `messages` / `tools` / `tool_choice`，返回 `choices[0].message.tool_calls`；提供 `GET {base_url}/models`（或 Ollama `/api/tags`）即可使用「自动获取模型」。**不支持 function calling 的端点无法驱动 AI 控制**（对话仍可用，但不会调用工具）；「测试连接」会明确提示这一点。

### 安全与排错

- 所有工具调用统一由 `AIAgent` 执行，经过 `SafetyGuard.ai_check()` 与 AI 独立强度上限；`allow_control=false` 时只返回计划、不下发指令。
- 请求失败会自动回落到内置离线规则引擎，不会让控制中断。
- `API Key` 只从环境变量或运行时配置注入，`userdata/config.json` 中不会保存；`.env`、`*token*` 均被 `.gitignore` 排除。
- 若界面显示「已回落到离线规则引擎」，检查是否漏填 `API Key`，或提供者是否仍选着「本地规则引擎」。

---

## 主题与配置

- 设置页可切换 5 套预设、自定义强调色、上传背景图、调整模糊与透明度。
- 配置保存在 `userdata/config.json`（已被 `.gitignore` 忽略）；密钥**只从环境变量读取，不写入配置文件**。
- 复制 `.env.example` 为 `.env` 可配置 AI、更新渠道、监听端口等：

```env
DG_STUDIO_AI_PROVIDER=             # 留空时填了 Key 自动启用自定义 API
DG_STUDIO_AI_BASE_URL=https://api.openai.com/v1
DG_STUDIO_AI_API_KEY=              # 可选，留空用离线引擎
DG_STUDIO_AI_MODEL=gpt-4o-mini
DG_STUDIO_GITHUB_TOKEN=            # 可选，仅用于读取私有仓库 Releases
DG_STUDIO_UPDATE_REPO=hali886/DG-LAB_Studio
DG_STUDIO_HTTP_PORT=8765
DG_STUDIO_V3_PORT=9999
DG_STUDIO_V4_PORT=9998
```

---

## v0.2.5：AI 界面、模型自动发现与可视化联动

v0.2.5 重做 AI 助手页与设置界面，并把联动规则改成官方 App 风格的可视化配置。完整清单见 [CHANGELOG.md](CHANGELOG.md)。

### Agent 聊天式界面与多会话

「AI 助手」改为深色极简 Agent 窗口：左侧会话栏、中央欢迎标题、底部居中大输入框、右上角「连接设备」。会话保存在浏览器 `localStorage`，可新建 / 切换 / 删除；每轮对话按配置的上下文轮数携带历史，`POST /api/ai/chat` 支持 `history` 数组（最多 20 条）。欢迎区可直接切换当前生效的人设。

### 独立设置页（含 AI 助手设置）

设置保持为左侧导航的「设置与更新」独立页面，原有内容原样保留：左栏配色主题 / 背景图，右栏安全限制 / 更新渠道。v0.2.5 新增的 AI 能力以「AI 助手设置」卡片并入同一页面，包含：使用自己的 API（服务商预设 / Base URL / API Token / 自动获取模型 / 模型选择）、上下文与回复（上下文轮数 / 回复多样性）、AI 人设（内置 5 套 + 自定义 CRUD）、控制权限与连接、MCP 接入。AI 助手页的人设编辑按钮会跳转到设置页并滚动到该卡片。

### 18 家模型服务与自动发现

`ai/catalog.py` 内置 18 家预设。选择预设自动填 Base URL 与推荐模型；填入 API Token 后 `POST /api/ai/models` 会请求一次 `GET {base_url}/models`，把结果缓存到配置供下拉选择，也可手填模型名或在搜索框过滤。

返回体做了统一解析：`{"data":[{"id":...}]}`、`{"models":[{"name":"models/..."}]}`、`items`、`model_list`、字符串数组等；Ollama 原生 `/api/tags` 自动 fallback，Gemini `models/` 前缀自动去掉。该请求**只读、不改 provider、不保存 Token**。

本地端点：显式选择 `ollama` / `lmstudio` / `vllm` 预设且 Base URL 指向本机时，无需 API Key 也能直连；未选预设的旧配置仍严格回落离线规则引擎。

### 自定义人设与上下文

5 套内置人设（标准助手 / 温柔陪伴 / 活泼互动 / 专业冷静 / 安全优先）+ 自定义人设 CRUD，也支持直接编辑覆盖 `persona_text`。优先级：`persona_text` > 自定义人设 > 内置人设 > 默认。新增 `context_rounds`（0–20）与 `temperature`（0–2）配置，后者随 OpenAI 兼容请求一起下发。人设只影响语气，所有控制仍经过 `SafetyGuard`。

相关接口：`GET /api/ai/catalog`、`GET|POST /api/ai/models`、`GET|POST /api/ai/personas`、`POST /api/ai/personas/active`、`DELETE /api/ai/personas/{id}`。

```bash
# 填入 Token 后自动获取模型
curl -X POST http://127.0.0.1:8765/api/ai/models \
  -H 'Content-Type: application/json' \
  -d '{"base_url":"https://api.openai.com/v1","api_key":"sk-..."}'

# 新建自定义人设
curl -X POST http://127.0.0.1:8765/api/ai/personas \
  -H 'Content-Type: application/json' \
  -d '{"name":"我的玩法","prompt":"用活泼语气回复，遇到停止立即执行"}'
```

### 官方 App 风格可视化联动规则

「设备与联动」页改为可视化编辑器：分组触发器 → 条件运算 → 动作参数表单 → 目标设备 / 冷却 / 启停。`GET /api/links` 一次返回 14 个分组触发器、8 个带参数 schema 的动作、8 种条件运算、5 套玩法模板，以及可用波形与设备列表，界面据此动态渲染。

`POST /api/links/template` 可一键套用模板（一次加入多条规则，如「爪印按下 → 一键开火」）。原有规则的 topic / 条件 / 冷却匹配与 `POST /api/links/simulate` 模拟事件能力保持不变。

```bash
curl http://127.0.0.1:8765/api/links
curl -X POST http://127.0.0.1:8765/api/links/template \
  -H 'Content-Type: application/json' -d '{"template_id":"paw_fire"}'
```

---

## v0.2.4：多设备、同步、开火与联动

v0.2.4 把控制器从「单设备」升级为**多会话**，并新增「同步与开火」「设备与联动」「关于与赞助」三个页面。完整清单见 [CHANGELOG.md](CHANGELOG.md)。

### 多设备并发

连接第二台设备不再断开第一台。`GET /api/devices` 列出全部会话，`POST /api/devices/active` 切换活动设备，`DELETE /api/devices/{id}` 单独断开。不传 `device_id` 的旧接口仍作用于活动设备，急停与全部停止覆盖所有设备。

### AB 通道同步

在「同步与开火」页开启，对齐官方安卓 App：

| 类型 | 模式 | 行为 |
| --- | --- | --- |
| 强度同步 | `same` | 设置 A 时 B 写入同值 |
| 强度同步 | `mirror` | B 写入镜像互补值 |
| 波形同步 | `same` | 播放波形时另一通道输出相同帧 |
| 波形同步 | `mirror` / `offset` | 镜像 / 相位偏移帧 |

程序化模式会自行分别控制 A/B，此时跳过同步以免互相覆盖。

### 一键开火

按下前快照当前强度、波形与程序化模式；按下输出自定义强度或波形，松开**恢复快照**。带最长按住 watchdog、页面失焦 / 切换标签自动释放、请求串行队列；所有输出仍经过 `SafetyGuard`。

```bash
curl -X POST http://127.0.0.1:8765/api/fire/config \
  -H 'Content-Type: application/json' \
  -d '{"channel":"A","target":"strength","value":40,"max_hold":30}'
curl -X POST http://127.0.0.1:8765/api/fire/press     # 按下
curl -X POST http://127.0.0.1:8765/api/fire/release   # 松开，自动恢复
```

### 设备联动规则

规则监听事件总线（`sensor.event` / `game.event` / `device.state` / `device.report`），按 `topic` + `match` + `when` 条件 + `cooldown` 匹配，触发一键开火按下 / 松开、设置或增减强度、播放波形、清空、停止、急停等动作。内置「爪印按下 → 一键开火」等示例；`POST /api/links/simulate` 可手动注入事件，**没有硬件也能验证整条链路**。v0.2.5 起提供可视化编辑器与玩法模板。

### 配件控制

「设备与联动」页提供爪印（LED、数据流、随机触发、角度校准）、灵猫（气压流、气压归零、屏幕翻转）、负鼠（振动强度、清脉冲、全停）的具名指令白名单，经 `POST /api/accessories/command` 下发。

### 关于与赞助

「关于与赞助」页与 `GET /api/about` 共用 `about.py` 信息源：作者 `YuzuCatStudio`、仓库、[GitHub 个人主页](https://github.com/hali886)、邮箱 `hali886-mc@qq.com`、[哔哩哔哩主页](https://space.bilibili.com/3546818719778864) 与 [爱发电赞助](https://afdian.com/a/YuzuCatStudio)。

---

## 更新

软件内保留 GitHub 更新渠道，**默认不检查更新**（启动时不发起任何网络请求）。在「设置与更新」页手动点击「检查更新」才会访问 GitHub Releases API；当前目录是 git 仓库时可执行 `git pull --ff-only`。

---

## 安全说明

- A/B 通道强度上限（默认 100）、单次步长限制（默认 20）、可选会话时长与二次确认。
- **急停**：立即把两通道写为绝对零；急停期间拒绝一切非零写入。
- 波形帧必须通过 `^[0-9A-Fa-f]{16}$` 校验，非法帧直接拒绝。
- AI 独立上限、插件与手动控制共用同一 `SafetyGuard`。
- `.gitignore` 排除 `.env`、`*token*`、`*.pat`、`credentials.json`、`userdata/` 等；配置对外接口对密钥脱敏。

> 本项目涉及电刺激设备，请务必遵守设备厂商的安全指引，从低强度开始，理性、安全使用。作者不对使用后果承担责任。

---

## 测试

```bash
# 协议字节级单测（用官方 README 的真实示例字节做断言）
python tests/test_codec.py          # 或 pytest tests/

# 端到端冒烟测试：先启动服务
python -m dglab_studio --demo --no-browser
python tests/smoke.py              # 47 项，含 V3/V4 中继真实 WebSocket 帧
```

当前状态：单元测试 **36/36**（含 v0.2.4 / v0.2.5 专项用例）、端到端冒烟 **47/47**、v0.2.5 全链路 API **37/37**、Chromium 真实浏览器 **27/27** 全部通过。

每次 `push` / Pull Request 都会由 GitHub Actions（[`.github/workflows/ci.yml`](.github/workflows/ci.yml)）在 Python **3.10 / 3.11 / 3.12** 上自动执行编译检查、单测与上述端到端冒烟测试（演示模式启动服务后跑 V3/V4 中继真实帧）。

---

## 项目结构

```
dglab_studio/
├── protocols/          # 协议与传输实现（ble/ socket/ mock/ codec.py）
│   ├── codec.py        # 官方协议字节级编解码（纯函数）
│   ├── ble/            # V3、V2、爪印、灵猫、负鼠、BLE 后端
│   └── socket/         # V3/V4 中继服务端与控制端客户端
├── core/               # 控制器、安全护栏、波形库、程序化模式
│   ├── pulse.py        # 官方 App .pulse 波形解析（v0.2.4）
│   └── automation.py   # AB 同步 / 一键开火 / 设备联动规则引擎（v0.2.4 / v0.2.5 可视化目录）
├── plugins/            # 插件基类、管理器、内置插件
├── ai/                 # MCP 风格工具、Provider、Agent
│   └── catalog.py      # 模型厂商预设 / 人设 / 模型自动发现（v0.2.5）
├── api/                # FastAPI HTTP / WebSocket 路由
│   ├── ai.py           # AI 对话 / 配置 / 模型 / 人设（v0.2.5 扩展）
│   └── extras.py       # 多设备 / 同步 / 开火 / 联动 / 配件 / 关于（v0.2.4 / v0.2.5）
├── web/                # 本地 SPA（HTML / CSS / JS）
├── config.py           # 配置持久化
├── events.py           # 事件总线
├── about.py            # 作者、赞助与链接统一信息源（v0.2.4）
├── updater.py          # GitHub 更新渠道
└── app.py              # 应用组装
plugins/                # ← 你的自定义插件放这里（自动发现）
waveforms/              # 内置波形
tests/                  # 单测与冒烟测试（含 test_v024.py / test_v025.py）
mcp_server.py           # MCP stdio 桥
CHANGELOG.md            # 版本更新日志
```

核心设计：`Transport` 抽象 + `TransportRegistry` 让上层只依赖统一接口；`EventBus` 让协议层、插件、AI、UI 松耦合；`DeviceController` 作为唯一门面；`SafetyGuard` 拦截所有控制来源。

---

## 许可证与第三方声明

本项目代码采用 **MIT License**，见 [LICENSE](LICENSE)。

协议实现依据 DG-LAB 官方开源仓库 `dungeonlab-open` 的公开文档编写（`dglab-bluetooth-protocol`、`dglab-websocket-server`、`dglab-kit` 等）。**官方协议文档与 SDK 的版权及授权归 DG-LAB 所有**：协议文档明确声明「未经授权请勿将本内容用于任何商业用途」，SDK 仓库采用 GPL-3.0。本仓库仅重新实现协议交互逻辑，未复制官方文档原文或官方 SDK 源码。商业使用请先与 DG-LAB 官方联系取得授权。

本项目与 DG-LAB 官方无隶属或背书关系。

---

## 贡献

欢迎提 Issue 与 PR。开发环境、扩展方式、提交规范与安全护栏要求见 [CONTRIBUTING.md](CONTRIBUTING.md)；PR 会按改动路径、标题与规模自动打标签。
