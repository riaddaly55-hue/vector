"""Voice pipeline on the real pinned models (local only).

These tests load the actual Silero VAD, faster-whisper and Supertonic 3 M3 weights, so they need
the ``voice`` extra and a models directory fetched with ``scripts/voice/fetch_voice_models.py``.
Point ``VECTOR_VOICE_TEST_MODELS`` at that directory to run them; without it they are skipped
(CI has no weights). They complement the fake-backed tests in ``test_voice.py``: nothing here is
mocked, and the speech that is recognised is speech the selected voice really produced.
"""

from __future__ import annotations

import os
import re
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any

import pytest

from vector.voice.audio import FRAME_BYTES, SAMPLE_RATE
from vector.voice.ports import VoiceUnavailable
from vector.voice.service import VoiceConfig, VoiceService
from vector.voice.tts import VOICE_ID
from vector.voice.wake import WakePhrases, WakeSpotter

MODELS = os.environ.get("VECTOR_VOICE_TEST_MODELS", "")
pytestmark = pytest.mark.skipif(
    not MODELS or not Path(MODELS).is_dir() or not VoiceService.stt_installed(),
    reason="set VECTOR_VOICE_TEST_MODELS to a fetched voice-runtime set to run",
)


@pytest.fixture(scope="module")
def service() -> Any:
    svc = VoiceService(
        VoiceConfig(
            enabled=True,
            models_dir=Path(MODELS),
            stt_model="Systran/faster-whisper-small",
            stt_arabic_model=None,
            wake_model="Systran/faster-whisper-base",
            wake_phrases=("vector", "فيكتور"),
            speed=1.0,
            steps=8,
            threads=2,
            end_silence_ms=800,
            idle_unload_s=0,
            verify_models=True,
            min_free_mb=0,
            allow_cloud_audio=False,
        )
    )
    yield svc
    svc.close()


def plain(text: str) -> str:
    return " ".join(re.sub(r"[^\w\s]", " ", text.lower()).split())


def speak(service: Any, text: str, lang: str) -> tuple[Any, bytes]:
    """Synthesise with M3 and return (float samples at 44.1 kHz, PCM16 resampled to 16 kHz)."""
    np: Any = pytest.importorskip("numpy")
    tts = service.synthesizer()
    chunks = list(tts.synthesize(text, language=lang, speed=1.0))
    assert chunks and all(c.sample_rate == tts.sample_rate == 44_100 for c in chunks)
    assert [c.seq for c in chunks] == list(range(len(chunks)))
    pcm = b"".join(c.pcm16 for c in chunks)
    x = np.frombuffer(pcm, dtype="<i2").astype(np.float32) / 32768.0
    t_out = np.arange(int(len(x) * SAMPLE_RATE / tts.sample_rate)) / SAMPLE_RATE
    y = np.interp(t_out, np.arange(len(x)) / tts.sample_rate, x)
    return x, (np.clip(y, -1, 1) * 32767).astype("<i2").tobytes()


def test_selected_voice_is_m3_and_models_verify(service: Any) -> None:
    tts = service.synthesizer()
    assert tts.info.voice_id == VOICE_ID == "supertonic-3/M3"
    assert tts.info.style == "M3"
    assert set(tts.info.languages) == {"ar", "en"}
    with pytest.raises(VoiceUnavailable) as exc:
        list(tts.synthesize("Bonjour", language="fr"))
    assert exc.value.cause == "language_unsupported"


@pytest.mark.parametrize(
    ("lang", "text"),
    [
        ("en", "The research report is ready. Shall I open it?"),
        ("ar", "التقرير جاهز الآن. هل أفتحه لك؟"),
    ],
)
def test_m3_speech_is_heard_by_vad_and_recognised(service: Any, lang: str, text: str) -> None:
    np: Any = pytest.importorskip("numpy")
    x, pcm16 = speak(service, text, lang)
    seconds = len(x) / 44_100
    assert 1.0 < seconds < 8.0
    assert float(np.sqrt(np.mean(x**2))) > 0.02  # audible, not silence
    assert float(np.max(np.abs(x))) <= 1.0

    vad = service.vad()
    probs = [
        vad.probability(pcm16[i : i + FRAME_BYTES])
        for i in range(0, len(pcm16) - FRAME_BYTES + 1, FRAME_BYTES)
    ]
    assert max(probs) > 0.9
    assert sum(p > 0.5 for p in probs) / len(probs) > 0.4  # mostly speech
    vad.reset()
    silence = [vad.probability(bytes(FRAME_BYTES)) for _ in range(30)]
    assert max(silence) < 0.1

    t = service.recognizer().transcribe(pcm16, language=None)
    assert t.language == lang
    # Character similarity, not exact words: small Whisper drops a letter now and then
    # (it heard "التقير" for "التقرير" on the first run). Both runs score well above 0.8.
    score = SequenceMatcher(None, plain(text), plain(t.text)).ratio()
    assert score >= 0.8, (t.text, score)


def test_wake_phrase_is_spotted_in_real_speech(service: Any) -> None:
    spotter = WakeSpotter(service.wake_recognizer(), WakePhrases(("vector", "فيكتور")))
    _, wake = speak(service, "Vector, what time is it?", "en")
    match, transcript = spotter.spot(wake)
    assert match is not None, transcript.text
    assert "time" in match.command.lower()
    _, other = speak(service, "The weather is nice today.", "en")
    assert spotter.spot(other)[0] is None


def test_synthesis_and_recognition_open_no_socket(
    service: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Gate S-6: the real models run with the network cut. Any connect attempt fails the test."""
    import socket

    attempts: list[object] = []

    def refuse(self: socket.socket, address: object) -> None:
        attempts.append(address)
        raise OSError("network is not allowed in the voice path")

    monkeypatch.setattr(socket.socket, "connect", refuse)
    monkeypatch.setattr(socket.socket, "connect_ex", refuse)
    monkeypatch.setattr(socket, "create_connection", lambda *a, **k: refuse(None, a))  # type: ignore[arg-type]
    _, pcm16 = speak(service, "Offline check.", "en")
    service.recognizer().transcribe(pcm16, language=None)
    spotter = WakeSpotter(service.wake_recognizer(), WakePhrases(("vector",)))
    spotter.spot(pcm16)
    assert attempts == []
