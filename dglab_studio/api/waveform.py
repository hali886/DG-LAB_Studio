"""波形库 API：.pulse / zip 批量导入、自定义分类、绘制保存、导出。

静态路径（categories / import-archive）必须注册在 ``/{key}`` 之前，
否则会被动态段捕获。
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body, HTTPException, UploadFile, File, Query
from fastapi.responses import PlainTextResponse

from ..core.waveform import Waveform, from_steps
from .deps import context

router = APIRouter(prefix="/api/waveforms", tags=["waveform"])


def _waves():
    return context().controller.waves


def _controller():
    return context().controller


# ---- 分类（静态路由优先） -----------------------------------------
@router.get("/categories")
async def list_categories() -> dict[str, Any]:
    return {"categories": _waves().categories(),
            "usage": {c: len(_waves().list(c)) for c in _waves().categories()}}


@router.post("/categories")
async def add_category(body: dict[str, Any] = Body(...)) -> dict[str, Any]:
    try:
        return {"categories": _waves().add_category(str(body.get("name", "")))}
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc


@router.put("/categories/{name}")
async def rename_category(name: str, body: dict[str, Any] = Body(...)) -> dict[str, Any]:
    try:
        return {"categories": _waves().rename_category(name, str(body.get("name", "")))}
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc


@router.delete("/categories/{name}")
async def delete_category(name: str) -> dict[str, Any]:
    return {"categories": _waves().delete_category(name)}


@router.put("/{key}/category")
async def set_wave_category(key: str, body: dict[str, Any] = Body(...)) -> dict[str, Any]:
    category = str(body.get("category") or "未分类")
    if category not in _waves().categories():
        _waves().add_category(category)
    ok = _waves().set_category(key, category)
    if not ok:
        raise HTTPException(400, "内置波形不可改分类，或波形不存在")
    return {"ok": True, "key": key, "category": category}


# ---- 导入 ---------------------------------------------------------
@router.post("/import-archive")
async def import_archive(file: UploadFile = File(...)) -> dict[str, Any]:
    """导入 .pulse 单文件，或包含多个 .pulse 的 zip（DG-LAB 4 批量导出）。"""
    data = await file.read()
    if len(data) > 20 * 1024 * 1024:
        raise HTTPException(400, "压缩包超过 20MB 上限")
    try:
        return _waves().import_archive(data, file.filename or "")
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc


@router.post("/import")
async def import_waveform(file: UploadFile = File(...)) -> dict[str, Any]:
    """导入官方 .pulse / HEX 数组 / .dgwave.json / CSV / pulse- 文本。"""
    try:
        text = (await file.read()).decode("utf-8-sig")
        return _controller().waveform_import(text, file.filename or "")
    except (ValueError, UnicodeDecodeError) as exc:
        raise HTTPException(400, str(exc)) from exc


@router.post("/import-text")
async def import_text(body: dict[str, Any] = Body(...)) -> dict[str, Any]:
    try:
        return _controller().waveform_import(
            str(body.get("text", "")), str(body.get("filename", "pasted")))
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc


# ---- 波形本体 -----------------------------------------------------
@router.get("")
async def list_waveforms(category: str = Query("")) -> dict[str, Any]:
    return {"waveforms": _waves().list(category),
            "categories": _waves().categories(),
            "total": len(_waves().list())}


@router.post("")
async def save_waveform(body: dict[str, Any] = Body(...)) -> dict[str, Any]:
    """从编辑器保存：可传 frames 或 steps（曲线步骤）。"""
    if body.get("steps"):
        wf = from_steps(body["steps"], name=str(body.get("name") or "自定义波形"))
    elif body.get("frames"):
        wf = Waveform(name=str(body.get("name") or "自定义波形"),
                      frames=[str(f).upper() for f in body["frames"]],
                      description=str(body.get("description") or "在软件内绘制生成"),
                      channels=list(body.get("channels") or ["A"]),
                      loop=bool(body.get("loop", False)),
                      tags=list(body.get("tags") or []), source="drawn",
                      category=str(body.get("category") or "未分类"))
    else:
        raise HTTPException(400, "需要 frames 或 steps")
    context().safety.check_frames(wf.frames)
    key = _waves().save(wf, body.get("key"))
    return {**wf.to_dict(), "key": key}


@router.get("/{key}/export")
async def export_waveform(key: str, fmt: str = Query("json")) -> PlainTextResponse:
    try:
        text = _waves().export(key, fmt)
    except KeyError as exc:
        raise HTTPException(404, "波形不存在") from exc
    media = "text/csv" if fmt == "csv" else "application/json"
    return PlainTextResponse(text, media_type=media)


@router.get("/{key}")
async def get_waveform(key: str) -> dict[str, Any]:
    wf = _waves().get(key)
    if not wf:
        raise HTTPException(404, "波形不存在")
    return wf.to_dict()


@router.delete("/{key}")
async def delete_waveform(key: str) -> dict[str, Any]:
    ok = _waves().delete(key)
    if not ok:
        raise HTTPException(400, "内置波形不可删除，或文件不存在")
    return {"ok": True}
