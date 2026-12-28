"""Voice intelligence (Phase C Day 3): pure logic, the session with fake adapters, the service and
the WebSocket API.

These tests run without the optional ``voice`` extra and without model weights: they prove the
turn-taking, privacy and integration logic. Real speech recognition and the real M3 voice are
measured on real audio by scripts/voice/ (docs/verification/phase-c-day-3-voice.md); a passing
unit test here is not evidence that a model hears or speaks.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from vector.api.app import API, AppContext, create_app
from vector.core import ChatCommand
from vector.kernel.config import Settings, load_profile_yaml, load_settings
from vector.voice.audio import FRAME_BYTES, FRAME_MS, floats_to_pcm16, pcm16_to_floats
from vector.voice.endpoint import EndpointConfig, Endpointer
from vector.voice.ports import AudioChunk, Transcript, VoiceInfo, VoiceUnavailable
from vector.voice.service import (
    MANIFEST,
    PRIVACY,
    TTS_REPO,
    VoiceConfig,
    VoiceService,
    load_manifest,
)
from vector.voice.session import SessionConfig, VoiceSession
from vector.voice.stt import _EncoderReuse, decode_guards
from vector.voice.text import (
    SentenceStream,
    clean_for_speech,
    detect_script_language,
    language_runs,
    split_sentences,
)
from vector.voice.tts import SELECTED_STYLE, SupertonicVoice, preprocess
from vector.voice.wake import WakePhrases, WakeSpotter, normalize

REPO_ROOT = Path(__file__).resolve().parents[2]
SPEECH = b"\x00\x20" * (FRAME_BYTES // 2)  # a non-zero frame: the fake VAD calls it speech
SILENCE = b"\x00" * FRAME_BYTES
WS_URL = f"ws://127.0.0.1:8765{API}/voice"  # the gateway checks Host like a browser would


def frames(ms: float, speech: bool) -> list[bytes]:
    return [SPEECH if speech else SILENCE] * round(ms / FRAME_MS)


# ---- pure modules ---------------------------------------------------------------------------


def test_pcm16_round_trip() -> None:
    samples = [0.0, 0.5, -0.5, 1.0, -1.0, 2.0]
    back = pcm16_to_floats(floats_to_pcm16(samples))
    assert back[:5] == pytest.approx([0.0, 0.5, -0.5, 1.0, -1.0], abs=1e-4)
    assert back[5] == pytest.approx(1.0, abs=1e-4)  # clipped, not wrapped


def test_clean_for_speech_drops_code_and_markup() -> None:
    text = (
        "**Done.** See [the docs](https://x.y/z) or https://a.b/c\n```py\nprint(1)\n```\nUse `ls`."
    )
    spoken = clean_for_speech(text)
    assert "print" not in spoken and "**" not in spoken and "https" not in spoken
    assert "the docs" in spoken and "ls" in spoken


def test_sentence_stream_splits_on_sentences_not_decimals() -> None:
    s = SentenceStream()
    out: list[str] = []
    for delta in ["The value is 3", ".5 volts. Dr", ". Smith agrees", "! هل", " تريد المزيد؟ ok"]:
        out += s.feed(delta)
    out += s.flush()
    assert out == ["The value is 3.5 volts.", "Dr. Smith agrees!", "هل تريد المزيد؟", "ok"]


def test_split_and_language_runs() -> None:
    assert split_sentences("One. Two? Three") == ["One.", "Two?", "Three"]
    runs = language_runs("افتح ملف Project Vector الآن", default="ar")
    assert [lang for lang, _ in runs] == ["ar", "en", "ar"]
    assert detect_script_language("مرحبا") == "ar"
    assert detect_script_language("hello") == "en"


def test_endpointer_keeps_preroll_and_natural_pauses() -> None:
    ep = Endpointer(EndpointConfig())
    events = [e for f in frames(300, False) + frames(800, True) for e in ep.push(f, prob(f))]
    assert [e.kind for e in events] == ["start"]
    # a 600 ms pause inside a request does not end it
    assert not [e for f in frames(600, False) for e in ep.push(f, prob(f))]
    events = [e for f in frames(800, True) + frames(900, False) for e in ep.push(f, prob(f))]
    assert [e.kind for e in events] == ["end"]
    # the utterance includes pre-roll before the detected start (first syllable kept)
    speech_bytes = (800 + 800) / FRAME_MS * FRAME_BYTES
    assert len(events[0].audio) > speech_bytes


def test_endpointer_hesitation_after_short_burst_waits_longer() -> None:
    ep = Endpointer(EndpointConfig())
    for f in frames(1000, True):
        ep.push(f, prob(f))
    ended = [e for f in frames(900, False) for e in ep.push(f, prob(f))]  # long burst: ends
    assert [e.kind for e in ended] == ["end"]
    ep2 = Endpointer(EndpointConfig())
    for f in frames(1000, True) + frames(300, False) + frames(320, True):  # "…and then"
        ep2.push(f, prob(f))
    out = [e for f in frames(900, False) for e in ep2.push(f, prob(f))]
    assert out == []  # 900 ms is not enough after a short burst (needs 800 + 500)
    out = [e for f in frames(500, False) for e in ep2.push(f, prob(f))]
    assert [e.kind for e in out] == ["end"]


def test_endpointer_discards_clicks_and_forces_long_turns() -> None:
    ep = Endpointer(EndpointConfig(min_utterance_ms=400))
    out = [e for f in frames(200, True) + frames(1500, False) for e in ep.push(f, prob(f))]
    assert [e.kind for e in out] == ["start", "discard"]
    ep2 = Endpointer(EndpointConfig(max_utterance_s=2))
    out = [e for f in frames(3000, True) for e in ep2.push(f, prob(f))]
    assert [e.kind for e in out][:2] == ["start", "end"] and out[1].forced  # then a new turn


def test_decode_guards_bound_the_work_by_the_audio_length() -> None:
    g = decode_guards(2.0)
    assert g["temperature"] == 0.0 and g["no_repeat_ngram_size"] == 4
    assert g["max_new_tokens"] == 40
    assert decode_guards(10.0)["max_new_tokens"] == 136  # above the 10.2 tokens/s measured peak
    assert decode_guards(60.0)["max_new_tokens"] == 440  # Whisper's own window limit


def test_encoder_output_is_reused_only_for_identical_input() -> None:
    np = pytest.importorskip("numpy")

    class Fx:
        nb_max_frames = 8

        def __call__(self, audio: Any) -> Any:
            return np.tile(np.asarray(audio, dtype=np.float32), (2, 1))

    class Model:
        feature_extractor = Fx()

        def __init__(self) -> None:
            self.calls = 0

        def encode(self, features: Any) -> Any:
            self.calls += 1
            return ("encoded", float(features.sum()))

    m = Model()
    reuse = _EncoderReuse(m, np)
    out = reuse.first_window(m, [1, 2, 3, 4])  # 4 frames: 3 used (last dropped), padded to 8
    window = np.pad(np.tile(np.float32([1, 2, 3]), (2, 1)), ((0, 0), (0, 5)))
    assert m.encode(window) is out and m.calls == 1 and reuse.hits == 1
    assert m.encode(window) == ("encoded", 12.0) and m.calls == 2  # one-shot
    reuse.first_window(m, [1, 2, 3, 4])
    assert m.encode(window + 1)[1] != out[1] and reuse.hits == 1  # different input: re-encoded
    reuse.first_window(m, [1, 2, 3, 4])
    reuse.forget()
    m.encode(window)
    assert reuse.hits == 1


def test_wake_phrases_match_and_extract_the_command() -> None:
    w = WakePhrases(["vector", "فيكتور"])
    m = w.match("Hey Vector, what time is it?")
    assert m is not None and m.command == "what time is it?"
    m = w.match("يا فكتور شغل المزيكا")
    assert m is not None and m.phrase == "فيكتور" and m.command == "شغل المزيكا"
    assert w.match("Victor, stop") is not None  # Whisper often writes the name this way
    for miss in ["I studied vector calculus", "Hector said hi", "", "the vector field"]:
        assert w.match(miss) is None, miss
    # Recognizer habits seen on real output: the vocative fused on, the name split in two,
    # "hey" heard as "a". None of these may open a turn for an ordinary sentence.
    m = w.match("يفكتور عامل إيه النهارده")
    assert m is not None and m.command == "عامل إيه النهارده"
    m = w.match("يافيك تور افتح التقويم")
    assert m is not None and m.command == "افتح التقويم"
    assert w.match("A vector open my calendar") is not None
    for miss in ["يفكر في الموضوع", "في كتب كثيرة", "a vectorial approach", "a factor of two"]:
        assert w.match(miss) is None, miss
    assert normalize("إِزَّيك") == "ازيك"
    with pytest.raises(ValueError):
        WakePhrases([" ", ""])
    with pytest.raises(ValueError):
        WakePhrases(["vector"], threshold=0.2)


def test_tts_preprocess_and_identity_constants() -> None:
    assert preprocess("Hello world", "en") == "<en>Hello world.</en>"
    assert preprocess("مرحبا؟", "ar") == "<ar>مرحبا؟</ar>"
    assert SELECTED_STYLE == "M3"


@pytest.mark.parametrize("factory", ["tts", "vad", "stt"])
def test_adapters_report_unavailable_instead_of_substituting(tmp_path: Path, factory: str) -> None:
    from vector.voice.stt import WhisperRecognizer
    from vector.voice.vad import SileroVad

    make: dict[str, Callable[[], object]] = {
        "tts": lambda: SupertonicVoice(tmp_path),
        "vad": lambda: SileroVad(tmp_path / "silero_vad.onnx"),
        "stt": lambda: WhisperRecognizer(tmp_path),
    }
    with pytest.raises(VoiceUnavailable) as exc:
        make[factory]()
    assert exc.value.cause in ("dependency_missing", "model_missing")


# ---- the session, with fake adapters ----------------------------------------------------------


def prob(frame: bytes) -> float:
    return 0.9 if frame != SILENCE else 0.02


class FakeVad:
    location = "local"

    def probability(self, frame: bytes) -> float:
        return prob(frame)

    def reset(self) -> None:
        pass


class FakeStt:
    location = "local"
    name = "fake-stt"

    def __init__(self, texts: list[str], *, partials: bool = True) -> None:
        self.texts = list(texts)
        self.partials = partials
        self.calls = 0

    def transcribe(self, pcm16: bytes, **_kw: Any) -> Transcript:
        self.calls += 1
        if _kw.get("fast") and self.partials:
            return Transcript("partial", "en", 0.9, len(pcm16) / 32000, 0.01, (), self.name)
        text = self.texts.pop(0) if self.texts else ""
        lang = "ar" if detect_script_language(text) == "ar" else "en"
        return Transcript(text, lang, 0.99, len(pcm16) / 32000, 0.01, (), self.name)


class FakeTts:
    location = "local"
    info = VoiceInfo("supertonic-3/M3", "fake", "M3", ("ar", "en"), 44100, "test", "test")

    def __init__(self, fail: bool = False) -> None:
        self.fail = fail
        self.spoken: list[tuple[str, str]] = []

    def synthesize(self, text: str, *, language: str, speed: float) -> Iterator[AudioChunk]:
        if self.fail:
            raise VoiceUnavailable("tts", "model_missing", "no weights")
        self.spoken.append((language, text))
        yield AudioChunk(b"\x01\x00" * 4410, 44100, 0, text, language, 0.01)


class FakeCore:
    def __init__(self, parts: list[str] | None = None, delay: float = 0.0) -> None:
        self.parts = parts or ["Sure.", " The answer is ready."]
        self.delay = delay
        self.commands: list[ChatCommand] = []
        self.cancelled = 0

    async def handle(self, cmd: ChatCommand, emit: Callable[[dict[str, Any]], Any]) -> None:
        self.commands.append(cmd)
        cid = cmd.conversation_id or "conv-1"
        try:
            for p in self.parts:
                await asyncio.sleep(self.delay)
                await emit({"type": "chat.delta", "text": p, "conversation_id": cid})
            await emit({"type": "chat.complete", "conversation_id": cid, "state": "completed"})
        except asyncio.CancelledError:
            self.cancelled += 1
            raise


class Harness:
    def __init__(
        self,
        texts: list[str],
        *,
        core: FakeCore | None = None,
        tts: FakeTts | None = None,
        config: SessionConfig | None = None,
        wake: WakeSpotter | None = None,
    ) -> None:
        self.events: list[dict[str, Any]] = []
        self.audio: list[bytes] = []
        self.audits: list[tuple[str, str, dict[str, Any]]] = []
        self.stt = FakeStt(texts)
        self.core = core or FakeCore()
        self.tts = tts if tts is not None else FakeTts()
        self.executor = ThreadPoolExecutor(max_workers=2)

        async def send(ev: dict[str, Any]) -> None:
            self.events.append(ev)

        async def send_audio(pcm: bytes) -> None:
            self.audio.append(pcm)

        self.session = VoiceSession(
            vad=FakeVad(),
            recognizer=self.stt,
            synthesizer=self.tts,
            core_handle=self.core.handle,
            send_event=send,
            send_audio=send_audio,
            executor=self.executor,
            config=config or SessionConfig(partial_interval_s=0),
            wake=wake,
            audit=lambda a, r, d: self.audits.append((a, r, d)),
        )

    def kinds(self) -> list[str]:
        return [e["type"] for e in self.events]

    async def feed(self, fs: list[bytes]) -> None:
        for f in fs:
            await self.session.on_frame(f)

    async def settle(self, until: Callable[[], bool], limit_s: float = 5.0) -> None:
        loop = asyncio.get_running_loop()
        end = loop.time() + limit_s
        while not until():
            assert loop.time() < end, f"timed out; events: {self.kinds()}"
            await asyncio.sleep(0.01)

    async def utter(self, ms: float = 900) -> None:
        await self.feed(frames(ms, True) + frames(1000, False))


def run(coro: Any) -> Any:
    return asyncio.run(coro)


def test_frames_are_dropped_unless_mic_is_on_and_unmuted() -> None:
    async def go() -> None:
        h = Harness(["hello there"])
        await h.session.start()
        await h.utter()
        await h.session.set_mic(True, muted=True)
        await h.utter()
        assert h.stt.calls == 0 and "vad.start" not in h.kinds()
        assert h.session.stats.frames_dropped == h.session.stats.frames_in
        await h.session.close()

    run(go())


def test_partials_use_the_wake_model_so_the_final_never_waits_behind_them() -> None:
    async def go() -> None:
        small = FakeStt([], partials=True)
        h = Harness(
            ["the final words"],
            config=SessionConfig(partial_interval_s=0.5),
            wake=WakeSpotter(small, WakePhrases(["vector"])),
        )
        await h.session.start()
        await h.session.set_mic(True)
        await h.feed(frames(800, True))
        await h.settle(lambda: "stt.partial" in h.kinds())
        await h.feed(frames(1000, False))
        await h.settle(lambda: "stt.final" in h.kinds())
        assert small.calls >= 1
        assert h.stt.calls == 1  # the main recognizer only ever ran the final transcript
        final = next(e for e in h.events if e["type"] == "stt.final")
        assert final["text"] == "the final words"
        await h.session.close()

    run(go())


def test_full_turn_goes_through_core_and_speaks_m3_audio() -> None:
    async def go() -> None:
        h = Harness(["What is the status?", "And the next one?"])
        await h.session.start()
        await h.session.set_mic(True)
        await h.utter()
        await h.settle(lambda: "tts.end" in h.kinds())
        k = h.kinds()
        assert k.index("vad.start") < k.index("vad.end") < k.index("stt.final")
        assert (
            k.index("stt.final") < k.index("tts.start") < k.index("tts.chunk") < k.index("tts.end")
        )
        assert h.core.commands[0].content == "What is the status?"
        assert h.core.commands[0].conversation_id is None
        assert h.tts.spoken == [("en", "Sure."), ("en", "The answer is ready.")]
        assert len(h.audio) == 2
        start = next(e for e in h.events if e["type"] == "tts.start")
        assert start["voice_id"] == "supertonic-3/M3"
        assert all(e.get("source") == "voice" for e in h.events if e["type"].startswith("chat."))
        await h.settle(lambda: h.session.state == "listening")
        # the next turn continues the same conversation
        await h.utter()
        await h.settle(lambda: len(h.core.commands) == 2)
        assert h.core.commands[1].conversation_id == "conv-1"
        assert h.core.commands[1].request_id.startswith("voice-")
        await h.session.close()

    run(go())


def test_barge_in_stops_playback_cancels_the_turn_and_keeps_the_session() -> None:
    async def go() -> None:
        core = FakeCore(parts=["One.", " Two.", " Three.", " Four.", " Five."], delay=0.15)
        h = Harness(["Tell me a long story", "Stop, what time is it?"], core=core)
        await h.session.start()
        await h.session.set_mic(True)
        await h.utter()
        await h.settle(lambda: "tts.chunk" in h.kinds())
        await h.session.on_playback(True)  # the HUD reports it is playing
        await h.feed(frames(500, True))  # the user talks over the reply
        assert "playback.stop" in h.kinds()
        stop = next(e for e in h.events if e["type"] == "playback.stop")
        assert stop["reason"] == "barge_in"
        await h.settle(lambda: core.cancelled == 1)
        await h.feed(frames(400, True) + frames(1000, False))  # finish the new sentence
        await h.settle(lambda: len(core.commands) == 2)
        assert core.commands[1].content == "Stop, what time is it?"
        assert core.commands[1].conversation_id == "conv-1"  # same conversation, no restart
        assert h.session.stats.barge_ins == 1
        assert ("voice.barge_in", "ok", {}) in h.audits
        await h.session.close()

    run(go())


def test_speech_over_the_reply_is_ignored_when_barge_in_is_off() -> None:
    async def go() -> None:
        core = FakeCore(parts=["One.", " Two.", " Three."], delay=0.2)
        h = Harness(["first", "second"], core=core, config=SessionConfig(barge_in=False))
        await h.session.start()
        await h.session.set_mic(True)
        await h.utter()
        await h.settle(lambda: h.session.state in ("thinking", "speaking"))
        await h.utter(600)
        await h.settle(lambda: "tts.end" in h.kinds())
        assert "playback.stop" not in h.kinds() and len(core.commands) == 1
        await h.session.close()

    run(go())


def test_voice_failure_is_reported_and_never_substituted() -> None:
    async def go() -> None:
        h = Harness(["hello"], tts=FakeTts(fail=True))
        await h.session.start()
        await h.session.set_mic(True)
        await h.utter()
        await h.settle(lambda: "voice.unavailable" in h.kinds())
        assert "tts.chunk" not in h.kinds() and h.audio == []
        ev = next(e for e in h.events if e["type"] == "voice.unavailable")
        assert ev["component"] == "tts" and ev["cause"] == "model_missing"
        assert "chat.complete" in h.kinds()  # the reply still arrives as text
        await h.session.close()

    run(go())


def test_wake_mode_drops_unaddressed_speech_and_passes_the_command_on() -> None:
    async def go() -> None:
        wake_stt = FakeStt(
            ["the weather is nice", "Vector, open my calendar", "Vector.", ""], partials=False
        )
        spotter = WakeSpotter(wake_stt, WakePhrases(["vector"]))
        h = Harness(
            ["Vector, open my calendar", "what is next?"],
            config=SessionConfig(wake_mode=True, partial_interval_s=0),
            wake=spotter,
        )
        await h.session.start()
        await h.session.set_mic(True)
        assert h.session.state == "awaiting_wake"
        await h.utter()  # not addressed: dropped silently
        await h.settle(lambda: h.session.stats.wake_rejected == 1)
        assert h.core.commands == [] and "stt.final" not in h.kinds()
        await h.utter()  # phrase + command in one breath
        await h.settle(lambda: len(h.core.commands) == 1)
        assert h.core.commands[0].content == "open my calendar"
        assert "wake.detected" in h.kinds()
        await h.settle(lambda: h.session.state == "awaiting_wake")
        await h.utter()  # bare phrase: the next utterance is the command
        await h.settle(lambda: h.session.state == "listening")
        await h.utter()
        await h.settle(lambda: len(h.core.commands) == 2)
        assert h.core.commands[1].content == "what is next?"
        await h.session.close()

    run(go())


def test_audit_records_events_never_audio_or_transcripts() -> None:
    async def go() -> None:
        secret = "my bank PIN is 4321"
        h = Harness([secret])
        await h.session.start()
        await h.session.set_mic(True)
        await h.utter()
        await h.settle(lambda: "tts.end" in h.kinds())
        await h.session.set_mic(False)
        dumped = json.dumps(h.audits)
        assert secret not in dumped and "4321" not in dumped
        actions = [a for a, _r, _d in h.audits]
        assert actions[:2] == ["voice.mic", "voice.turn"] and actions[-1] == "voice.mic"
        await h.session.close()

    run(go())


def test_cancel_turn_speak_text_and_empty_transcripts() -> None:
    async def go() -> None:
        core = FakeCore(parts=["One.", " Two.", " Three."], delay=0.3)
        h = Harness(["", "do something slow"], core=core)
        await h.session.start()
        await h.session.set_mic(True)
        await h.utter()  # empty transcript: no turn
        await h.settle(lambda: "stt.final" in h.kinds())
        await asyncio.sleep(0.05)
        assert core.commands == []
        await h.utter()
        await h.settle(lambda: len(core.commands) == 1)
        await h.session.cancel_turn()
        await h.settle(lambda: core.cancelled == 1)
        await h.session.speak("مرحبا، كيف يمكنني المساعدة؟")
        await h.settle(lambda: ("ar", "مرحبا، كيف يمكنني المساعدة؟") in h.tts.spoken)
        await h.session.close()

    run(go())


def test_spoken_text_streams_sentence_by_sentence_in_each_language() -> None:
    async def go() -> None:
        h = Harness([])
        await h.session.start()
        await h.session.speak("تمام، التقرير جاهز. The summary is on your screen. هل أرسله؟")
        await h.settle(lambda: "tts.end" in h.kinds())
        # three items, each synthesised and sent on its own (not the paragraph as one block)
        assert h.tts.spoken == [
            ("ar", "تمام، التقرير جاهز."),
            ("en", "The summary is on your screen."),
            ("ar", "هل أرسله؟"),
        ]
        assert sum(k == "tts.chunk" for k in h.kinds()) == 3
        await h.session.close()

    run(go())


def test_wake_mode_needs_a_spotter() -> None:
    async def go() -> None:
        h = Harness([])
        with pytest.raises(VoiceUnavailable):
            await h.session.set_wake_mode(True)
        with pytest.raises(ValueError):
            Harness([], config=SessionConfig(wake_mode=True))

    run(go())


# ---- service: pinned models, verification, privacy ------------------------------------------


def config_for(models_dir: Path, **kw: Any) -> VoiceConfig:
    base: dict[str, Any] = {
        "enabled": True,
        "models_dir": models_dir,
        "stt_model": "Systran/faster-whisper-small",
        "stt_arabic_model": None,
        "wake_model": "Systran/faster-whisper-base",
        "wake_phrases": ("vector",),
        "speed": 1.05,
        "steps": 8,
        "threads": 2,
        "end_silence_ms": 800,
        "idle_unload_s": 0,
        "verify_models": True,
        "min_free_mb": 0,
        "allow_cloud_audio": False,
    }
    base.update(kw)
    return VoiceConfig(**base)


def test_status_without_models_is_honest(tmp_path: Path) -> None:
    svc = VoiceService(config_for(tmp_path))
    st = svc.status()
    assert st["ready"] is False
    assert st["components"]["tts"]["files_present"] is False
    assert st["components"]["tts"]["voice_id"] == "supertonic-3/M3"
    assert st["privacy"]["stores_audio"] is False and st["privacy"]["audio_leaves_device"] is False
    assert st["privacy"] == PRIVACY
    assert all(not c.get("loaded") for c in st["components"].values())
    svc.close()


def test_verify_refuses_unpinned_missing_and_tampered_models(tmp_path: Path) -> None:
    good = b"model bytes"
    manifest = {
        "models": {
            "acme/stt": {
                "revision": "0" * 40,
                "files": [
                    {
                        "path": "model.bin",
                        "bytes": len(good),
                        "sha256": hashlib.sha256(good).hexdigest(),
                    }
                ],
            }
        }
    }
    svc = VoiceService(config_for(tmp_path, stt_model="acme/stt"), manifest)
    with pytest.raises(VoiceUnavailable) as e1:
        svc.verify("stt", "unknown/model")
    assert e1.value.cause == "not_pinned"
    with pytest.raises(VoiceUnavailable) as e2:
        svc.verify("stt", "acme/stt")
    assert e2.value.cause == "model_missing"
    target = tmp_path / "acme__stt" / "model.bin"
    target.parent.mkdir(parents=True)
    target.write_bytes(b"model bytez")  # same size, different content
    with pytest.raises(VoiceUnavailable) as e3:
        svc.verify("stt", "acme/stt")
    assert e3.value.cause == "model_mismatch"
    target.write_bytes(good)
    assert svc.verify("stt", "acme/stt") == target.parent
    with pytest.raises(VoiceUnavailable) as e4:
        svc._require_local("stt", "cloud")
    assert e4.value.cause == "cloud_refused"
    svc.close()


def test_manifest_matches_the_lock_file_and_pins_only_the_selected_voice() -> None:
    manifest = load_manifest(MANIFEST)
    lock = json.loads((REPO_ROOT / "scripts/voice/voice-models.lock.json").read_text())
    for repo, entry in manifest["models"].items():
        locked = {
            (f["path"], f["bytes"], f["sha256"], f["revision"])
            for f in lock["files"]
            if f["repo"] == repo and f["set"] == entry["set"]
        }
        mine = {(f["path"], f["bytes"], f["sha256"], entry["revision"]) for f in entry["files"]}
        assert mine == locked, repo
        assert len(entry["revision"]) == 40
    styles = [
        f["path"] for f in manifest["models"][TTS_REPO]["files"] if "voice_styles" in f["path"]
    ]
    assert styles == ["voice_styles/M3.json"]  # the one selected voice identity
    assert not any("jarvis" in repo.lower() for repo in manifest["models"])


def test_voice_settings_defaults_and_preview_profile() -> None:
    s = Settings()
    assert s.voice_allow_cloud_audio is False and s.voice_verify_models is True
    assert s.voice_wake_phrases == ["vector", "فيكتور"]
    assert load_profile_yaml("preview")["voice_enabled"] is False
    assert load_profile_yaml("try")["voice_enabled"] is True  # voice first (directive #9 B)


# ---- API ------------------------------------------------------------------------------------


def test_status_endpoint_requires_the_token_and_loads_nothing(
    client: TestClient, auth: dict[str, str]
) -> None:
    assert client.get(f"{API}/voice/status").status_code == 401
    r = client.get(f"{API}/voice/status", headers=auth)
    assert r.status_code == 200
    body = r.json()
    assert body["privacy"]["stores_audio"] is False
    assert body["components"]["tts"]["loaded"] is False


def _protocols(ctx: AppContext, token: str | None = None) -> list[str]:
    return ["vector.voice.v1", f"token.{token or ctx.token}"]


def test_socket_rejects_a_bad_token(client: TestClient, ctx: AppContext) -> None:
    with (
        pytest.raises(WebSocketDisconnect),
        client.websocket_connect(WS_URL, subprotocols=_protocols(ctx, "wrong")) as ws,
    ):
        ws.receive_text()


def test_socket_is_closed_when_voice_is_disabled(tmp_path: Path) -> None:
    settings = load_settings(profile="test", data_dir=str(tmp_path / "d"), voice_enabled=False)
    app = create_app(settings)
    with TestClient(app, base_url="http://127.0.0.1:8765") as c:
        ctx = app.state.ctx
        with (
            pytest.raises(WebSocketDisconnect),
            c.websocket_connect(WS_URL, subprotocols=_protocols(ctx)) as ws,
        ):
            ws.receive_text()
        entries = ctx.guardian.audit.recent(5)
        assert any(e.action == "voice.connect" and e.outcome == "denied" for e in entries)


def test_socket_needs_consent_and_runs_a_turn_through_core(
    client: TestClient, ctx: AppContext, monkeypatch: pytest.MonkeyPatch
) -> None:
    core = FakeCore()
    stt = FakeStt(["What is on my calendar?"])
    loads: list[str] = []
    monkeypatch.setattr(ctx.voice, "vad", lambda: loads.append("vad") or FakeVad())
    monkeypatch.setattr(ctx.voice, "recognizer", lambda: loads.append("stt") or stt)
    monkeypatch.setattr(ctx.voice, "synthesizer", lambda: FakeTts())
    monkeypatch.setattr(ctx.voice, "wake_recognizer", lambda: FakeStt([]))
    monkeypatch.setattr(ctx.core, "handle", core.handle)
    with client.websocket_connect(WS_URL, subprotocols=_protocols(ctx)) as ws:
        ws.send_bytes(SPEECH)  # before consent: ignored
        ws.send_text(json.dumps({"type": "mic.state", "on": True}))
        assert json.loads(ws.receive_text())["code"] == "not_started"
        ws.send_text(json.dumps({"type": "session.start", "consent": {"microphone": False}}))
        assert json.loads(ws.receive_text())["code"] == "consent_required"
        assert loads == []  # no consent: no model was even loaded
        ws.send_text(json.dumps({"type": "session.start", "consent": {"microphone": True}}))
        seen = receive_until(ws, "ready")
        ready = seen[-1]
        assert ready["voice"] == "supertonic-3/M3" and ready["privacy"]["stores_audio"] is False
        ws.send_text(json.dumps({"type": "mic.state", "on": True}))
        ws.send_bytes(b"".join(frames(900, True) + frames(1000, False)))
        events = receive_until(ws, "tts.end")
        kinds = [e["type"] for e in events]
        assert "stt.final" in kinds and "chat.complete" in kinds and "tts.chunk" in kinds
        assert core.commands[0].content == "What is on my calendar?"
        ws.send_text(json.dumps({"type": "session.stop"}))
        receive_until(ws, "session.stopped")
    actions = [(e.action, e.outcome) for e in ctx.guardian.audit.recent(40)]
    assert ("voice.connect", "ok") in actions
    assert ("voice.session", "denied") in actions and ("voice.session", "ok") in actions
    assert ("voice.mic", "ok") in actions and ("voice.turn", "ok") in actions


def test_socket_rejects_malformed_frames(
    client: TestClient, ctx: AppContext, monkeypatch: pytest.MonkeyPatch
) -> None:
    with client.websocket_connect(WS_URL, subprotocols=_protocols(ctx)) as ws:
        ws.send_text("{not json")
        assert json.loads(ws.receive_text())["code"] == "invalid_message"
        ws.send_text(
            json.dumps({"type": "session.start", "consent": {"microphone": True}, "extra": 1})
        )
        assert json.loads(ws.receive_text())["code"] == "invalid_message"
        ws.send_text(json.dumps({"type": "ping"}))
        assert json.loads(ws.receive_text())["type"] == "pong"


def test_socket_reports_missing_models_instead_of_pretending(
    client: TestClient, ctx: AppContext
) -> None:
    with client.websocket_connect(WS_URL, subprotocols=_protocols(ctx)) as ws:
        ws.send_text(json.dumps({"type": "session.start", "consent": {"microphone": True}}))
        events = receive_until(ws, "voice.unavailable")
        assert events[-1]["component"] in ("vad", "stt")
        ws.send_text(json.dumps({"type": "mic.state", "on": True}))
        assert json.loads(ws.receive_text())["code"] == "not_started"


def receive_until(ws: Any, kind: str, limit: int = 200) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for _ in range(limit):
        msg = ws.receive()
        if msg.get("text") is None:
            continue  # binary audio
        ev = json.loads(msg["text"])
        out.append(ev)
        if ev["type"] == kind:
            return out
    raise AssertionError(f"{kind} not received: {[e['type'] for e in out]}")
