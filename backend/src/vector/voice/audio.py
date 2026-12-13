"""Audio framing and PCM helpers (pure Python, no numpy).

The microphone path is fixed: 16 kHz, mono, signed 16-bit little-endian PCM, in frames of 512
samples (32 ms), which is what Silero VAD takes at 16 kHz. The browser resamples and frames before
sending, so the backend never resamples speech input.
"""

from __future__ import annotations

import math
import sys
from array import array

SAMPLE_RATE = 16_000
FRAME_SAMPLES = 512
FRAME_BYTES = FRAME_SAMPLES * 2
FRAME_MS = FRAME_SAMPLES * 1000 / SAMPLE_RATE  # 32 ms


def pcm16_to_floats(data: bytes) -> list[float]:
    """Little-endian PCM16 -> floats in [-1, 1)."""
    if len(data) % 2:
        raise ValueError("PCM16 data has an odd number of bytes")
    a = array("h")
    a.frombytes(data)
    if sys.byteorder != "little":  # pragma: no cover - every supported platform is little-endian
        a.byteswap()
    return [s / 32768.0 for s in a]


def floats_to_pcm16(samples: list[float]) -> bytes:
    """Floats in [-1, 1] -> little-endian PCM16, clipped."""
    a = array("h", (max(-32768, min(32767, round(s * 32767.0))) for s in samples))
    if sys.byteorder != "little":  # pragma: no cover
        a.byteswap()
    return a.tobytes()


def rms_dbfs(data: bytes) -> float:
    """Level of a PCM16 frame in dBFS (-100 for silence)."""
    a = array("h")
    a.frombytes(data[: len(data) - len(data) % 2])
    if not a:
        return -100.0
    ms = sum(s * s for s in a) / len(a)
    return -100.0 if ms <= 0 else 10 * math.log10(ms / (32768.0 * 32768.0))


def duration_s(pcm16: bytes, sample_rate: int = SAMPLE_RATE) -> float:
    return len(pcm16) / 2 / sample_rate
