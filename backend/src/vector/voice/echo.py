"""Keeps VECTOR from hearing itself.

The browser's echo cancellation removes most of the loudspeaker signal from the microphone; what
is left can still look like speech. Two independent checks decide whether sound heard while VECTOR
speaks is its own voice:

- :class:`EchoGuard` looks for the very waveform that is playing in what the microphone hears
  (generalized cross-correlation with phase transform finds the delay) and returns the share of
  the heard energy that it explains (coherence at that delay). For an echo that is most of it,
  whatever its loudness; when a person talks, even over the echo, it is little.
- :func:`same_words` compares a transcript with the sentences said a moment ago.
"""

from __future__ import annotations

import importlib
from collections import deque
from typing import Any

from vector.voice.audio import FRAME_BYTES, SAMPLE_RATE
from vector.voice.commands import _near
from vector.voice.wake import normalize

FRAME = FRAME_BYTES // 2
WINDOW = 16  # frames compared (0.5 s)
EARLY_S, LATE_S = 0.3, 1.3  # how far the playing position may be off
ECHO = 0.25  # explained share from which the sound is taken for the loudspeaker's
_HOP, _SIZE = 128, 512  # short windows of the coherence estimate (8 ms, 32 ms)


class EchoGuard:
    """Needs numpy (the voice extra); without it nothing is ever taken for an echo here."""

    def __init__(self) -> None:
        try:
            self._np: Any = importlib.import_module("numpy")
        except ImportError:
            self._np = None
        self._played: list[Any] = []  # the reply's audio at 16 kHz, in the order it was sent
        self._joined: Any = None
        self._mic: deque[bytes] = deque(maxlen=WINDOW)
        self._started: float | None = None

    def reset(self) -> None:
        self._played.clear()
        self._joined = None
        self._started = None

    def sent(self, pcm16: bytes, sample_rate: int) -> None:
        np = self._np
        if np is None or not pcm16:
            return
        x = np.frombuffer(pcm16, dtype="<i2").astype(np.float32)
        n = int(len(x) * SAMPLE_RATE / sample_rate)
        at = np.arange(n) * (sample_rate / SAMPLE_RATE)
        self._played.append(np.interp(at, np.arange(len(x)), x).astype(np.float32))
        self._joined = None

    def playing(self, now: float) -> None:
        if self._started is None:
            self._started = now

    def heard(self, frame: bytes) -> None:
        self._mic.append(frame)

    def likeness(self, now: float) -> float:
        """Share of the heard energy that the playing audio explains (0 when nothing plays)."""
        np = self._np
        if np is None or self._started is None or len(self._mic) < WINDOW or not self._played:
            return 0.0
        if self._joined is None:
            self._joined = np.concatenate(self._played)
        mic = np.frombuffer(b"".join(self._mic), dtype="<i2").astype(np.float32)
        end = int((now - self._started + EARLY_S) * SAMPLE_RATE)
        start = max(0, end - len(mic) - int((EARLY_S + LATE_S) * SAMPLE_RATE))
        ref = self._joined[start : max(end, 0)]
        if len(ref) < len(mic) // 2 or not mic.any() or not ref.any():
            return 0.0
        size = 1 << (len(ref) + len(mic)).bit_length()
        cross = np.fft.rfft(mic, size) * np.conj(np.fft.rfft(ref, size))
        # only where speech has energy; whitened, so loudness and room colour do not matter
        lo, hi = int(200 * size / SAMPLE_RATE), int(3800 * size / SAMPLE_RATE)
        white = np.zeros_like(cross)
        white[lo:hi] = cross[lo:hi] / (np.abs(cross[lo:hi]) + 1e-6)
        corr = np.abs(np.fft.irfft(white, size))
        lag = int(corr.argmax())
        lag = lag - size if lag > size // 2 else lag  # mic sample k is ref sample k - lag
        first = max(0, lag)
        take = min(len(mic) - first, len(ref) - (first - lag))
        if take < 6 * _SIZE:
            return 0.0
        a = self._short(mic[first : first + take])
        b = self._short(ref[first - lag : first - lag + take])
        both = np.abs((a * np.conj(b)).sum(0)) ** 2
        heard, played = (np.abs(a) ** 2).sum(0), (np.abs(b) ** 2).sum(0)
        share = both / (heard * played + 1e-9)
        band = slice(int(200 * _SIZE / SAMPLE_RATE), int(3800 * _SIZE / SAMPLE_RATE))
        return float((share[band] * heard[band]).sum() / (heard[band].sum() + 1e-9))

    def _short(self, x: Any) -> Any:
        np = self._np
        n = (len(x) - _SIZE) // _HOP + 1
        at = np.arange(_SIZE)[None, :] + _HOP * np.arange(n)[:, None]
        return np.fft.rfft(x[at] * np.hanning(_SIZE), axis=1)


def same_words(transcript: str, spoken: list[str]) -> bool:
    """Most words of the transcript were just said by VECTOR."""
    words = normalize(transcript).split()
    if len(words) < 2:
        return False
    said = set(normalize(" ".join(spoken)).split())
    hits = sum(1 for w in words if w in said or any(_near(w, s) for s in said))
    return hits / len(words) >= 0.7
