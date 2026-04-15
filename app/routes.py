from __future__ import annotations

import logging
import os
import platform
import subprocess
from pathlib import Path

from fastapi import APIRouter, File, HTTPException, UploadFile
from fastapi.responses import HTMLResponse, JSONResponse, StreamingResponse
from fastapi.templating import Jinja2Templates
from starlette.requests import Request

from .markdown_parser import parse_markdown_to_speech_text
from .playback_manager import PlaybackManager

logger = logging.getLogger(__name__)


def create_router(*, templates: Jinja2Templates, playback: PlaybackManager, log_dir: Path) -> APIRouter:
    router = APIRouter()

    @router.get("/", response_class=HTMLResponse)
    def index(request: Request):
        ctx = {"request": request}
        # Starlette's Jinja2Templates.TemplateResponse signature differs across versions:
        # - TemplateResponse(name, context, ...)
        # - TemplateResponse(request, name, context, ...)
        try:
            return templates.TemplateResponse(request=request, name="index.html", context=ctx)
        except TypeError:
            return templates.TemplateResponse(name="index.html", context=ctx)

    @router.post("/upload-and-play")
    async def upload_and_play(file: UploadFile = File(...)):
        filename = file.filename or ""
        if not filename.lower().endswith(".md"):
            raise HTTPException(status_code=400, detail="Only .md files are allowed.")

        raw = await file.read()
        if not raw:
            raise HTTPException(status_code=400, detail="File is empty.")

        try:
            markdown_text = raw.decode("utf-8", errors="strict")
        except UnicodeDecodeError:
            raise HTTPException(status_code=400, detail="File must be UTF-8 text.")

        logger.info("file selected: %s (%d bytes)", filename, len(raw))
        logger.info("parsing started")
        parsed = parse_markdown_to_speech_text(markdown_text)
        if not parsed.text.strip():
            raise HTTPException(status_code=400, detail="No readable text after parsing (code-only or empty).")

        try:
            playback.ensure_ready()
        except Exception as e:
            logger.exception("model not ready")
            raise HTTPException(status_code=500, detail=f"Model not ready: {e}")

        playback.start(parsed.text)

        info = playback.stream_info
        headers = {
            "X-Sample-Rate": str(info.sample_rate),
            "X-Channels": str(info.channels),
            "Cache-Control": "no-store",
        }
        return StreamingResponse(playback.stream_generator(), media_type="application/octet-stream", headers=headers)

    @router.post("/pause")
    def pause():
        status = playback.pause_toggle()
        return JSONResponse({"status": status})

    @router.post("/stop")
    def stop():
        playback.stop()
        return JSONResponse({"status": "stopped"})

    @router.get("/state")
    def state():
        st = playback.get_state()
        return JSONResponse(
            {
                "status": st.status,
                "message": st.message,
                "bytes_streamed": st.bytes_streamed,
                "started_at": st.started_at,
            }
        )

    @router.get("/logs/open")
    def open_logs():
        log_dir.mkdir(parents=True, exist_ok=True)
        logger.info("open logs requested")
        try:
            if platform.system() == "Windows":
                # os.startfile can fail depending on context; explorer is more reliable.
                subprocess.Popen(["explorer", str(log_dir)], close_fds=True)
            elif platform.system() == "Darwin":
                subprocess.Popen(["open", str(log_dir)])
            else:
                subprocess.Popen(["xdg-open", str(log_dir)])
            return JSONResponse({"ok": True})
        except Exception:
            raise HTTPException(status_code=500, detail="Could not open logs folder on this OS.")

    return router
