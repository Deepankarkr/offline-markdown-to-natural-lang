from __future__ import annotations

import logging
from pathlib import Path

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from .logger import setup_logging
from .playback_manager import PlaybackManager
from .routes import create_router

ROOT = Path(__file__).resolve().parent.parent
LOG_DIR = ROOT / "logs"
KOKORO_MODEL_DIR = ROOT / "models" / "kokoro"

setup_logging(LOG_DIR)
logger = logging.getLogger(__name__)

app = FastAPI(title="Offline Markdown-to-Speech", docs_url=None, redoc_url=None)

templates = Jinja2Templates(directory=str(Path(__file__).resolve().parent / "templates"))
playback = PlaybackManager(kokoro_model_dir=KOKORO_MODEL_DIR)

app.mount("/static", StaticFiles(directory=str(Path(__file__).resolve().parent / "static")), name="static")
app.include_router(create_router(templates=templates, playback=playback, log_dir=LOG_DIR))

logger.info("app started")
