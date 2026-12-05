"""配置 / 主题 / 背景图 API。"""

from __future__ import annotations

import re
import uuid
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Body, File, HTTPException, UploadFile

from ..config import USERDATA
from .deps import context

router = APIRouter(prefix="/api", tags=["theme"])

PRESETS = {
    "aurora": {"accent": "#6c8cff", "accent_soft": "#8aa2ff",
               "bg": "#0b0e17", "surface": "#141927", "surface_alt": "#1b2233",
               "text": "#eef2ff", "text_muted": "#8d97b0"},
    "sakura": {"accent": "#ff7fa8", "accent_soft": "#ffb3c9",
               "bg": "#160d16", "surface": "#241725", "surface_alt": "#30202f",
               "text": "#fff0f6", "text_muted": "#bfa0b2"},
    "mint": {"accent": "#38d39f", "accent_soft": "#7ce8c4",
             "bg": "#071410", "surface": "#0e201b", "surface_alt": "#153026",
             "text": "#e8fff6", "text_muted": "#8bb8a8"},
    "sunset": {"accent": "#ff9f5a", "accent_soft": "#ffc48c",
               "bg": "#150d0a", "surface": "#25160f", "surface_alt": "#332016",
               "text": "#fff3e8", "text_muted": "#c0a08c"},
    "mono": {"accent": "#d7dce8", "accent_soft": "#f0f2f7",
             "bg": "#0a0a0c", "surface": "#16171b", "surface_alt": "#212329",
             "text": "#f5f6fa", "text_muted": "#9498a6"},
}

ALLOWED_EXT = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp"}
MAX_SIZE = 8 * 1024 * 1024


@router.get("/config")
async def get_config() -> dict[str, Any]:
    return context().config.public_dict()


@router.post("/config")
async def update_config(body: dict[str, Any] = Body(...)) -> dict[str, Any]:
    cfg = context().config.update(body)
    if "theme" in body:
        await context().bus.emit("theme.changed", {"theme": cfg.theme.__dict__},
                                 source="ui")
    return context().config.public_dict()


@router.get("/theme/presets")
async def theme_presets() -> dict[str, Any]:
    return {"presets": {k: {"name": k, **v} for k, v in PRESETS.items()}}


@router.post("/theme/background")
async def upload_background(file: UploadFile = File(...)) -> dict[str, Any]:
    ext = Path(file.filename or "").suffix.lower()
    if ext not in ALLOWED_EXT:
        raise HTTPException(400, f"仅支持 {', '.join(ALLOWED_EXT)}")
    data = await file.read()
    if len(data) > MAX_SIZE:
        raise HTTPException(400, "图片不能超过 8MB")
    folder = USERDATA / "backgrounds"
    folder.mkdir(parents=True, exist_ok=True)
    name = f"{uuid.uuid4().hex[:12]}{ext}"
    (folder / name).write_bytes(data)
    url = f"/static/user/{name}"
    context().config.update({"theme": {"background_image": url}})
    return {"url": url, "size": len(data)}


@router.post("/theme/background-url")
async def set_background_url(body: dict[str, Any] = Body(...)) -> dict[str, Any]:
    url = str(body.get("url", ""))
    if url and not re.match(r"^(https?://|data:image/|/static/user/)", url):
        raise HTTPException(400, "仅支持 http(s) / data:image / 已上传的静态图片")
    context().config.update({"theme": {"background_image": url}})
    return {"url": url}


@router.delete("/theme/background")
async def clear_background() -> dict[str, Any]:
    context().config.update({"theme": {"background_image": ""}})
    return {"url": ""}
