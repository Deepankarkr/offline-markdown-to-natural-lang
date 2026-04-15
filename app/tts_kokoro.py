from __future__ import annotations

import asyncio
import logging
import os
import queue
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Iterator, Optional

import numpy as np

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class KokoroModelPaths:
    model_onnx: Path
    voices_bin: Path


class KokoroTtsService:
    """
    Offline CPU-only Kokoro ONNX TTS via `kokoro-onnx`.

    Expects:
      - kokoro-v1.0.onnx
      - voices-v1.0.bin
    """

    def __init__(self, model_dir: Path, *, voice: str = "af_heart", speed: float = 1.0, lang: str = "en-us"):
        self._paths = self._resolve_paths(model_dir)
        self._voice = voice
        self._speed = speed
        self._lang = lang
        self._sample_rate: int = 24000

        # Force CPU even if GPU runtime exists.
        os.environ["ONNX_PROVIDER"] = "CPUExecutionProvider"

        try:
            from kokoro_onnx import Kokoro  # import here to keep import-time errors localized

            self._kokoro = Kokoro(str(self._paths.model_onnx), str(self._paths.voices_bin))
            logger.info("model loaded: %s", self._paths.model_onnx)
        except Exception as e:
            msg = str(e)
            if "contains pickled" in msg:
                raise RuntimeError(
                    "Invalid `voices-v1.0.bin`: the file you downloaded looks like pickled/object data and is rejected. "
                    "Download the official `voices-v1.0.bin` from the `kokoro-onnx` model-files release and replace "
                    "`models/kokoro/voices-v1.0.bin`."
                ) from e
            raise

    @property
    def sample_rate(self) -> int:
        return self._sample_rate

    def _resolve_paths(self, model_dir: Path) -> KokoroModelPaths:
        if not model_dir.exists():
            raise FileNotFoundError(f"Missing model directory: {model_dir}")
        candidates = [
            model_dir / "kokoro-v1.0.int8.onnx",
            model_dir / "kokoro-v1.0.fp16.onnx",
            model_dir / "kokoro-v1.0.onnx",
        ]
        model_onnx = next((p for p in candidates if p.exists()), candidates[-1])
        voices_bin = model_dir / "voices-v1.0.bin"
        if not model_onnx.exists():
            raise FileNotFoundError(
                f"Missing kokoro model. Expected one of: {', '.join(p.name for p in candidates)} in {model_dir}"
            )
        if not voices_bin.exists():
            raise FileNotFoundError(f"Missing kokoro voices: {voices_bin}")
        return KokoroModelPaths(model_onnx=model_onnx, voices_bin=voices_bin)

    def stream_pcm(self, text: str, *, chunk_bytes: int = 32768) -> Iterator[bytes]:
        """
        Stream raw 16-bit little-endian mono PCM.
        """
        yield from self.stream_pcm_with_stop(text, stop_event=None, chunk_bytes=chunk_bytes)

    def stream_pcm_with_stop(
        self,
        text: str,
        *,
        stop_event: Optional[threading.Event],
        chunk_bytes: int = 32768,
    ) -> Iterator[bytes]:
        """
        Stream raw 16-bit little-endian mono PCM.

        This uses a background thread + `asyncio.run()` to avoid "futures after shutdown"
        errors from closing an event loop while Kokoro still has pending async work.
        """
        out_q: "queue.Queue[Optional[bytes]]" = queue.Queue(maxsize=64)

        def _put_bytes(data: bytes) -> None:
            offset = 0
            while offset < len(data):
                if stop_event is not None and stop_event.is_set():
                    return
                part = data[offset : offset + chunk_bytes]
                offset += len(part)
                out_q.put(part)

        async def _produce() -> None:
            pending = b""
            async for audio_f32, sr in self._kokoro.create_stream(
                text,
                voice=self._voice,
                speed=self._speed,
                lang=self._lang,
                is_phonemes=False,
                trim=True,
            ):
                if stop_event is not None and stop_event.is_set():
                    break
                self._sample_rate = int(sr)

                audio_f32 = np.asarray(audio_f32, dtype=np.float32)
                audio_f32 = np.clip(audio_f32, -1.0, 1.0)
                audio_i16 = (audio_f32 * 32767.0).astype(np.int16)
                data = pending + audio_i16.tobytes()

                # keep a remainder so we feed the queue in consistent chunk sizes
                if len(data) >= chunk_bytes:
                    cut = (len(data) // chunk_bytes) * chunk_bytes
                    _put_bytes(data[:cut])
                    pending = data[cut:]
                else:
                    pending = data

            if pending and (stop_event is None or not stop_event.is_set()):
                _put_bytes(pending)

        def _runner() -> None:
            try:
                asyncio.run(_produce())
            except Exception:
                logger.exception("kokoro streaming failed")
            finally:
                try:
                    out_q.put_nowait(None)
                except queue.Full:
                    out_q.put(None)

        t = threading.Thread(target=_runner, daemon=True)
        t.start()

        while True:
            item = out_q.get()
            if item is None:
                break
            yield item
