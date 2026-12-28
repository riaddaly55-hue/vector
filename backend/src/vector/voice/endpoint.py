"""Turn endpointing from per-frame speech probabilities (pure Python, unit-tested without a model).

- Speech **starts** after ``start_ms`` of frames at or above ``start_threshold``. The
``pre_roll_ms`` of audio
  before that point is kept, so the first syllable is never cut.
- Speech **ends** after ``end_silence_ms`` of frames below ``end_threshold`` (hysteresis: a lower
threshold
  to end than to start, so a soft word does not end the turn).
- **Natural pauses.** If the pause follows only a short burst of speech (``short_burst_ms``: "so…",
  "and then…"), the silence needed to end grows by ``hesitation_extra_ms``. A thinking pause
  mid-sentence is therefore not taken as the end of the turn.
- ``max_utterance_s`` closes a turn that never pauses.
- A "turn" with less than ``min_utterance_ms`` of speech (a cough, a click) is ``discard``-ed, not
ended.
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
from typing import Literal

from vector.voice.audio import FRAME_MS

EventKind = Literal["start", "end", "discard"]


@dataclass(frozen=True)
class EndpointConfig:
    start_threshold: float = 0.5
    end_threshold: float = 0.35
    start_ms: float = 160.0
    end_silence_ms: float = 800.0
    hesitation_extra_ms: float = 500.0
    short_burst_ms: float = 700.0
    pre_roll_ms: float = 320.0
    max_utterance_s: float = 30.0
    min_utterance_ms: float = 250.0


@dataclass(frozen=True)
class EndpointEvent:
    kind: EventKind
    audio: bytes = b""  # "end": the whole utterance, pre-roll included
    speech_ms: float = 0.0
    forced: bool = False  # ended by max_utterance_s
    silence_ms: float = 0.0  # silence before the end was decided


@dataclass
class Endpointer:
    config: EndpointConfig = field(default_factory=EndpointConfig)
    in_speech: bool = False
    _pre: deque[bytes] = field(default_factory=deque)
    _utt: list[bytes] = field(default_factory=list)
    _above_ms: float = 0.0
    _silence_ms: float = 0.0
    _burst_ms: float = 0.0
    _speech_ms: float = 0.0
    _utt_ms: float = 0.0

    def push(self, frame: bytes, prob: float) -> list[EndpointEvent]:
        c = self.config
        events: list[EndpointEvent] = []
        if not self.in_speech:
            self._pre.append(frame)
            while len(self._pre) * FRAME_MS > c.pre_roll_ms + c.start_ms:
                self._pre.popleft()
            self._above_ms = self._above_ms + FRAME_MS if prob >= c.start_threshold else 0.0
            if self._above_ms >= c.start_ms:
                self.in_speech = True
                self._utt = list(self._pre)
                self._pre.clear()
                self._utt_ms = len(self._utt) * FRAME_MS
                self._speech_ms = self._burst_ms = self._above_ms
                self._silence_ms = 0.0
                events.append(EndpointEvent("start", speech_ms=self._speech_ms))
            return events

        self._utt.append(frame)
        self._utt_ms += FRAME_MS
        if prob >= c.end_threshold:
            if self._silence_ms > 0:
                self._burst_ms = 0.0
            self._silence_ms = 0.0
            self._speech_ms += FRAME_MS
            self._burst_ms += FRAME_MS
        else:
            self._silence_ms += FRAME_MS
        needed = c.end_silence_ms + (
            c.hesitation_extra_ms if self._burst_ms < c.short_burst_ms else 0.0
        )
        forced = self._utt_ms >= c.max_utterance_s * 1000
        if self._silence_ms >= needed or forced:
            events.append(self._finish(forced))
        return events

    def _finish(self, forced: bool) -> EndpointEvent:
        if self._speech_ms < self.config.min_utterance_ms and not forced:
            ev = EndpointEvent("discard", speech_ms=self._speech_ms)
        else:
            ev = EndpointEvent(
                "end",
                audio=b"".join(self._utt),
                speech_ms=self._speech_ms,
                forced=forced,
                silence_ms=self._silence_ms,
            )
        self.reset()
        return ev

    @property
    def speech_ms(self) -> float:
        return self._speech_ms if self.in_speech else 0.0

    @property
    def silence_ms(self) -> float:
        """Silence at the end of the open utterance so far."""
        return self._silence_ms if self.in_speech else 0.0

    @property
    def utterance_ms(self) -> float:
        return self._utt_ms if self.in_speech else 0.0

    def audio_so_far(self) -> bytes:
        """The open utterance so far (for partial transcripts); empty outside speech."""
        return b"".join(self._utt) if self.in_speech else b""

    def reset(self) -> None:
        self.in_speech = False
        self._pre.clear()
        self._utt = []
        self._above_ms = self._silence_ms = self._burst_ms = self._speech_ms = self._utt_ms = 0.0
