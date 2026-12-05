"""DG-LAB Studio —— 模块化设备控制工作台。

分层：
    protocols/  协议层（BLE 直连 + WebSocket 中继，全部自行实现）
    core/       控制核心（统一控制器、安全、波形、调度）
    plugins/    插件系统（用户可自行扩展）
    ai/         AI 控制（MCP 风格工具集 + 多提供者）
    api/        HTTP / WebSocket 接口
    web/        本地 Web 界面

设计目标：协议、控制逻辑、界面、扩展能力彼此解耦；任一传输方式
（蓝牙 / 无线中继 / 模拟）都可替换，上层 API 保持一致。
"""

__version__ = "0.2.5"
__app_name__ = "DG-LAB Studio"

from . import protocols  # noqa: F401  确保协议注册
