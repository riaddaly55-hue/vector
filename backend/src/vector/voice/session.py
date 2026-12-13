"""One live voice conversation: microphone frames in, Core turns, the selected voice out.

    frames -> VAD -> endpointer -> (wake spotter) -> STT -> Core.handle(ChatCommand) -> sentence
    stream
           -> Supertonic M3 -> audio out

The session never reasons on its own: every understood utterance becomes an ordinary ``ChatCommand``
for the Core Intelligence Engine, with the same routing, Guardian checks, memory and audit as typed
chat. Replies are spoken sentence by sentence while Core is still streaming.

**Barge-in.** While V.E.C.T.O.R. is thinking or speaking, sustained speech (``barge_in_ms`` above
``barge_in_threshold``) stops playback (``playback.stop``), cancels the queued speech and the
running Core turn, and keeps listening: the interrupting sentence is recorded from its first
syllable (endpointer pre-roll) and becomes the next turn in the same conversation. The session
itself is never restarted.

**Privacy.** Frames are only accepted while the client reports the microphone on and not muted;
anything else is dropped and counted. Audio lives in memory for one utterance and is discarded after
transcription; nothing is written to disk. The audit log gets events (session, mic, wake, turn ids,
sizes), never audio or transcript text.
"""

from __future__ import annotations

import asyncio
import contextlib
import functools
import logging
import time
import uuid
from collections.abc import Awaitable, Callable
from concurrent.futures import Executor
from dataclasses import dataclass, field
from typing import Any, Literal

from vector.core import ChatCommand
from vector.voice.audio import FRAME_BYTES, FRAME_MS, SAMPLE_RATE
from vector.voice.endpoint import EndpointConfig, Endpointer
from vector.voice.ports import (
    SpeechRecognizer,
    SpeechSynthesizer,
    Transcript,
    VoiceActivityDetector,
    VoiceUnavailable,
)
from vector.voice.text import (
    SentenceStream,
    clean_for_speech,
    detect_script_language,
    split_sentences,
)
from vector.voice.wake import WakeSpotter

log = logging.getLogger(__name__)

State = Literal["idle", "awaiting_wake", "listening", "transcribing", "thinking", "speaking"]
SendEvent = Callable[[dict[str, Any]], Awaitable[None]]
SendAudio = Callable[[bytes], Awaitable[None]]
CoreHandle = Callable[[ChatCommand, Callable[[dict[str, Any]], Awaitable[None]]], Awaitable[Any]]
Audit = Callable[[str, str, dict[str, Any]], None]

_TERMINAL = {
    "chat.complete",
    "chat.incomplete",
    "chat.blocked",
    "chat.clarification",
    "chat.failed",
    "chat.cancelled",
}


@dataclass(frozen=True)
class SessionConfig:
    endpoint: EndpointConfig = field(default_factory=EndpointConfig)
    languages: tuple[str, ...] = ("ar", "en")
    speed: float = 1.05
    wake_mode: bool = False
    wake_window_s: float = 8.0  # after a bare wake phrase, how long to wait for the command
    barge_in: bool = True
    barge_in_ms: float = 320.0
    barge_in_threshold: float = 0.6
    partial_interval_s: float = 1.2  # 0 disables partial transcripts
    min_chars: int = 2


@dataclass
class SessionStats:
    frames_in: int = 0
    frames_dropped: int = 0
    utterances: int = 0
    discarded: int = 0
    wake_rejected: int = 0
    turns: int = 0
    barge_ins: int = 0
    sentences_spoken: int = 0
    audio_out_s: float = 0.0
    timings: list[dict[str, float]] = field(default_factory=list)


class VoiceSession:
    def __init__(
        self,
        *,
        vad: VoiceActivityDetector,
        recognizer: SpeechRecognizer,
        synthesizer: SpeechSynthesizer | None,
        core_handle: CoreHandle,
        send_event: SendEvent,
        send_audio: SendAudio,
        executor: Executor,
        config: SessionConfig | None = None,
        wake: WakeSpotter | None = None,
        audit: Audit | None = None,
        actor: str = "user:owner",
    ) -> None:
        self.cfg = config or SessionConfig()
        if self.cfg.wake_mode and wake is None:
            raise ValueError("wake mode needs a wake spotter")
        self.vad, self.stt, self.tts, self.wake = vad, recognizer, synthesizer, wake
        self._core = core_handle
        self._send_event, self._send_audio = send_event, send_audio
        self._exec = executor
        self._audit = audit or (lambda _a, _r, _d: None)
        self.actor = actor
        self.endpointer = Endpointer(self.cfg.endpoint)
        self.stats = SessionStats()
        self.state: State = "idle"
        self.mic_on = False
        self.muted = False
        self.wake_mode = self.cfg.wake_mode
        self.conversation_id: str | None = None
        self._wake_open_until = 0.0
        self._gen = 0  # bumped on every interruption: stale audio and events are dropped
        self._core_task: asyncio.Task[Any] | None = None
        self._speech_q: asyncio.Queue[tuple[int, tuple[str, str] | None]] = asyncio.Queue()
        self._tts_task: asyncio.Task[None] | None = None
        self._utt_tasks: set[asyncio.Task[None]] = set()
        self._partial_busy = False
        self._last_partial = 0.0
        self._barge_ms = 0.0
        self._client_playing = False
        self._speech_end_t = 0.0
        self._first_audio_pending = False
        self._turn_timing: dict[str, float] = {}
        self._reply_done = True

    # ---- lifecycle
    # -----------------------------------------------------------------------------------
    async def start(self) -> None:
        self._tts_task = asyncio.create_task(self._speaker())
        await self._set_state("idle")

    async def close(self) -> None:
        self.mic_on = False
        await self.interrupt("session_closed", notify=False)
        tasks = [t for t in [self._tts_task, *self._utt_tasks] if t is not None]
        for t in tasks:
            t.cancel()
        for t in tasks:
            with contextlib.suppress(BaseException):
                await t
        self.endpointer.reset()

    async def set_mic(self, on: bool, muted: bool = False) -> None:
        changed = (on, muted) != (self.mic_on, self.muted)
        self.mic_on, self.muted = on, muted
        if not on or muted:
            # an open utterance is discarded, never finished from stale audio
            self.endpointer.reset()
            self.vad.reset()
        if changed:
            self._audit("voice.mic", "ok", {"on": on, "muted": muted})
        if not on:
            await self.interrupt("mic_off", notify=False)
            await self._set_state("idle")
        elif self.state == "idle":
            await self._set_state("awaiting_wake" if self.wake_mode else "listening")

    async def set_wake_mode(self, enabled: bool) -> None:
        if enabled and self.wake is None:
            raise VoiceUnavailable("wake", "not_configured", "no wake phrases or spotter model")
        self.wake_mode = enabled
        self._audit("voice.wake_mode", "ok", {"enabled": enabled})
        if self.mic_on and self.state in ("listening", "awaiting_wake"):
            await self._set_state("awaiting_wake" if enabled else "listening")

    # ---- audio in
    # --------------------------------------------------------------------------------------
    async def on_frame(self, frame: bytes) -> None:
        self.stats.frames_in += 1
        if not self.mic_on or self.muted or len(frame) != FRAME_BYTES:
            self.stats.frames_dropped += 1
            return
        prob = self.vad.probability(frame)
        busy = self.state in ("thinking", "speaking") or self._client_playing
        if busy and self.cfg.barge_in and self.endpointer.in_speech:
            self._barge_ms = (
                self._barge_ms + FRAME_MS if prob >= self.cfg.barge_in_threshold else 0.0
            )
            if self._barge_ms >= self.cfg.barge_in_ms:
                self._barge_ms = 0.0
                self.stats.barge_ins += 1
                self._audit("voice.barge_in", "ok", {})
                await self.interrupt("barge_in")
                await self._set_state("listening")
        for ev in self.endpointer.push(frame, prob):
            if ev.kind == "start":
                self._barge_ms = 0.0
                await self._send_event({"type": "vad.start"})
            elif ev.kind == "discard":
                self.stats.discarded += 1
                await self._send_event({"type": "vad.discard", "speech_ms": round(ev.speech_ms)})
            else:
                self._speech_end_t = time.perf_counter()
                await self._send_event(
                    {"type": "vad.end", "speech_ms": round(ev.speech_ms), "forced": ev.forced}
                )
                self.stats.utterances += 1
                if busy and not self.cfg.barge_in:
                    continue  # barge-in disabled: speech over the reply is ignored
                task = asyncio.create_task(self._utterance(ev.audio, self._gen))
                self._utt_tasks.add(task)
                task.add_done_callback(self._utt_tasks.discard)
        await self._maybe_partial()

    async def _maybe_partial(self) -> None:
        iv = self.cfg.partial_interval_s
        if iv <= 0 or self._partial_busy or not self.endpointer.in_speech:
            return
        if self.wake_mode and self.state == "awaiting_wake":
            return  # nothing is shown before the wake phrase
        now = time.perf_counter()
        if self.endpointer.utterance_ms < 1000 * iv or now - self._last_partial < iv:
            return
        self._partial_busy, self._last_partial = True, now
        audio = self.endpointer.audio_so_far()

        async def run() -> None:
            try:
                # Partials run on the small wake model when there is one, so the final
                # transcript never waits behind a partial for the main recognizer.
                spotter = self.wake.recognizer if self.wake is not None else None
                tr = await self._transcribe(audio, fast=True, recognizer=spotter)
                if tr.text and self.endpointer.in_speech:
                    await self._send_event(
                        {"type": "stt.partial", "text": tr.text, "language": tr.language}
                    )
            except Exception:
                log.debug("partial transcript failed", exc_info=True)
            finally:
                self._partial_busy = False

        task = asyncio.create_task(run())
        self._utt_tasks.add(task)
        task.add_done_callback(self._utt_tasks.discard)

    async def _utterance(self, audio: bytes, gen: int) -> None:
        t_end = self._speech_end_t
        try:
            if (
                self.wake_mode
                and self.state == "awaiting_wake"
                and time.monotonic() > self._wake_open_until
            ):
                assert self.wake is not None
                match, heard = await self._run(self.wake.spot, audio)
                if match is None:
                    self.stats.wake_rejected += 1
                    return  # not addressed to V.E.C.T.O.R.: dropped, not shown, not logged
                self._audit("voice.wake", "ok", {"score": match.score})
                await self._send_event(
                    {"type": "wake.detected", "phrase": match.phrase, "score": match.score}
                )
                if not match.command.strip():
                    self._wake_open_until = time.monotonic() + self.cfg.wake_window_s
                    await self._set_state("listening")
                    return
                await self._set_state("transcribing")
                full = await self._transcribe(audio, fast=False)
                again = self.wake.phrases.match(full.text)
                text = again.command if again is not None else match.command
                transcript = full if again is not None else heard
            else:
                await self._set_state("transcribing")
                transcript = await self._transcribe(audio, fast=False)
                text = transcript.text
            self._wake_open_until = 0.0
            stt_s = time.perf_counter() - t_end
            await self._send_event(
                {
                    "type": "stt.final",
                    "text": text,
                    "language": transcript.language,
                    "language_probability": transcript.language_probability,
                    "duration_s": transcript.duration_s,
                    "decode_s": transcript.decode_s,
                    "model": transcript.model,
                }
            )
            if len(text.strip()) < self.cfg.min_chars:
                await self._back_to_listening()
                return
            self._turn_timing = {"speech_end_to_transcript_s": round(stt_s, 3)}
            await self.start_turn(text, transcript.language)
        except VoiceUnavailable as exc:
            await self._unavailable(exc)
            await self._back_to_listening()
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            log.exception("voice utterance failed")
            await self._send_event(
                {"type": "error", "code": "stt_failed", "detail": str(exc)[:200]}
            )
            await self._back_to_listening()
        finally:
            del audio  # the utterance audio is discarded here; it was never written anywhere

    # ---- Core turn
    # -------------------------------------------------------------------------------------
    async def start_turn(self, text: str, language: str) -> str:
        await self.interrupt("new_turn", notify=False)
        gen = self._gen
        request_id = "voice-" + uuid.uuid4().hex[:24]
        cmd = ChatCommand(request_id=request_id, content=text, conversation_id=self.conversation_id)
        stream = SentenceStream()
        lang_hint = language if language in self.cfg.languages else "en"
        self.stats.turns += 1
        self._first_audio_pending = True
        self._reply_done = False
        t0 = time.perf_counter()
        self._audit("voice.turn", "ok", {"request_id": request_id, "chars": len(text)})
        await self._set_state("thinking")

        async def emit(event: dict[str, Any]) -> None:
            if gen != self._gen:
                return
            cid = event.get("conversation_id")
            if isinstance(cid, str) and cid:
                self.conversation_id = cid
            kind = event.get("type")
            if kind == "chat.delta":
                if "core_first_token_s" not in self._turn_timing:
                    self._turn_timing["core_first_token_s"] = round(time.perf_counter() - t0, 3)
                for sentence in stream.feed(str(event.get("text", ""))):
                    self._queue(gen, sentence, lang_hint)
            elif kind in _TERMINAL:
                for sentence in stream.flush():
                    self._queue(gen, sentence, lang_hint)
                spoken = (
                    event.get("text") if kind in ("chat.clarification", "chat.blocked") else None
                )
                if isinstance(spoken, str) and spoken.strip():
                    self._queue(gen, spoken, lang_hint)
                self._speech_q.put_nowait((gen, None))
            await self._send_event({**event, "source": "voice"})

        async def run() -> None:
            try:
                await self._core(cmd, emit)
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                log.exception("core turn failed")
                await self._send_event(
                    {"type": "error", "code": "core_failed", "detail": str(exc)[:200]}
                )
                self._speech_q.put_nowait((gen, None))

        self._core_task = asyncio.create_task(run())
        return request_id

    def _queue(self, gen: int, text: str, lang_hint: str) -> None:
        # One queue item per sentence: the speaker synthesises an item completely before sending
        # it, so a paragraph queued whole would be heard only after all of it was synthesised.
        for sentence in split_sentences(clean_for_speech(text)):
            if sentence.strip():
                lang = detect_script_language(sentence, lang_hint)
                self._speech_q.put_nowait((gen, (lang, sentence)))

    async def speak(self, text: str, language: str | None = None) -> None:
        """Speak text that did not come from a voice turn (e.g. "read this reply aloud")."""
        await self.interrupt("speak_text", notify=False)
        gen = self._gen
        lang = language or detect_script_language(text)
        self._first_audio_pending = False
        self._reply_done = False
        self._queue(gen, text, lang)
        self._speech_q.put_nowait((gen, None))

    # ---- audio out
    # ---------------------------------------------------------------------------------------
    async def _speaker(self) -> None:
        started_gen = -1
        while True:
            gen, item = await self._speech_q.get()
            if gen != self._gen:
                continue
            if item is None:
                if started_gen == gen:
                    await self._send_event({"type": "tts.end"})
                    started_gen = -1
                self._reply_done = True  # Core's terminal event has been seen for this turn
                if not self._client_playing:
                    await self._back_to_listening()
                if self._turn_timing:
                    self.stats.timings.append(self._turn_timing)
                    self._turn_timing = {}
                continue
            if self.tts is None:
                await self._unavailable(VoiceUnavailable("tts", "not_configured", "no voice model"))
                continue
            lang, text = item
            try:
                chunks = await self._run(_synthesize_all, self.tts, text, lang, self.cfg.speed)
            except VoiceUnavailable as exc:
                await self._unavailable(exc)  # the reply stays text; no other voice is ever used
                continue
            except Exception as exc:
                log.exception("synthesis failed")
                await self._send_event(
                    {"type": "error", "code": "tts_failed", "detail": str(exc)[:200]}
                )
                continue
            if gen != self._gen:
                continue  # interrupted while synthesizing: discard
            if started_gen != gen:
                started_gen = gen
                info = self.tts.info
                await self._send_event(
                    {
                        "type": "tts.start",
                        "voice_id": info.voice_id,
                        "sample_rate": info.sample_rate,
                    }
                )
            await self._set_state("speaking")
            for chunk in chunks:
                if gen != self._gen:
                    break
                if self._first_audio_pending and self._speech_end_t:
                    self._first_audio_pending = False
                    self._turn_timing["speech_end_to_first_audio_s"] = round(
                        time.perf_counter() - self._speech_end_t, 3
                    )
                await self._send_event(
                    {
                        "type": "tts.chunk",
                        "seq": chunk.seq,
                        "text": chunk.text,
                        "language": chunk.language,
                        "sample_rate": chunk.sample_rate,
                        "duration_s": round(chunk.duration_s, 3),
                        "synth_s": chunk.synth_s,
                    }
                )
                await self._send_audio(chunk.pcm16)
                self.stats.sentences_spoken += 1
                self.stats.audio_out_s += chunk.duration_s

    async def on_playback(self, playing: bool) -> None:
        self._client_playing = playing
        if not playing and self.state == "speaking" and self._reply_done:
            await self._back_to_listening()

    # ---- control
    # -------------------------------------------------------------------------------------------
    async def interrupt(self, reason: str, *, notify: bool = True) -> bool:
        """Stop speaking and cancel the running turn. Returns True if anything was interrupted."""
        active = (
            (self._core_task is not None and not self._core_task.done())
            or self.state in ("thinking", "speaking")
            or self._client_playing
            or not self._speech_q.empty()
        )
        self._gen += 1
        while not self._speech_q.empty():
            self._speech_q.get_nowait()
        task, self._core_task = self._core_task, None
        if task is not None and not task.done():
            task.cancel()
            with contextlib.suppress(BaseException):
                await task
        if active and notify:
            await self._send_event({"type": "playback.stop", "reason": reason})
        self._client_playing = False if active else self._client_playing
        self._turn_timing = {}
        return active

    async def cancel_turn(self) -> None:
        await self.interrupt("cancelled")
        await self._back_to_listening()

    # ---- helpers
    # --------------------------------------------------------------------------------------------
    async def _back_to_listening(self) -> None:
        if not self.mic_on:
            await self._set_state("idle")
        elif self.wake_mode and time.monotonic() > self._wake_open_until:
            await self._set_state("awaiting_wake")
        else:
            await self._set_state("listening")

    async def _set_state(self, state: State) -> None:
        if state != self.state:
            self.state = state
            await self._send_event({"type": "voice.state", "state": state})

    async def _unavailable(self, exc: VoiceUnavailable) -> None:
        await self._send_event(
            {
                "type": "voice.unavailable",
                "component": exc.component,
                "cause": exc.cause,
                "detail": exc.detail[:300],
            }
        )

    async def _transcribe(
        self, audio: bytes, *, fast: bool, recognizer: SpeechRecognizer | None = None
    ) -> Transcript:
        call = functools.partial(
            (recognizer or self.stt).transcribe,
            audio,
            language=None,
            allowed_languages=self.cfg.languages,
            fast=fast,
        )
        result: Transcript = await self._run(call)
        return result

    async def _run(self, fn: Callable[..., Any], *args: Any) -> Any:
        return await asyncio.get_running_loop().run_in_executor(self._exec, fn, *args)

    def snapshot(self) -> dict[str, Any]:
        s = self.stats
        return {
            "state": self.state,
            "mic_on": self.mic_on,
            "muted": self.muted,
            "wake_mode": self.wake_mode,
            "conversation_id": self.conversation_id,
            "frames_in": s.frames_in,
            "frames_dropped": s.frames_dropped,
            "utterances": s.utterances,
            "discarded": s.discarded,
            "wake_rejected": s.wake_rejected,
            "turns": s.turns,
            "barge_ins": s.barge_ins,
            "sentences_spoken": s.sentences_spoken,
            "audio_out_s": round(s.audio_out_s, 2),
            "timings": s.timings[-10:],
            "sample_rate_in": SAMPLE_RATE,
        }


def _synthesize_all(tts: SpeechSynthesizer, text: str, language: str, speed: float) -> list[Any]:
    return list(tts.synthesize(text, language=language, speed=speed))


__all__ = ["SessionConfig", "SessionStats", "State", "Transcript", "VoiceSession"]
