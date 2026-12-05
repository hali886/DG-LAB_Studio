"""GitHub 更新渠道。

**默认不检查更新**：启动时不会发起任何网络请求，只有用户在设置页
点击「检查更新」时才会访问 GitHub Releases API。

渠道配置（repo / channel / token）保存在软件内；token 只从环境变量或
运行时设置读取，绝不写入配置文件或 git 记录。
"""

from __future__ import annotations

import asyncio
import re
import subprocess
import time
from pathlib import Path
from typing import Any

import requests

from . import __version__
from .config import IS_FROZEN, ROOT

RELEASES_API = "https://api.github.com/repos/{repo}/releases?per_page=20"


def _parse_version(text: str) -> tuple[int, ...]:
    nums = re.findall(r"\d+", (text or "").lstrip("vV"))
    return tuple(int(n) for n in nums[:3]) or (0,)


class Updater:
    def __init__(self, config: Any, bus: Any) -> None:
        self.config = config
        self.bus = bus
        self.current = __version__
        self.last_result: dict[str, Any] = {}

    def info(self) -> dict[str, Any]:
        cfg = self.config.data.update
        return {
            "current_version": self.current,
            "repo": cfg.repo,
            "channel": cfg.channel,
            "check_on_startup": cfg.check_on_startup,
            "configured": bool(cfg.repo),
            "last_checked": cfg.last_checked,
            "last_seen_version": cfg.last_seen_version,
            "releases_url": f"https://github.com/{cfg.repo}/releases" if cfg.repo else "",
            "repo_url": f"https://github.com/{cfg.repo}" if cfg.repo else "",
            "note": "默认不检查更新；仅在手动点击时访问 GitHub",
        }

    def startup_check(self) -> dict[str, Any]:
        """应用启动时调用：默认直接跳过，不产生任何网络请求。"""
        if not self.config.data.update.check_on_startup:
            return {"skipped": True, "reason": "默认不检查更新（可在设置页手动检查）"}
        return {"skipped": False, "manual": False}

    async def check(self, force: bool = True) -> dict[str, Any]:
        cfg = self.config.data.update
        if not cfg.repo:
            return {"configured": False,
                    "message": "尚未配置更新渠道，请在设置页填写 owner/repo"}
        url = RELEASES_API.format(repo=cfg.repo)
        headers = {"Accept": "application/vnd.github+json",
                   "User-Agent": "dglab-studio"}
        if cfg.token:
            headers["Authorization"] = f"Bearer {cfg.token}"

        def _get() -> list[dict[str, Any]]:
            resp = requests.get(url, headers=headers, timeout=12)
            resp.raise_for_status()
            return resp.json()

        try:
            releases = await asyncio.to_thread(_get)
        except Exception as exc:
            result = {"configured": True, "error": f"检查失败: {exc}",
                      "current_version": self.current}
            self.last_result = result
            return result
        if not isinstance(releases, list):
            return {"configured": True, "error": "GitHub 返回格式异常"}

        candidates = [r for r in releases
                      if cfg.channel != "stable" or not r.get("prerelease")]
        if not candidates:
            candidates = releases
        latest = candidates[0]
        tag = str(latest.get("tag_name") or "")
        newer = _parse_version(tag) > _parse_version(self.current)
        result = {
            "configured": True,
            "current_version": self.current,
            "latest_version": tag.lstrip("vV"),
            "update_available": newer,
            "name": latest.get("name") or tag,
            "notes": (latest.get("body") or "")[:3000],
            "html_url": latest.get("html_url") or "",
            "published_at": latest.get("published_at"),
            "prerelease": bool(latest.get("prerelease")),
            "assets": [{"name": a.get("name"), "size": a.get("size"),
                        "url": a.get("browser_download_url")}
                       for a in latest.get("assets", [])],
            "channel": cfg.channel,
        }
        self.config.update({"update": {
            "last_checked": time.strftime("%Y-%m-%d %H:%M:%S"),
            "last_seen_version": tag.lstrip("vV"),
        }})
        self.last_result = result
        await self.bus.emit("update.checked",
                            {"latest": result["latest_version"],
                             "available": newer}, source="updater")
        return result

    async def apply(self, mode: str = "git") -> dict[str, Any]:
        """执行更新。默认走 git pull（如果当前目录是 git 仓库）。"""
        cfg = self.config.data.update
        if mode == "git":
            if IS_FROZEN:
                return {"ok": False,
                        "message": "EXE 版不支持 git 更新，请到 GitHub Releases 下载新版",
                        "releases_url": self.info()["releases_url"]}
            if not (ROOT / ".git").exists():
                return {"ok": False,
                        "message": "当前目录不是 git 仓库，请到 GitHub Releases 手动下载"}
            try:
                proc = await asyncio.to_thread(
                    lambda: subprocess.run(
                        ["git", "-C", str(ROOT), "pull", "--ff-only"],
                        capture_output=True, text=True, timeout=60))
            except Exception as exc:
                return {"ok": False, "message": str(exc)}
            return {"ok": proc.returncode == 0,
                    "stdout": (proc.stdout or "")[-2000:],
                    "stderr": (proc.stderr or "")[-2000:],
                    "message": "已拉取最新代码，请重启软件" if proc.returncode == 0
                    else "git pull 失败，可手动下载 Release"}
        return {"ok": False, "message": f"未知更新方式: {mode}",
                "releases_url": self.info()["releases_url"]}
