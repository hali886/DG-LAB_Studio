"""插件管理器：发现、加载、启停、热重载、配置持久化、事件分发。"""

from __future__ import annotations

import asyncio
import importlib.util
import inspect
import json
import logging
import sys
from pathlib import Path
from typing import Any

from ..config import BUNDLE_ROOT, ROOT, USER_PLUGIN_DIR, USERDATA
from .base import Plugin, PluginContext

# 内置插件需要源文件（.py）才能被 importlib.util.spec_from_file_location
# 动态加载；PyInstaller 默认只打 .pyc，因此 spec 会把 builtin/*.py 作为
# 数据文件原样复制到资源根的同一相对路径下。
BUILTIN_PLUGIN_DIR = BUNDLE_ROOT / "dglab_studio" / "plugins" / "builtin"
STATE_PATH = USERDATA / "plugins.json"
logger = logging.getLogger("dglab_studio.plugins")


def _display_path(path: Path) -> str:
    """插件位置：资源根内用相对路径，外部用户目录用绝对路径。

    打包版的用户插件目录位于 exe 同目录（可写），不一定在资源根下，
    直接 relative_to(ROOT) 会抛 ValueError 导致插件列表接口 500。
    """
    try:
        return str(path.relative_to(ROOT))
    except ValueError:
        return str(path)


class LoadedPlugin:
    def __init__(self, ident: str, path: Path, instance: Plugin,
                 builtin: bool, error: str = "") -> None:
        self.ident = ident
        self.path = path
        self.instance = instance
        self.builtin = builtin
        self.error = error

    def as_dict(self) -> dict[str, Any]:
        m = self.instance.manifest
        return {
            "id": self.ident,
            "name": m.name or self.ident,
            "version": m.version,
            "description": m.description,
            "author": m.author,
            "permissions": list(m.permissions),
            "config_schema": m.config_schema,
            "homepage": m.homepage,
            "enabled": self.instance.enabled,
            "builtin": self.builtin,
            "path": _display_path(self.path),
            "error": self.error,
            "commands": list(self.instance.commands().keys()),
            "has_panel": bool(self.instance.panel_html()),
            "state": self.instance.public_state(),
        }


class PluginManager:
    def __init__(self, controller: Any, bus: Any, config: Any) -> None:
        self.controller = controller
        self.bus = bus
        self.config = config
        self.ctx = PluginContext(controller, bus, config, logger)
        self._plugins: dict[str, LoadedPlugin] = {}
        self._tasks: dict[str, asyncio.Task] = {}
        self._unsubscribe = None
        self._state = self._load_state()

    # ---- 状态持久化 -----------------------------------------------
    def _load_state(self) -> dict[str, Any]:
        try:
            return json.loads(STATE_PATH.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return {"enabled": ["game_link", "sensor_bridge"], "settings": {}}

    def _save_state(self, enabled_ids: list[str] | None = None) -> None:
        """持久化「用户期望的启用列表」与各插件配置。

        enabled_ids 允许关闭流程显式传入快照：stop() 会先把实例临时 disable，
        若此时再从 instance.enabled 推导，会把 enabled 写成空数组，
        导致下次启动所有插件都不再自动启用（关闭 ≠ 用户主动禁用）。
        settings 统一以文件名为 key，与 _load() 一致，避免用户插件
        manifest.id 与文件名不同时配置丢失。
        """
        USERDATA.mkdir(parents=True, exist_ok=True)
        if enabled_ids is None:
            enabled_ids = [p.ident for p in self._plugins.values() if p.instance.enabled]
        settings = {p.path.stem: p.instance.settings for p in self._plugins.values()}
        STATE_PATH.write_text(json.dumps({"enabled": enabled_ids, "settings": settings},
                                         ensure_ascii=False, indent=2), encoding="utf-8")

    # ---- 发现与加载 -----------------------------------------------
    def scan(self) -> None:
        # 打包版首次运行时自动创建用户插件目录（只读安装目录会静默跳过）。
        try:
            USER_PLUGIN_DIR.mkdir(parents=True, exist_ok=True)
        except OSError:
            pass
        paths = []
        if BUILTIN_PLUGIN_DIR.exists():
            paths += [(p, True) for p in sorted(BUILTIN_PLUGIN_DIR.glob("*.py"))
                      if not p.name.startswith("_")]
        if USER_PLUGIN_DIR.exists():
            paths += [(p, False) for p in sorted(USER_PLUGIN_DIR.glob("*.py"))
                      if not p.name.startswith("_")]
        found: dict[str, LoadedPlugin] = {}
        for path, builtin in paths:
            loaded = self._load(path, builtin)
            if loaded:
                found[loaded.ident] = loaded
        self._plugins = found
        logger.info("发现 %d 个插件: %s", len(found), ", ".join(found))

    def _load(self, path: Path, builtin: bool) -> LoadedPlugin | None:
        module_name = f"dglab_studio_plugin_{path.stem}_{abs(hash(str(path))) % 100000}"
        sys.modules.pop(module_name, None)
        try:
            spec = importlib.util.spec_from_file_location(module_name, path)
            if not spec or not spec.loader:
                return None
            module = importlib.util.module_from_spec(spec)
            sys.modules[module_name] = module
            spec.loader.exec_module(module)
            classes = [
                obj for _, obj in inspect.getmembers(module, inspect.isclass)
                if issubclass(obj, Plugin) and obj is not Plugin
                and obj.__module__ == module_name
            ]
            if not classes:
                return None
            cls = classes[0]
            settings = self._state.get("settings", {}).get(path.stem, {})
            instance = cls(self.ctx, settings)
            ident = instance.manifest.id or path.stem
            return LoadedPlugin(ident, path, instance, builtin)
        except Exception as exc:
            logger.exception("加载插件 %s 失败", path.name)
            instance = Plugin(self.ctx)
            instance.manifest = type(instance.manifest)(
                id=path.stem, name=path.stem, description=f"加载失败: {exc}")
            return LoadedPlugin(path.stem, path, instance, builtin, error=str(exc))

    async def start(self) -> None:
        self.scan()
        for ident in list(self._state.get("enabled", [])):
            if ident in self._plugins:
                await self.enable(ident, persist=False)
        self._unsubscribe = self.bus.subscribe("*", self._dispatch)
        await self.bus.emit("plugins.ready", {"count": len(self._plugins)},
                            source="plugins")

    async def stop(self) -> None:
        # 先快照「用户期望的启用列表」：关闭只是停止运行，不代表用户禁用，
        # 不能把清空后的瞬时状态写回磁盘，否则下次启动插件全部不会自动启用。
        enabled_snapshot = [p.ident for p in self._plugins.values()
                            if p.instance.enabled]
        for ident in enabled_snapshot:
            await self.disable(ident, persist=False)
        if self._unsubscribe:
            self._unsubscribe()
            self._unsubscribe = None
        self._save_state(enabled_snapshot)

    # ---- 启停 / 热重载 -------------------------------------------
    async def enable(self, ident: str, persist: bool = True) -> dict[str, Any]:
        loaded = self._plugins.get(ident)
        if not loaded:
            raise KeyError(f"插件不存在: {ident}")
        if loaded.error:
            raise RuntimeError(loaded.error)
        if loaded.instance.enabled:
            return loaded.as_dict()
        try:
            await loaded.instance.on_load()
            await loaded.instance.on_enable()
        except Exception as exc:
            loaded.error = str(exc)
            raise RuntimeError(f"启用插件失败: {exc}") from exc
        loaded.instance.enabled = True
        if loaded.instance.tick_interval > 0:
            self._tasks[ident] = asyncio.create_task(self._tick_loop(ident))
        if persist:
            self._save_state()
        await self.bus.emit("plugin.enabled", {"id": ident}, source="plugins")
        return loaded.as_dict()

    async def disable(self, ident: str, persist: bool = True) -> dict[str, Any]:
        loaded = self._plugins.get(ident)
        if not loaded:
            raise KeyError(ident)
        task = self._tasks.pop(ident, None)
        if task:
            task.cancel()
        if loaded.instance.enabled:
            try:
                await loaded.instance.on_disable()
            except Exception as exc:
                logger.exception("禁用插件 %s 出错", ident)
            loaded.instance.enabled = False
        if persist:
            self._save_state()
        await self.bus.emit("plugin.disabled", {"id": ident}, source="plugins")
        return loaded.as_dict()

    async def reload(self, ident: str) -> dict[str, Any]:
        old = self._plugins.get(ident)
        if not old:
            raise KeyError(ident)
        was_enabled = old.instance.enabled
        await self.disable(ident, persist=False)
        try:
            await old.instance.on_unload()
        except Exception:
            pass
        fresh = self._load(old.path, old.builtin)
        if not fresh:
            raise RuntimeError("重载后未找到 Plugin 子类")
        self._plugins[ident] = fresh
        if was_enabled and not fresh.error:
            await self.enable(ident, persist=False)
        self._save_state()
        return fresh.as_dict()

    # ---- 事件 / 命令 / 配置 ---------------------------------------
    async def _dispatch(self, event: dict[str, Any]) -> None:
        for loaded in list(self._plugins.values()):
            if not loaded.instance.enabled:
                continue
            try:
                await loaded.instance.on_event(event)
            except Exception as exc:
                logger.exception("插件 %s 处理事件出错", loaded.ident)
                await self.bus.emit("plugin.error",
                                    {"id": loaded.ident, "error": str(exc)},
                                    source="plugins")

    async def _tick_loop(self, ident: str) -> None:
        loaded = self._plugins.get(ident)
        if not loaded:
            return
        try:
            while loaded.instance.enabled:
                await asyncio.sleep(loaded.instance.tick_interval)
                await loaded.instance.tick()
        except asyncio.CancelledError:
            pass
        except Exception as exc:
            logger.exception("插件 %s 周期任务出错", ident)
            await self.bus.emit("plugin.error", {"id": ident, "error": str(exc)},
                                source="plugins")

    def list(self) -> list[dict[str, Any]]:
        return [p.as_dict() for p in self._plugins.values()]

    def get(self, ident: str) -> dict[str, Any] | None:
        loaded = self._plugins.get(ident)
        return loaded.as_dict() if loaded else None

    async def execute(self, ident: str, command: str,
                      payload: dict[str, Any] | None = None) -> Any:
        loaded = self._plugins.get(ident)
        if not loaded:
            raise KeyError(ident)
        if not loaded.instance.enabled:
            raise RuntimeError("插件未启用")
        handler = loaded.instance.commands().get(command)
        if not handler:
            raise KeyError(f"插件 {ident} 没有命令 {command}")
        result = handler(payload or {})
        if inspect.isawaitable(result):
            return await result
        return result

    def panel(self, ident: str) -> str:
        loaded = self._plugins.get(ident)
        return loaded.instance.panel_html() if loaded else ""

    def configure(self, ident: str, settings: dict[str, Any]) -> dict[str, Any]:
        loaded = self._plugins.get(ident)
        if not loaded:
            raise KeyError(ident)
        loaded.instance.settings.update(settings)
        self._save_state()
        return loaded.as_dict()
