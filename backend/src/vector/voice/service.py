"""Voice service: pinned model files, lazy shared adapters, status, and the privacy contract.

One instance per application. Models load on the first session that needs them (never at startup),
are shared by all sessions, and are unloaded after ``voice_idle_unload_s`` without a session. Every
model file is checked against the pinned size and SHA-256 in ``models.json`` before its first load
(V-4); a model that is not pinned is refused rather than loaded. Nothing here records audio.
"""

from __future__ import annotations

import asyncio
import hashlib
import importlib.util
import json
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from vector.kernel.config import Settings
from vector.kernel.hardware import detect
from vector.voice.endpoint import EndpointConfig
from vector.voice.ports import Location, VoiceUnavailable
from vector.voice.session import SessionConfig
from vector.voice.stt import VOCABULARY

MANIFEST = Path(__file__).with_name("models.json")
TTS_REPO = "supertone-oss-archive/supertonic-3"
VAD_REPO = "snakers4/silero-vad"
_CHUNK = 1 << 20

PRIVACY = {
    "microphone": "opens only after an explicit user action in the browser; indicator always lit",
    "stores_audio": False,
    "audio_leaves_device": False,
    "wake_mode_default": "off",
    "transcripts": "kept only as the conversation messages Core already stores for typed chat",
    "sensitive_actions": "Guardian decides exactly as for typed chat; voice approves nothing",
}


def load_manifest(path: Path = MANIFEST) -> dict[str, Any]:
    data: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    return data


def repo_dir(models_dir: Path, repo: str) -> Path:
    return models_dir / repo.replace("/", "__")


@dataclass(frozen=True)
class VoiceConfig:
    enabled: bool
    models_dir: Path
    stt_model: str
    stt_arabic_model: str | None
    wake_model: str
    wake_phrases: tuple[str, ...]
    speed: float
    steps: int
    threads: int
    end_silence_ms: int
    idle_unload_s: int
    verify_models: bool
    min_free_mb: int
    allow_cloud_audio: bool

    @classmethod
    def from_settings(cls, s: Settings) -> VoiceConfig:
        return cls(
            enabled=s.voice_enabled,
            models_dir=s.voice_models_dir or (s.data_dir / "models" / "voice"),
            stt_model=s.voice_stt_model,
            stt_arabic_model=s.voice_stt_arabic_model,
            wake_model=s.voice_wake_model,
            wake_phrases=tuple(s.voice_wake_phrases),
            speed=s.voice_tts_speed,
            steps=s.voice_tts_steps,
            threads=s.voice_threads,
            end_silence_ms=s.voice_end_silence_ms,
            idle_unload_s=s.voice_idle_unload_s,
            verify_models=s.voice_verify_models,
            min_free_mb=s.voice_min_free_mb,
            allow_cloud_audio=s.voice_allow_cloud_audio,
        )


class VoiceService:
    def __init__(self, config: VoiceConfig, manifest: dict[str, Any] | None = None) -> None:
        self.config = config
        self.manifest = manifest if manifest is not None else load_manifest()
        self.executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix="voice")
        self._lock = threading.Lock()
        self._verified: dict[str, float] = {}
        self._stt: Any = None
        self._wake_stt: Any = None
        self._tts: Any = None
        # short lines already synthesised, kept between sessions while the voice is loaded
        self.phrases: dict[tuple[str, str], list[Any]] = {}
        self._sessions = 0
        self._last_release = time.monotonic()
        self._unload_handle: asyncio.TimerHandle | None = None

    # ---- capability --------------------------------------------------------------------------
    @staticmethod
    def extra_installed() -> bool:
        return all(importlib.util.find_spec(m) is not None for m in ("numpy", "onnxruntime"))

    @staticmethod
    def stt_installed() -> bool:
        return importlib.util.find_spec("faster_whisper") is not None

    def _entry(self, component: str, repo: str) -> dict[str, Any]:
        entry = self.manifest.get("models", {}).get(repo)
        if entry is None:
            raise VoiceUnavailable(component, "not_pinned", f"{repo} is not in the voice manifest")
        return dict(entry)

    def files_present(self, repo: str) -> bool:
        entry = self.manifest.get("models", {}).get(repo)
        if entry is None:
            return False
        base = repo_dir(self.config.models_dir, repo)
        return all((base / f["path"]).is_file() for f in entry["files"])

    def verify(self, component: str, repo: str) -> Path:
        """Size and SHA-256 of every file of ``repo``; cached per file mtime."""
        entry = self._entry(component, repo)
        base = repo_dir(self.config.models_dir, repo)
        for f in entry["files"]:
            path = base / f["path"]
            if not path.is_file():
                raise VoiceUnavailable(component, "model_missing", str(path))
            st = path.stat()
            if st.st_size != f["bytes"]:
                raise VoiceUnavailable(
                    component, "model_mismatch", f"{f['path']}: size {st.st_size}"
                )
            if not self.config.verify_models or self._verified.get(str(path)) == st.st_mtime:
                continue
            h = hashlib.sha256()
            with path.open("rb") as fh:
                for block in iter(lambda: fh.read(_CHUNK), b""):
                    h.update(block)
            if h.hexdigest() != f["sha256"]:
                raise VoiceUnavailable(component, "model_mismatch", f"{f['path']}: sha256 differs")
            self._verified[str(path)] = st.st_mtime
        return base

    def _admit(self, component: str) -> None:
        free = detect().mem_available_mb
        if free is not None and free < self.config.min_free_mb:
            raise VoiceUnavailable(
                component, "insufficient_memory", f"{free} MB free < {self.config.min_free_mb} MB"
            )

    def _require_local(self, component: str, location: Location) -> None:
        if location != "local" and not self.config.allow_cloud_audio:
            raise VoiceUnavailable(component, "cloud_refused", "audio may not leave this device")

    # ---- adapters (blocking: call from the executor) ---------------------------------------------
    def vad(self) -> Any:
        """A fresh detector per session (it carries recurrent state); the file is tiny."""
        from vector.voice.vad import SileroVad

        entry = self._entry("vad", VAD_REPO)
        base = self.verify("vad", VAD_REPO)
        return SileroVad(base / entry["files"][0]["path"])

    def recognizer(self) -> Any:
        with self._lock:
            if self._stt is None:
                from vector.voice.stt import WhisperRecognizer

                self._admit("stt")
                main = self.verify("stt", self.config.stt_model)
                ar = None
                if self.config.stt_arabic_model:
                    ar = self.verify("stt", self.config.stt_arabic_model)
                rec = WhisperRecognizer(main, arabic_model_dir=ar, threads=self.config.threads)
                self._require_local("stt", rec.location)
                rec.load()
                self._stt = rec
            return self._stt

    def wake_recognizer(self) -> Any:
        with self._lock:
            if self._wake_stt is None:
                from vector.voice.stt import WhisperRecognizer

                base = self.verify("wake", self.config.wake_model)
                rec = WhisperRecognizer(base, threads=1)
                rec.load()
                self._wake_stt = rec
            return self._wake_stt

    def synthesizer(self) -> Any:
        with self._lock:
            if self._tts is None:
                from vector.voice.tts import SupertonicVoice

                self._admit("tts")
                base = self.verify("tts", TTS_REPO)
                tts = SupertonicVoice(base, threads=self.config.threads, steps=self.config.steps)
                self._require_local("tts", tts.location)
                tts.load()
                self._tts = tts
            return self._tts

    def session_config(self, *, wake_mode: bool) -> SessionConfig:
        return SessionConfig(
            endpoint=EndpointConfig(end_silence_ms=float(self.config.end_silence_ms)),
            speed=self.config.speed,
            wake_mode=wake_mode,
            vocabulary=VOCABULARY,
        )

    # ---- lifetime ---------------------------------------------------------------------------
    def acquire(self) -> None:
        self._sessions += 1
        if self._unload_handle is not None:
            self._unload_handle.cancel()
            self._unload_handle = None

    def release(self) -> None:
        self._sessions = max(0, self._sessions - 1)
        self._last_release = time.monotonic()
        if self._sessions == 0 and self.config.idle_unload_s > 0:
            loop = asyncio.get_running_loop()
            self._unload_handle = loop.call_later(self.config.idle_unload_s, self.unload)

    def unload(self) -> None:
        with self._lock:
            if self._sessions:
                return
            self._stt = self._wake_stt = None
            if self._tts is not None:
                self._tts.unload()
            self._tts = None
            self.phrases.clear()

    def close(self) -> None:
        self.unload()
        self.executor.shutdown(wait=False, cancel_futures=True)

    # ---- status ----------------------------------------------------------------------------------
    def status(self) -> dict[str, Any]:
        c = self.config
        models = self.manifest.get("models", {})

        def comp(repo: str | None, loaded: bool) -> dict[str, Any]:
            if repo is None:
                return {"configured": False}
            entry = models.get(repo)
            return {
                "configured": True,
                "model": repo,
                "pinned": entry is not None,
                "revision": entry["revision"][:12] if entry else None,
                "license": entry.get("license") if entry else None,
                "files_present": self.files_present(repo),
                "loaded": loaded,
                "location": "local",
            }

        tts = comp(TTS_REPO, self._tts is not None)
        tts.update({"voice_id": "supertonic-3/M3", "style": "M3", "languages": ["ar", "en"]})
        components = {
            "vad": comp(VAD_REPO, False),
            "stt": comp(c.stt_model, self._stt is not None),
            "stt_arabic": comp(c.stt_arabic_model, self._stt is not None),
            "wake": comp(c.wake_model, self._wake_stt is not None),
            "tts": tts,
        }
        ready = (
            c.enabled
            and self.extra_installed()
            and self.stt_installed()
            and all(v.get("files_present") for k, v in components.items() if v.get("configured"))
        )
        return {
            "enabled": c.enabled,
            "extra_installed": self.extra_installed() and self.stt_installed(),
            "ready": ready,
            "components": components,
            "wake_phrases": list(c.wake_phrases),
            "speed": c.speed,
            "sessions": self._sessions,
            "privacy": PRIVACY,
        }
