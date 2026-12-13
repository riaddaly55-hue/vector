"""The selected voice: Supertonic 3, style M3, on ONNX Runtime (local, CPU).

**Identity.** V.E.C.T.O.R. has one voice: Supertonic 3 M3 (the owner's selection; reference sample
``supertonic3-M3-en.wav``). This adapter loads only that style, has no reference-audio input (voice
cloning is not implemented, OpenRAIL-M restriction (g)), and there is no other synthesizer in the
code base: if it cannot run, the reply stays text and the error is reported (``VoiceUnavailable``),
never another voice.

**Model.** ``supertone-oss-archive/supertonic-3`` (weights: BigScience OpenRAIL-M; sample code:
MIT). Four ONNX modules: duration predictor, text encoder, flow-matching vector estimator and
vocoder; 44.1 kHz output. 31 languages, including ``ar`` (Arabic) and ``en`` (English). The upstream
Python package is archived, so its small MIT pre- and post-processing is carried here instead of
depending on it:

    Portions adapted from supertonic 1.3.1 (core.py: UnicodeProcessor, Supertonic.__call__),
    Copyright (c) 2025 Supertone Inc., MIT License.

Mixed Arabic/English text is spoken by the same style with the matching language token per run.
"""

from __future__ import annotations

import importlib
import json
import re
import threading
import time
import unicodedata
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from vector.voice.ports import AudioChunk, Location, VoiceInfo, VoiceUnavailable
from vector.voice.text import (
    clean_for_speech,
    detect_script_language,
    language_runs,
    split_sentences,
)

SELECTED_STYLE = "M3"
VOICE_ID = "supertonic-3/M3"
MIN_SPEED, MAX_SPEED = 0.7, 2.0
LANGUAGES = ("ar", "en")  # the languages V.E.C.T.O.R. speaks; the model has 31

_EMOJI = re.compile(
    "[\U0001f600-\U0001f64f\U0001f300-\U0001f5ff\U0001f680-\U0001f6ff\U0001f700-\U0001faff"
    "☀-⛿✀-➿\U0001f1e6-\U0001f1ff]+"
)
_SYMBOLS = {
    "–": "-", "‑": "-", "—": "-", "¯": " ", "_": " ", "“": '"', "”": '"',
    "‘": "'", "’": "'", "´": "'", "`": "'", "[": " ", "]": " ", "|": " ", "/": " ",
    "#": " ", "→": " ", "←": " ",
}  # fmt: skip
_SPECIAL = re.compile(r"[♥☆♡©\\]")
_SPACING = [(re.compile(r" ([,.!?;:'])"), r"\1")]
_DUP_QUOTES = re.compile(r'(["\'`])\1+')
_ENDING = re.compile(r"[.!?;:,'\"')\]}…。」』】〉》›»؟]$")


def preprocess(text: str, lang: str) -> str:
    """Upstream text normalisation (NFKD, symbols, spacing, final period) and the language token."""
    t = unicodedata.normalize("NFKD", text)
    t = _EMOJI.sub("", t)
    for old, new in _SYMBOLS.items():
        t = t.replace(old, new)
    t = _SPECIAL.sub("", t)
    for k, v in {"@": " at ", "e.g.,": "for example, ", "i.e.,": "that is, "}.items():
        t = t.replace(k, v)
    for pat, rep in _SPACING:
        t = pat.sub(rep, t)
    t = _DUP_QUOTES.sub(r"\1", t)
    t = re.sub(r"\s+", " ", t).strip()
    if not _ENDING.search(t):
        t += "."
    return f"<{lang}>{t}</{lang}>"


class SupertonicVoice:
    location: Location = "local"

    def __init__(
        self,
        model_dir: Path,
        *,
        threads: int = 2,
        steps: int = 8,
        sentence_pause_s: float = 0.18,
        seed: int | None = None,
    ) -> None:
        try:
            self._np: Any = importlib.import_module("numpy")
            self._ort: Any = importlib.import_module("onnxruntime")
        except ImportError as exc:
            raise VoiceUnavailable("tts", "dependency_missing", str(exc)) from exc
        onnx = model_dir / "onnx"
        style = model_dir / "voice_styles" / f"{SELECTED_STYLE}.json"
        needed = [
            onnx / f
            for f in (
                "tts.json",
                "unicode_indexer.json",
                "duration_predictor.onnx",
                "text_encoder.onnx",
                "vector_estimator.onnx",
                "vocoder.onnx",
            )
        ]
        missing = [str(p) for p in [*needed, style] if not p.is_file()]
        if missing:
            raise VoiceUnavailable("tts", "model_missing", ", ".join(missing))
        if not 1 <= steps <= 32:
            raise ValueError("steps must be in 1..32")
        self._dir = model_dir
        self._threads = threads
        self._steps = steps
        self._pause_s = sentence_pause_s
        self._rng = self._np.random.default_rng(seed)
        self._lock = threading.Lock()
        self._loaded = False
        cfg = json.loads((onnx / "tts.json").read_text(encoding="utf-8"))
        self.sample_rate = int(cfg["ae"]["sample_rate"])
        self._base_chunk = int(cfg["ae"]["base_chunk_size"])
        self._ccf = int(cfg["ttl"]["chunk_compress_factor"])
        self._ldim = int(cfg["ttl"]["latent_dim"])
        self.info = VoiceInfo(
            voice_id=VOICE_ID,
            engine="Supertonic 3 (ONNX Runtime)",
            style=SELECTED_STYLE,
            languages=LANGUAGES,
            sample_rate=self.sample_rate,
            license="OpenRAIL-M (weights), MIT (sample code)",
            source="huggingface.co/supertone-oss-archive/supertonic-3",
            notes=(
                "Arabic is spoken as written; colloquial Egyptian spelling is read, but the voice "
                "has no separate Egyptian dialect.",
            ),
        )

    def load(self) -> None:
        with self._lock:
            if self._loaded:
                return
            np, ort = self._np, self._ort
            so = ort.SessionOptions()
            so.intra_op_num_threads = self._threads
            so.inter_op_num_threads = 1
            onnx = self._dir / "onnx"

            def sess(name: str) -> Any:
                return ort.InferenceSession(
                    str(onnx / name), sess_options=so, providers=["CPUExecutionProvider"]
                )

            self._dp, self._enc = sess("duration_predictor.onnx"), sess("text_encoder.onnx")
            self._est, self._voc = sess("vector_estimator.onnx"), sess("vocoder.onnx")
            self._indexer: list[int] = json.loads(
                (onnx / "unicode_indexer.json").read_text(encoding="utf-8")
            )
            st = json.loads(
                (self._dir / "voice_styles" / f"{SELECTED_STYLE}.json").read_text(encoding="utf-8")
            )
            self._style_ttl = np.array(st["style_ttl"]["data"], dtype=np.float32).reshape(
                st["style_ttl"]["dims"]
            )
            self._style_dp = np.array(st["style_dp"]["data"], dtype=np.float32).reshape(
                st["style_dp"]["dims"]
            )
            self._loaded = True

    def unload(self) -> None:
        with self._lock:
            for name in ("_dp", "_enc", "_est", "_voc"):
                if hasattr(self, name):
                    delattr(self, name)
            self._loaded = False

    @property
    def loaded(self) -> bool:
        return self._loaded

    def _ids(self, text: str) -> Any:
        np = self._np
        ids = []
        for ch in text:
            cp = ord(ch)
            idx = self._indexer[cp] if cp < len(self._indexer) else -1
            if (
                idx >= 0
            ):  # characters the model cannot read are dropped (they were not in its alphabet)
                ids.append(idx)
        return np.array([ids], dtype=np.int64)

    def _run(self, text: str, lang: str, speed: float) -> Any:
        np = self._np
        ids = self._ids(preprocess(text, lang))
        mask = np.ones((1, 1, ids.shape[1]), dtype=np.float32)
        dur, *_ = self._dp.run(
            None, {"text_ids": ids, "style_dp": self._style_dp, "text_mask": mask}
        )
        dur = dur / speed
        emb, *_ = self._enc.run(
            None, {"text_ids": ids, "style_ttl": self._style_ttl, "text_mask": mask}
        )
        wav_len = int(dur[0] * self.sample_rate)
        chunk = self._base_chunk * self._ccf
        latent_len = max(1, (wav_len + chunk - 1) // chunk)
        xt = self._rng.standard_normal((1, self._ldim * self._ccf, latent_len)).astype(np.float32)
        lmask = np.ones((1, 1, latent_len), dtype=np.float32)
        total = np.array([self._steps], dtype=np.float32)
        for step in range(self._steps):
            feed = {
                "noisy_latent": xt,
                "text_emb": emb,
                "style_ttl": self._style_ttl,
                "text_mask": mask,
                "latent_mask": lmask,
                "current_step": np.array([step], dtype=np.float32),
                "total_step": total,
            }
            xt, *_ = self._est.run(None, feed)
        wav, *_ = self._voc.run(None, {"latent": xt})
        return np.asarray(wav, dtype=np.float32).reshape(-1)[:wav_len]

    def synthesize(self, text: str, *, language: str, speed: float = 1.0) -> Iterator[AudioChunk]:
        """Speak ``text`` sentence by sentence (first audio after the first sentence).

        ``language`` is the reply's main language; Latin and Arabic runs inside a sentence get their
        own language token."""
        if not MIN_SPEED <= speed <= MAX_SPEED:
            raise ValueError(f"speed must be between {MIN_SPEED} and {MAX_SPEED}")
        if language not in LANGUAGES:
            raise VoiceUnavailable("tts", "language_unsupported", language)
        self.load()
        np = self._np
        pause = np.zeros(int(self._pause_s * self.sample_rate), dtype=np.float32)
        seq = 0
        for sentence in split_sentences(clean_for_speech(text)):
            t0 = time.perf_counter()
            parts = []
            with self._lock:
                for lang, run in language_runs(sentence, default=language):
                    if any(c.isalnum() for c in run):
                        parts.append(self._run(run, lang if lang in LANGUAGES else language, speed))
            if not parts:
                continue
            wav = np.concatenate([*parts, pause])
            pcm = (np.clip(wav, -1.0, 1.0) * 32767.0).astype("<i2").tobytes()
            yield AudioChunk(
                pcm16=pcm,
                sample_rate=self.sample_rate,
                seq=seq,
                text=sentence,
                language=detect_script_language(sentence, language),
                synth_s=round(time.perf_counter() - t0, 3),
            )
            seq += 1
