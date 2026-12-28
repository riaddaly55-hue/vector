"""Speech recognition with Whisper on CTranslate2 (faster-whisper, MIT), locally, on the CPU.

- **Language detection** is Whisper's own, restricted to the languages the owner speaks (``ar``,
  ``en`` by default), so a short or noisy utterance is never transcribed as a third language.
- **One encoder pass.** Whisper always encodes a 30 s window, which is most of the cost of a short
  utterance (1.4 s of 1.8 s for small on two threads). Language detection and transcription share
  that pass instead of computing it twice (see ``_EncoderReuse``).
- **Only as much window as the speech needs.** The encoder accepts shorter inputs, so the padding
  after the utterance is cut to ``MARGIN_S``. Measured on two CPU threads: 2.4-3.3 s became
  0.5-1.2 s per command with the same words; margins below about 2 s start to repeat words.
- **Vocabulary.** The names the owner uses (workspaces, parts, units) are given as a short prompt.
- **Arabic routing.** An optional second model can be configured for Arabic (``arabic_model``),
  e.g. large-v3-turbo, which is far more accurate on Arabic but heavier. The main model detects the
  language; Arabic audio is then transcribed by the Arabic model. Which models are used, and why,
  is recorded in ``docs/verification/phase-c-day-3-voice.md``.
- **Punctuation and segmentation** come from Whisper's output (it writes punctuation); sentences are
  split afterwards by ``vector.voice.text``.
- Models load lazily on first use and are verified by the service's manifest before that.
"""

from __future__ import annotations

import importlib
import threading
import time
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from vector.voice.audio import SAMPLE_RATE
from vector.voice.ports import Location, Transcript, TranscriptSegment, VoiceUnavailable

MARGIN_S = 4.0  # silence kept after the speech when the encoder window is cut
VOCABULARY = {
    "en": "Vector, studio, robotic arm, gearbox, bracket, stress, torque, rotate, explode, zoom.",
    "ar": "فيكتور، الاستوديو، دراع روبوت، الموديل، لف شمال، لف يمين، قرب، فك، عزم، إجهاد، موتور.",
}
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


class _EncoderReuse:
    """Hands the encoder output computed for language detection to the transcription that follows.

    ``WhisperModel.transcribe`` encodes its first 30 s window again after ``detect_language`` did
    exactly that. Wrapping the model's ``encode`` lets the second call return the first result, but
    only when its input is identical (compared element by element); anything else is encoded
    normally, so the transcript cannot change, only the time it takes.
    """

    def __init__(self, model: Any, np: Any) -> None:
        self._np = np
        self._encode = model.encode
        self._pending: tuple[Any, Any] | None = None
        self.hits = 0  # encoder passes saved
        self.keep: int | None = None  # frames of the window that hold speech and its margin
        model.encode = self.encode

    def first_window(self, model: Any, audio: Any) -> Any:
        fx = model.feature_extractor
        features = fx(audio)
        # the same slice WhisperModel.transcribe takes for its first window (last frame dropped)
        frames = min(fx.nb_max_frames, max(features.shape[-1] - 1, 1))
        window = self._pad(features[:, :frames], fx.nb_max_frames)
        output = self._encode(self._cut(window))
        self._pending = (window, output)
        return output

    def forget(self) -> None:
        self._pending = None

    def encode(self, features: Any) -> Any:
        pending, self._pending = self._pending, None
        if (
            pending is not None
            and features.shape == pending[0].shape
            and self._np.array_equal(features, pending[0])
        ):
            self.hits += 1
            return pending[1]
        return self._encode(self._cut(features))

    def _cut(self, features: Any) -> Any:
        """Without the padding the encoder does not need (an even number of frames)."""
        if self.keep is None or features.shape[-1] <= self.keep:
            return features
        return self._np.ascontiguousarray(features[..., : self.keep])

    def _pad(self, features: Any, frames: int) -> Any:
        np = self._np
        if features.shape[-1] >= frames:
            return features[:, :frames]
        return np.pad(features, ((0, 0), (0, frames - features.shape[-1])))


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
        self._reuse: dict[str, _EncoderReuse] = {}
        self._lock = threading.Lock()  # one decode at a time per model set (CPU-bound)

    def _model(self, key: str) -> Any:
        if key not in self._models:
            d = self._dirs[key]
            assert d is not None
            model = self._fw.WhisperModel(
                str(d), device="cpu", compute_type=self._compute, cpu_threads=self._threads
            )
            self._reuse[key] = _EncoderReuse(model, self._np)
            self._models[key] = model
        return self._models[key]

    @property
    def encoder_passes_saved(self) -> int:
        return sum(r.hits for r in self._reuse.values())

    def load(self) -> None:
        with self._lock:
            self._model("main")
            if self._dirs["ar"] is not None:
                self._model("ar")

    def detect(self, audio: Any, allowed: Sequence[str]) -> tuple[str, float]:
        model = self._model("main")
        output = self._reuse["main"].first_window(model, audio)
        results = model.model.detect_language(output)[0]  # [(token "<|en|>", probability), ...]
        probs = {token[2:-2]: float(p) for token, p in results}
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
        vocabulary: Mapping[str, str] | None = None,
        fast: bool = False,
    ) -> Transcript:
        np = self._np
        audio = np.frombuffer(pcm16, dtype="<i2").astype(np.float32) / 32768.0
        dur = len(audio) / SAMPLE_RATE
        t0 = time.perf_counter()
        with self._lock:
            # one window of up to 30 s: longer audio is encoded in several full windows
            keep = min(3000, round((dur + MARGIN_S) * 50) * 2) if dur + MARGIN_S < 30 else None
            for name, d in self._dirs.items():
                if d is not None:
                    self._model(name)
                    self._reuse[name].keep = keep
            if language is None:
                language, lprob = self.detect(audio, allowed_languages)
            else:
                lprob = 1.0
            key = "ar" if language == "ar" and self._dirs["ar"] is not None else "main"
            if key != "main":
                self._reuse["main"].forget()  # another model transcribes: nothing to share
            segs, _info = self._model(key).transcribe(
                audio,
                language=language,
                beam_size=1 if fast else self._beam,
                vad_filter=False,
                condition_on_previous_text=False,
                initial_prompt=prompt,
                hotwords=(vocabulary or {}).get(language),
                without_timestamps=fast,
                **decode_guards(dur),
            )
            segments = tuple(TranscriptSegment(s.start, s.end, s.text.strip()) for s in segs)
            for r in self._reuse.values():
                r.forget()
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
