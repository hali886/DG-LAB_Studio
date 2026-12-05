"""波形库 API：列表、绘制保存、导入、导出、删除。"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body, HTTPException, UploadFile, File, Query
from fastapi.responses import PlainTextResponse

from ..core.waveform import Waveform, from_steps
from .deps import context

router = APIRouter(prefix="/api/waveforms", tags=["waveform"])


def _waves():
    return context().controller.waves


@router.get("")
async def list_waveforms() -> dict[str, Any]:
    return {"waveforms": _waves().list()}


@router.get("/{key}")
async def get_waveform(key: str) -> dict[str, Any]:
    wf = _waves().get(key)
    if not wf:
        raise HTTPException(404, "波形不存在")
    return wf.to_dict()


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
                      tags=list(body.get("tags") or []), source="drawn")
    else:
        raise HTTPException(400, "需要 frames 或 steps")
    context().controller.safety.check_frames(wf.frames)
    key = _waves().save(wf, body.get("key"))
    return {**wf.to_dict(), "key": key}


@router.post("/import")
async def import_waveform(file: UploadFile = File(...)) -> dict[str, Any]:
    """导入官方 HEX 数组 / .dgwave.json / CSV / pulse- 文本。"""
    try:
        text = (await file.read()).decode("utf-8-sig")
        result = context().controller.waveform_import(text, file.filename or "")
        return result
    except (ValueError, UnicodeDecodeError) as exc:
        raise HTTPException(400, str(exc)) from exc


@router.post("/import-text")
async def import_text(body: dict[str, Any] = Body(...)) -> dict[str, Any]:
    try:
        return context().controller.waveform_import(
            str(body.get("text", "")), str(body.get("filename", "pasted")))
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc


@router.get("/{key}/export")
async def export_waveform(key: str, fmt: str = Query("json")) -> PlainTextResponse:
    try:
        text = _waves().export(key, fmt)
    except KeyError as exc:
        raise HTTPException(404, "波形不存在") from exc
    media = "text/csv" if fmt == "csv" else "application/json"
    return PlainTextResponse(text, media_type=media)


@router.delete("/{key}")
async def delete_waveform(key: str) -> dict[str, Any]:
    ok = _waves().delete(key)
    if not ok:
        raise HTTPException(400, "内置波形不可删除，或文件不存在")
    return {"ok": True}
