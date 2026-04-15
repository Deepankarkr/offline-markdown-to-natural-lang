from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class TtsStreamInfo:
    sample_rate: int
    channels: int = 1
    sample_width_bytes: int = 2  # int16

