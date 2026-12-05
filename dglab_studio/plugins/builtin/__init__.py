"""内置插件包（由 PluginManager 扫描目录加载，无需在此显式导入）。"""

from . import game_link, sensor_bridge  # noqa: F401

__all__ = ["game_link", "sensor_bridge"]
