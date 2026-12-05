## 改动说明

<!-- 简述做了什么、为什么这样做 -->

## 关联 Issue

Closes #

## 改动类型

- [ ] 🐛 缺陷修复
- [ ] ✨ 新功能 / 新协议
- [ ] 🔌 插件或插件 API
- [ ] 📝 文档 / 模板
- [ ] 🧪 测试 / CI
- [ ] ♻️ 重构（不改行为）

## 自检清单

- [ ] `python -m compileall -q dglab_studio mcp_server.py tests` 通过
- [ ] `python -m pytest tests/ -q` 通过
- [ ] `python -m pytest tests/` 36 项单测通过
- [ ] 启动演示模式后 `python tests/smoke.py` 47 项通过
- [ ] 新增/修改的协议字节定义已对照 DG-LAB 官方文档，并补了单元测试
- [ ] 未引入任何 Token、API Key 或用户数据（`.env`、`userdata/`、`*token*` 均已被忽略）
- [ ] 若改动了配置项，README 与 `.env.example` 已同步

## 补充说明

<!--  Breaking change、需要手动迁移的步骤、截图等 -->

> 本项目默认不检查更新、不上传任何数据；所有控制都经过统一安全护栏与急停。新增控制入口请务必复用 `SafetyGuard`，不要绕过。
