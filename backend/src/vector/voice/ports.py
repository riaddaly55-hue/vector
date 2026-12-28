"""Ports between the voice pieces. Adapters implement them; the session depends only on these.

Every adapter declares where it runs (``location``). The service accepts a non-local adapter only
when the owner has explicitly allowed audio to leave the machine (``voice_allow_cloud_audio``); no
cloud adapter is implemented today.
"""

from __future__ import annotations

from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Literal, Protocol

Location = Literal["local", "cloud"]


class VoiceUnavailable(RuntimeError):
    """A voice component cannot run. Carries a machine-readable cause; there is never a fallback."""

    def __init__(self, component: str, cause: str, detail: str = "") -> None:
        super().__init__(f"{component} unavailable: {cause}" + (f" ({detail})" if detail else ""))
        self.component = component
        self.cause = cause
        self.detail = detail


@dataclass(frozen=True)
class TranscriptSegment:
    start: float
    end: float
    text: str


@dataclass(frozen=True)
class Transcript:
    """A recognised utterance. ``language`` is ISO 639-1 (``ar``, ``en``)."""

    text: str
    language: str
    language_probability: float
    duration_s: float
    decode_s: float
    segments: tuple[TranscriptSegment, ...] = ()
    model: str = ""


@dataclass(frozen=True)
class AudioChunk:
    """One piece of synthesised speech: PCM16 mono at ``sample_rate``, in order (``seq``)."""

    pcm16: bytes
    sample_rate: int
    seq: int
    text: str = ""
    language: str = ""
    synth_s: float = 0.0

    @property
    def duration_s(self) -> float:
        return len(self.pcm16) / 2 / self.sample_rate


@dataclass(frozen=True)
class VoiceInfo:
    """What the selected voice is, for the status API and the audit log."""

    voice_id: str
    engine: str
    style: str
    languages: tuple[str, ...]
    sample_rate: int
    license: str
    source: str
    location: Location = "local"
    notes: tuple[str, ...] = field(default_factory=tuple)


class VoiceActivityDetector(Protocol):
    """Speech probability per 512-sample frame of 16 kHz PCM16. Stateful: one per audio stream."""

    location: Location

    def probability(self, frame: bytes) -> float: ...

    def reset(self) -> None: ...


class SpeechRecognizer(Protocol):
    location: Location
    name: str

    def transcribe(
        self,
        pcm16: bytes,
        *,
        language: str | None = None,
        allowed_languages: Sequence[str] = ("ar", "en"),
        prompt: str | None = None,
        vocabulary: Mapping[str, str] | None = None,
        fast: bool = False,
    ) -> Transcript: ...


class SpeechSynthesizer(Protocol):
    location: Location
    info: VoiceInfo

    def synthesize(self, text: str, *, language: str, speed: float) -> Iterator[AudioChunk]: ...
