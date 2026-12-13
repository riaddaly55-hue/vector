"""Speech recognition with Whisper on CTranslate2 (faster-whisper, MIT), locally, on the CPU.

- **Language detection** is Whisper's own, restricted to the languages the owner speaks (``ar``,
``en`` by
  default), so a short or noisy utterance is never transcribed as a third language.
- **Arabic routing.** An optional second model can be configured for Arabic (``arabic_model``), e.g.
a
  fine-tune for Egyptian colloquial speech. The main model detects the language; Arabic audio is
  then transcribed by the Arabic model. Which models are used, and why, is recorded in
  ``docs/verification/phase-c-day-3-voice.md``.
- **Punctuation and segmentation** come from Whisper's output (it writes punctuation); sentences are
  split afterwards by ``vector.voice.text``.
- Models load lazily on first use and are verified by the service's manifest before that.
"""

from __future__ import annotations

import importlib
import threading
import time
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from vector.voice.audio import SAMPLE_RATE
from vector.voice.ports import Location, Transcript, TranscriptSegment, VoiceUnavailable

TOKENS_PER_S = 12  # measured references peak at 10.2 tokens/s (Egyptian), 8.5 (FLEURS Arabic)


def decode_guards(seconds: float) -> dict[str, Any]:
    """Options that stop Whisper's repetition loops from stalling a turn.

    On colloquial speech Whisper can repeat a phrase until its 448-token limit, and the temperature
    fallback then decodes it all again (one measured 16 s Egyptian clip took 22 s). Greedy
    decoding without fallback, no repeated 4-grams and a token budget proportional to the audio
    bound the work. The effect on accuracy is measured in docs/verification/phase-c-day-3-voice.md.
    """
    return {
        "temperature": 0.0,
        "no_repeat_ngram_size": 4,
        "max_new_tokens": min(440, int(TOKENS_PER_S * seconds) + 16),
    }


class WhisperRecognizer:
    location: Location = "local"

    def __init__(
        self,
        model_dir: Path,
        *,
        arabic_model_dir: Path | None = None,
        threads: int = 2,
        compute_type: str = "int8",
        beam_size: int = 1,
    ) -> None:
        try:
            self._np: Any = importlib.import_module("numpy")
            self._fw: Any = importlib.import_module("faster_whisper")
        except ImportError as exc:
            raise VoiceUnavailable("stt", "dependency_missing", str(exc)) from exc
        for d in (model_dir, arabic_model_dir):
            if d is not None and not (d / "model.bin").is_file():
                raise VoiceUnavailable("stt", "model_missing", str(d))
        self.name = model_dir.name + (f"+{arabic_model_dir.name}" if arabic_model_dir else "")
        self._dirs = {"main": model_dir, "ar": arabic_model_dir}
        self._threads = threads
        self._compute = compute_type
        self._beam = beam_size
        self._models: dict[str, Any] = {}
        self._lock = threading.Lock()  # one decode at a time per model set (CPU-bound)

    def _model(self, key: str) -> Any:
        if key not in self._models:
            d = self._dirs[key]
            assert d is not None
            self._models[key] = self._fw.WhisperModel(
                str(d), device="cpu", compute_type=self._compute, cpu_threads=self._threads
            )
        return self._models[key]

    def load(self) -> None:
        with self._lock:
            self._model("main")
            if self._dirs["ar"] is not None:
                self._model("ar")

    def detect(self, audio: Any, allowed: Sequence[str]) -> tuple[str, float]:
        res = self._model("main").detect_language(audio)
        probs = dict(res[2]) if len(res) > 2 and res[2] else {res[0]: res[1]}
        best = max(allowed, key=lambda lang: probs.get(lang, 0.0))
        total = sum(probs.get(lang, 0.0) for lang in allowed) or 1.0
        return best, probs.get(best, 0.0) / total

    def transcribe(
        self,
        pcm16: bytes,
        *,
        language: str | None = None,
        allowed_languages: Sequence[str] = ("ar", "en"),
        prompt: str | None = None,
        fast: bool = False,
    ) -> Transcript:
        np = self._np
        audio = np.frombuffer(pcm16, dtype="<i2").astype(np.float32) / 32768.0
        dur = len(audio) / SAMPLE_RATE
        t0 = time.perf_counter()
        with self._lock:
            if language is None:
                language, lprob = self.detect(audio, allowed_languages)
            else:
                lprob = 1.0
            key = "ar" if language == "ar" and self._dirs["ar"] is not None else "main"
            segs, _info = self._model(key).transcribe(
                audio,
                language=language,
                beam_size=1 if fast else self._beam,
                vad_filter=False,
                condition_on_previous_text=False,
                initial_prompt=prompt,
                without_timestamps=fast,
                **decode_guards(dur),
            )
            segments = tuple(TranscriptSegment(s.start, s.end, s.text.strip()) for s in segs)
        text = " ".join(s.text for s in segments if s.text).strip()
        return Transcript(
            text=text,
            language=language,
            language_probability=round(float(lprob), 3),
            duration_s=round(dur, 3),
            decode_s=round(time.perf_counter() - t0, 3),
            segments=segments,
            model=used.name if (used := self._dirs[key]) is not None else "",
        )
