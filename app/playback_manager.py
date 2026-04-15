from __future__ import annotations

import logging
import queue
import threading
import time
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import Iterator, Optional

from .tts_kokoro import KokoroTtsService
from .tts_types import TtsStreamInfo

logger = logging.getLogger(__name__)


class PlaybackStatus(str, Enum):
    idle = "idle"
    playing = "playing"
    paused = "paused"
    stopped = "stopped"
    completed = "completed"
    error = "error"


@dataclass
class PlaybackState:
    status: PlaybackStatus = PlaybackStatus.idle
    message: str = ""
    bytes_streamed: int = 0
    started_at: float = 0.0


class PlaybackManager:
    def __init__(self, *, kokoro_model_dir: Path):
        self._kokoro_model_dir = kokoro_model_dir
        self._tts: Optional[KokoroTtsService] = None
        self._tts_error: Optional[str] = None
        self._state = PlaybackState()
        self._state_lock = threading.Lock()

        self._pause_flag = threading.Event()
        self._stop_flag = threading.Event()
        self._data_q: "queue.Queue[Optional[bytes]]" = queue.Queue(maxsize=64)
        self._worker: Optional[threading.Thread] = None

    @property
    def stream_info(self) -> TtsStreamInfo:
        if self._tts:
            return TtsStreamInfo(sample_rate=self._tts.sample_rate)
        return TtsStreamInfo(sample_rate=24000)

    def ensure_ready(self) -> None:
        if self._tts_error:
            raise RuntimeError(self._tts_error)
        if self._tts is not None:
            return
        try:
            self._tts = KokoroTtsService(model_dir=self._kokoro_model_dir)
        except Exception as e:
            self._tts_error = str(e)
            raise

    def get_state(self) -> PlaybackState:
        with self._state_lock:
            return PlaybackState(**self._state.__dict__)

    def start(self, text: str) -> None:
        self.stop()
        # Use a fresh queue for the new stream so a terminal sentinel from a
        # previous stop() can't prematurely end the next StreamingResponse.
        self._data_q = queue.Queue(maxsize=64)

        try:
            self.ensure_ready()
        except Exception as e:
            with self._state_lock:
                self._state = PlaybackState(status=PlaybackStatus.error, message=str(e), bytes_streamed=0, started_at=time.time())
            logger.exception("model load failed")
            try:
                self._data_q.put_nowait(None)
            except Exception:
                pass
            return

        self._pause_flag.clear()
        self._stop_flag.clear()
        with self._state_lock:
            self._state = PlaybackState(
                status=PlaybackStatus.playing,
                message="playback started",
                bytes_streamed=0,
                started_at=time.time(),
            )
        logger.info("playback started")

        def _run() -> None:
            try:
                if self._tts is None:
                    raise RuntimeError("TTS service not initialized")

                for chunk in self._tts.stream_pcm_with_stop(text, stop_event=self._stop_flag):
                    if self._stop_flag.is_set():
                        break

                    while self._pause_flag.is_set() and not self._stop_flag.is_set():
                        time.sleep(0.05)

                    while not self._stop_flag.is_set():
                        try:
                            self._data_q.put(chunk, timeout=0.2)
                            break
                        except queue.Full:
                            continue
                    with self._state_lock:
                        self._state.bytes_streamed += len(chunk)

                if self._stop_flag.is_set():
                    with self._state_lock:
                        self._state.status = PlaybackStatus.stopped
                        self._state.message = "stopped"
                    logger.info("stopped")
                else:
                    with self._state_lock:
                        self._state.status = PlaybackStatus.completed
                        self._state.message = "completed"
                    logger.info("completed")
            except Exception as e:
                with self._state_lock:
                    self._state.status = PlaybackStatus.error
                    self._state.message = str(e)
                logger.exception("playback error")
            finally:
                try:
                    self._data_q.put_nowait(None)
                except queue.Full:
                    pass

        self._worker = threading.Thread(target=_run, daemon=True)
        self._worker.start()

    def pause_toggle(self) -> PlaybackStatus:
        with self._state_lock:
            if self._state.status not in {PlaybackStatus.playing, PlaybackStatus.paused}:
                return self._state.status

        if self._pause_flag.is_set():
            self._pause_flag.clear()
            with self._state_lock:
                self._state.status = PlaybackStatus.playing
                self._state.message = "resumed"
            logger.info("resumed")
            return PlaybackStatus.playing

        self._pause_flag.set()
        with self._state_lock:
            self._state.status = PlaybackStatus.paused
            self._state.message = "paused"
        logger.info("paused")
        return PlaybackStatus.paused

    def stop(self) -> None:
        self._stop_flag.set()
        self._pause_flag.clear()

        # Drain any queued data so a new stream starts fresh
        try:
            while True:
                self._data_q.get_nowait()
        except queue.Empty:
            pass

        with self._state_lock:
            if self._state.status in {PlaybackStatus.playing, PlaybackStatus.paused}:
                self._state.status = PlaybackStatus.stopped
                self._state.message = "stopped"
                logger.info("stopped")

        if self._worker and self._worker.is_alive():
            self._worker.join(timeout=0.5)
        self._worker = None

        # Ensure any active StreamingResponse generator can exit
        try:
            self._data_q.put_nowait(None)
        except queue.Full:
            # If the queue is full, drain one item and try once more.
            try:
                self._data_q.get_nowait()
                self._data_q.put_nowait(None)
            except Exception:
                pass

    def stream_generator(self) -> Iterator[bytes]:
        while True:
            item = self._data_q.get()
            if item is None:
                break
            yield item
