DG-LAB Studio — Windows 便携版使用说明
============================================================

【运行】
  1. 解压本压缩包到任意目录（建议不要放在 C:\Program Files 下）。
  2. 双击 DG-LAB_Studio-vX.Y.Z-win64.exe。
  3. 稍等几秒（单文件版首次会解压运行时），浏览器会自动打开
     http://127.0.0.1:8765/ 。若没自动打开，手动访问该地址。
  4. 黑色的控制台窗口是服务进程，关闭它 = 退出程序。

【目录结构（首次运行后自动生成）】
  DG-LAB_Studio-vX.Y.Z-win64.exe   程序本体，升级时直接替换即可
  userdata/                         配置、主题背景图、自制波形（请勿删除）
    ├─ config.json
    ├─ plugins.json
    ├─ backgrounds/
    └─ waveforms/
  plugins/                          把单个 .py 插件放这里，重启后在「插件」页启用
  .env.example                     自定义 AI API 配置模板
  .env                             由 .env.example 复制改名而来（可选）
  使用说明.txt                     启动器自动生成的简要说明
  userdata/launcher.log            无控制台构建时的运行日志

【自定义 AI API】
  把 .env.example 复制为 .env，按需填写后重启程序：

    DG_STUDIO_AI_API_KEY=sk-xxxxxxxx
    DG_STUDIO_AI_BASE_URL=https://api.openai.com/v1
    DG_STUDIO_AI_MODEL=gpt-4o-mini
    # 也可以指向任意 OpenAI 兼容端点（本地 Ollama / vLLM / 中转服务等）

  也可以在网页「设置 → AI」里直接填写 Base URL / Key / 模型并点「测试连接」。
  API Key 只保存在内存或 .env 中，不会写进 config.json。

【蓝牙说明】
  EXE 版默认不打包 bleak，因此「BLE 直连」会自动使用模拟后端；
  请优先使用 DG-LAB App + WebSocket 中继（V3 端口 9999 / V4 端口 9998），
  扫码配对后同样可以控制全部官方协议。
  若确实需要电脑蓝牙直连，请使用 Python 源码版并额外安装：
      pip install -e ".[ble]"       （Windows 上需要可用的 BLE 适配器）

【端口冲突】
  若 8765 / 9999 / 9998 被占用，可用命令行参数指定：
      DG-LAB_Studio-vX.Y.Z-win64.exe --port 8877 --v3-port 19999 --v4-port 19998
  其他可用参数：--no-browser（不自动开浏览器）、--demo（连接模拟设备）、--host。

【校验】
  Release 页面附带的 SHA256SUMS.txt 可用于核对下载文件完整性：
      certutil -hashfile DG-LAB_Studio-vX.Y.Z-win64.exe SHA256

【安全与免责】
  所有控制指令都经过软件内的强度上限、单次步长、会话时长与急停机制。
  请遵守 DG-LAB 官方安全规范，循序渐进、勿在无人看护时使用。
  本工具仅用于学习与技术验证，与 DG-LAB 官方无关联。
