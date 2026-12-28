"""One live voice conversation: microphone frames in, Core turns, the selected voice out.

    frames -> VAD -> endpointer -> (wake spotter) -> STT -> Core.handle(ChatCommand) -> sentence
    stream
           -> Supertonic M3 -> audio out

The session never reasons on its own. An utterance is one of three things: an answer to a spoken
approval question (``vector.voice.approvals``), a command to the interface
(``vector.voice.commands``, sent on as a ``ui.command`` event), or an ordinary ``ChatCommand`` for
the Core Intelligence Engine, with the same routing, Guardian checks, memory and audit as typed
chat.

**What is said aloud.** A short line at once, a line now and then during a long job, and the result
in one to three sentences (``vector.voice.spoken``; wording from ``vector.kernel.style``). The full
reply goes to the interface as the Core's own events.

**Barge-in.** While V.E.C.T.O.R. speaks, sustained speech (``barge_in_ms`` above
``barge_in_threshold``) that is not its own echo stops playback (``playback.stop``) and drops the
queued speech. Work that is still running goes on: "rotate it" during a long analysis does not end
the analysis. A new request does. The interrupting sentence is recorded from its first syllable.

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
import re
import time
import uuid
from collections.abc import Awaitable, Callable
from concurrent.futures import Executor
from dataclasses import dataclass, field
from typing import Any, Literal

from vector.core import ChatCommand, StudioModel
from vector.kernel import persona, style
from vector.kernel.persona import OwnerSettings
from vector.voice import commands, spoken
from vector.voice.approvals import ApprovalDesk, ApprovalPort, Ask
from vector.voice.audio import FRAME_BYTES, FRAME_MS, SAMPLE_RATE
from vector.voice.echo import ECHO, EchoGuard, same_words
from vector.voice.endpoint import EndpointConfig, Endpointer
from vector.voice.heard import to_request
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
    # transcription starts after this much silence, while the endpointer still waits for the
    # speaker to go on; if they do, that transcript is dropped (0 disables)
    early_ms: float = 352.0
    ack_delay_s: float = 0.35  # a reply that starts sooner needs no "on it"
    progress_s: tuple[float, ...] = (12.0, 25.0, 45.0, 60.0)  # pauses between progress lines
    vocabulary: dict[str, str] = field(default_factory=dict)


# events that mean tools are working: the reply is a report and is summed up when it is finished
_WORK = (
    "engine.",
    "plan.proposed",
    "plan.step",
    "plan.stage",
    "mission.",
    "reality.",
    "reasoning.",
)
_CANCEL = re.compile(
    r"^\W*(?:please\s+)?(?:cancel|stop|never ?mind|forget it|الغي|إلغي|الغيها|بلاش|سيبها|وقف|خلاص)"
    r"(?:\s+(?:it|that|this|ده|دي|الشغل|الحسابات|كده))?\W*$",
    re.IGNORECASE,
)


@dataclass
class ViewContext:
    """What the interface shows, told by the client (``ui.context``)."""

    model_open: bool = False
    studio: StudioModel | None = None
    showing: str | None = None  # the tool run whose result is on the screen


@dataclass
class _Turn:
    """One request while it is worked on."""

    lang: str
    started: float
    tool_work: bool = False
    text: list[str] = field(default_factory=list)
    said: int = 0  # sentences of the reply already queued
    steps: int = 0
    step: int = 0
    done: bool = False
    announced: bool = False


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
    commands: int = 0
    echoes: int = 0  # utterances recognized as VECTOR's own voice and dropped
    early_hits: int = 0  # transcripts that were ready before the pause had ended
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
        approvals: ApprovalPort | None = None,
        settings: Callable[[], OwnerSettings] = persona.current,
        save_settings: Callable[[OwnerSettings], None] = persona.set_current,
        phrases: dict[tuple[str, str], list[Any]] | None = None,
        speaker: style.Speaker | None = None,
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
        self._speech_gen = 0  # bumped when speech is dropped but the work goes on
        self._turn: _Turn | None = None
        self._pace_task: asyncio.Task[None] | None = None
        self._early: tuple[float, asyncio.Task[Transcript]] | None = None
        self._utt_near_speech = False  # the open utterance began while VECTOR was speaking
        self._utt_barged = False
        self._likeness: list[float] = []
        self._quiet_since = 0.0  # when playback ended
        self._echo = EchoGuard()
        self._recent: list[tuple[float, str]] = []  # what was said lately, for the echo check
        self._last_reply: tuple[str, str] | None = None
        self._command_lang = "en"  # language of the owner's last words
        self.view = ViewContext()
        self.desk = ApprovalDesk(approvals)
        self._settings, self._save_settings = settings, save_settings
        self._phrases = phrases if phrases is not None else {}
        self._words = speaker or style.Speaker()

    # ---- lifecycle
    # -----------------------------------------------------------------------------------
    async def start(self) -> None:
        self._tts_task = asyncio.create_task(self._speaker())
        await self._set_state("idle")

    async def warm_up(self) -> None:
        """Synthesise the first lines ahead of time, so an answer to a request starts at once."""
        if self.tts is None:
            return
        for lang in ("ar", "en"):
            if lang not in self.cfg.languages:
                continue
            for text in (*style.LINES["start"][lang], *style.LIGHT["start"][lang]):
                if (lang, text) not in self._phrases:
                    with contextlib.suppress(VoiceUnavailable):
                        self._phrases[(lang, text)] = await self._run(
                            _synthesize_all, self.tts, text, lang, self.cfg.speed
                        )

    async def close(self) -> None:
        self.mic_on = False
        await self.interrupt("session_closed", notify=False)
        early = [self._early[1]] if self._early is not None else []
        self._early = None
        tasks = [t for t in [self._tts_task, *early, *self._utt_tasks] if t is not None]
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
        now = time.monotonic()
        speaking = self.state == "speaking" or self._client_playing
        self._echo.heard(frame)
        if speaking and self.endpointer.in_speech:
            await self._maybe_barge(prob, now)
        for ev in self.endpointer.push(frame, prob):
            if ev.kind == "start":
                self._barge_ms = 0.0
                self._utt_near_speech = speaking or now - self._quiet_since < 0.7
                self._utt_barged = False
                self._likeness = []
                await self._send_event({"type": "vad.start"})
            elif ev.kind == "discard":
                self.stats.discarded += 1
                self._drop_early()
                await self._send_event({"type": "vad.discard", "speech_ms": round(ev.speech_ms)})
            else:
                self._speech_end_t = time.perf_counter() - ev.silence_ms / 1000
                await self._send_event(
                    {"type": "vad.end", "speech_ms": round(ev.speech_ms), "forced": ev.forced}
                )
                self.stats.utterances += 1
                early, self._early = self._early, None
                if early is not None and early[0] != ev.speech_ms:
                    early[1].cancel()
                    early = None
                overlapped = self._utt_near_speech and not self._utt_barged
                echoes = sorted(self._likeness)
                if overlapped and (
                    not self.cfg.barge_in or (echoes and echoes[len(echoes) // 2] >= ECHO)
                ):
                    self.stats.echoes += bool(self.cfg.barge_in)
                    if early is not None:
                        early[1].cancel()
                    continue  # its own voice, or speech over the reply with barge-in off
                task = asyncio.create_task(
                    self._utterance(ev.audio, early[1] if early else None, self._utt_near_speech)
                )
                self._utt_tasks.add(task)
                task.add_done_callback(self._utt_tasks.discard)
        self._maybe_early()
        await self._maybe_partial()

    async def _maybe_barge(self, prob: float, now: float) -> None:
        loud = prob >= self.cfg.barge_in_threshold
        if loud and (len(self._likeness) == 0 or self.stats.frames_in % 3 == 0):
            self._likeness.append(self._echo.likeness(now))
        own = bool(self._likeness) and self._likeness[-1] >= ECHO
        self._barge_ms = self._barge_ms + FRAME_MS if loud and not own else 0.0
        if self.cfg.barge_in and self._barge_ms >= self.cfg.barge_in_ms:
            self._barge_ms = 0.0
            self._utt_barged = True
            self.stats.barge_ins += 1
            self._audit("voice.barge_in", "ok", {})
            turn = self._turn
            if turn is not None and not turn.done and not turn.tool_work and turn.text:
                await self.interrupt("barge_in")  # a spoken answer: the rest is not wanted
                await self._set_state("listening")
            else:
                await self._hush("barge_in")
                await self._back_to_listening()

    def _drop_early(self) -> None:
        if self._early is not None:
            self._early[1].cancel()
            self._early = None

    def _maybe_early(self) -> None:
        """Start the transcription in the speaker's pause, before it is known to be the end."""
        ep = self.endpointer
        if self.cfg.early_ms <= 0 or not ep.in_speech:
            return
        if self.wake_mode and self.state == "awaiting_wake":
            return
        if self._early is not None and self._early[0] != ep.speech_ms:
            self._drop_early()  # they went on speaking
        if (
            self._early is None
            and ep.silence_ms >= self.cfg.early_ms
            and ep.speech_ms >= self.cfg.endpoint.min_utterance_ms
            and not (self._utt_near_speech and not self._utt_barged)
        ):
            task = asyncio.create_task(self._transcribe(ep.audio_so_far(), fast=False))
            task.add_done_callback(lambda t: t.cancelled() or t.exception())
            self._early = (ep.speech_ms, task)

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

    async def _utterance(
        self, audio: bytes, early: asyncio.Task[Transcript] | None, near_speech: bool
    ) -> None:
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
                if early is not None:
                    self.stats.early_hits += 1
                    transcript = await early
                else:
                    transcript = await self._transcribe(audio, fast=False)
                text = transcript.text
                if self.wake is not None and (named := self.wake.phrases.match(text)) is not None:
                    text = named.command  # "Vector, rotate it": the name is not part of it
                    if not text.strip():
                        await self._say_line("here", transcript.language)
                        return
            if near_speech and same_words(text, self._said_lately()):
                self.stats.echoes += 1
                await self._back_to_listening()
                return  # the loudspeaker, not a person: not shown, not acted on
            text = to_request(text)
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
            await self._understood(text, transcript.language, stt_s, near_speech)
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

    async def _understood(self, text: str, language: str, stt_s: float, near_speech: bool) -> None:
        """An approval answer, an interface command, or a request for the Core."""
        lang = language if language in self.cfg.languages else "en"
        if self.desk.open is not None:
            verdict = self.desk.answer(text, near_speech=near_speech)
            if verdict == "again":
                await self._say_line("ask_again", lang)
                return
            if verdict in ("yes", "no"):
                await self._decide(verdict == "yes", lang)
                return
            if verdict == "card":
                await self._close_ask("card")
        running = self._turn is not None and not self._turn.done
        if running and _CANCEL.match(text):
            await self.interrupt("cancelled")
            await self._send_event(commands.Command("speech.stop").event())
            await self._back_to_listening()
            return
        command = commands.parse(text)
        if command is not None:
            await self._command(command, lang)
            return
        if self.desk.open is not None:
            await self._close_ask("new_request")
        self._turn_timing = {"speech_end_to_transcript_s": round(stt_s, 3)}
        await self.start_turn(text, lang)

    async def _command(self, command: commands.Command, lang: str) -> None:
        self.stats.commands += 1
        self._audit("voice.command", "ok", {"command": command.name})
        name = command.name
        if name in commands.NEEDS_MODEL and not self.view.model_open:
            await self._say_line("nothing_open", lang)
            return
        if name == "speech.stop":
            await self._hush("stopped")
        elif name == "speech.repeat":
            if self._last_reply is None:
                await self._say_line("nothing_to_repeat", lang)
            else:
                await self._say(self._last_reply[1], self._last_reply[0])
            return
        await self._send_event(command.event())
        if name == "style.tune":
            tune = command.args["tune"]
            self._save_settings(style.tuned(self._settings(), tune))
            await self._say_line(tune, lang)
        elif name == "session.wake_mode":
            with contextlib.suppress(VoiceUnavailable):
                await self.set_wake_mode(bool(command.args["on"]))
            await self._say_line("here", lang)
        elif name == "session.sleep":
            await self._say_line("sleep", lang)
        elif name == "open" and self._settings().talk != "minimal":
            await self._say_line("open", lang)
        else:
            await self._back_to_listening()

    async def unable(self) -> None:
        """The interface could not do the last command (a still picture has no motion to play)."""
        await self._say_line("cannot", self._command_lang)

    # ---- approvals
    # -------------------------------------------------------------------------------------
    async def _ask(self, event: dict[str, Any], lang: str) -> None:
        """A step waits for the owner: ask aloud for a low risk, or point to the card."""
        error = event.get("error") if isinstance(event.get("error"), dict) else {}
        assert isinstance(error, dict)
        ask = self.desk.begin(error, lang)
        if ask is None:
            await self._say_line("ask_high", lang, what=_the_step(lang))
            return
        await self._send_event(ask.event())
        await self._say_line("ask_low" if ask.by_voice else "ask_high", lang, what=ask.what)

    async def _close_ask(self, why: str) -> None:
        ask = self.desk.close()
        if ask is not None:
            await self._send_event(
                {"type": "approval.closed", "approval_id": ask.approval_id, "why": why}
            )

    async def _decide(self, approve: bool, lang: str) -> None:
        ask = self.desk.close()
        if ask is None:
            return
        self._audit("voice.approval", "approved" if approve else "denied", {"tool": ask.tool})
        ok = await self.desk.decide(ask, approve)
        await self._send_event(
            {
                "type": "approval.closed",
                "approval_id": ask.approval_id,
                "why": "gone" if not ok else "approved" if approve else "denied",
            }
        )
        await self._say_line(
            "approval_gone" if not ok else "approved" if approve else "denied", lang
        )
        if ok and approve:
            await self._carry_on(ask, lang)

    async def decided(self, approval_id: str, approve: bool) -> None:
        """The owner pressed a button of the card (Guardian has the decision already). The step
        runs only if its grant is really there: Guardian checks it again."""
        ask = self.desk.take(approval_id)
        if ask is None:
            return
        await self._send_event(
            {
                "type": "approval.closed",
                "approval_id": approval_id,
                "why": "approved" if approve else "denied",
            }
        )
        lang = self._command_lang
        await self._say_line("approved" if approve else "denied", lang)
        if approve:
            await self._carry_on(ask, lang)

    async def _carry_on(self, ask: Ask, lang: str) -> None:
        """Run what was approved and say its result like that of any request."""
        gen = self._gen
        turn = self._turn = _Turn(lang, time.perf_counter(), tool_work=True)
        self._reply_done = False

        async def run() -> None:
            event = await self.desk.run(ask)
            if gen == self._gen:
                turn.text.append(str(event.get("text") or ""))
                await self._finish(turn, event)
                await self._send_event({**event, "source": "voice"})

        self._core_task = asyncio.create_task(run())
        self._pace(turn, gen)

    # ---- Core turn
    # -------------------------------------------------------------------------------------
    async def start_turn(self, text: str, language: str) -> str:
        timing = self._turn_timing
        await self.interrupt("new_turn", notify=False)
        self._turn_timing = timing
        gen = self._gen
        request_id = "voice-" + uuid.uuid4().hex[:24]
        cmd = ChatCommand(
            request_id=request_id,
            content=text,
            conversation_id=self.conversation_id,
            studio=self.view.studio,
            showing=self.view.showing,
            spoken=True,
        )
        stream = SentenceStream()
        lang = language if language in self.cfg.languages else "en"
        turn = self._turn = _Turn(lang, time.perf_counter())
        self.stats.turns += 1
        self._first_audio_pending = True
        self._reply_done = False
        self._audit("voice.turn", "ok", {"request_id": request_id, "chars": len(text)})
        await self._set_state("thinking")

        async def emit(event: dict[str, Any]) -> None:
            if gen != self._gen:
                return
            cid = event.get("conversation_id")
            if isinstance(cid, str) and cid:
                self.conversation_id = cid
            kind = str(event.get("type"))
            if kind.startswith(_WORK):
                turn.tool_work = True
                _count_steps(turn, event)
            if kind == "chat.delta":
                if "core_first_token_s" not in self._turn_timing:
                    self._turn_timing["core_first_token_s"] = round(
                        time.perf_counter() - turn.started, 3
                    )
                turn.text.append(str(event.get("text", "")))
                if not turn.tool_work:
                    for sentence in stream.feed(turn.text[-1]):
                        self._reply_sentence(turn, sentence)
            elif kind in _TERMINAL:
                if not turn.tool_work:
                    for sentence in stream.flush():
                        self._reply_sentence(turn, sentence)
                await self._finish(turn, event)
            await self._send_event({**event, "source": "voice", "request_id": request_id})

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
                if not turn.done:
                    await self._finish(turn, {"type": "chat.failed", "error": {}})

        await self._send_event({"type": "turn.started", "request_id": request_id, "text": text})
        self._core_task = asyncio.create_task(run())
        self._pace(turn, gen, greeting=len(text.split()) <= 2)
        return request_id

    @property
    def _limit(self) -> int:
        """Sentences of a reply that are said ("talk less" and "talk more" change it)."""
        return {"minimal": 1, "short": 3, "full": 6}[self._settings().talk]

    def _reply_sentence(self, turn: _Turn, sentence: str) -> None:
        if turn.said >= self._limit:
            return  # the rest is on the screen
        said = spoken.sentence(sentence, turn.lang)
        if said:
            turn.said += 1
            self._queue(self._speech_gen, said, turn.lang)
            self._remember_reply(turn, said, first=turn.said == 1)

    def _remember_reply(self, turn: _Turn, said: str, *, first: bool) -> None:
        before = "" if first or self._last_reply is None else self._last_reply[1] + " "
        self._last_reply = (turn.lang, before + said)

    async def _finish(self, turn: _Turn, event: dict[str, Any]) -> None:
        """The Core is done with the request: say how it ended."""
        turn.done = True
        if self._pace_task is not None:
            self._pace_task.cancel()
            self._pace_task = None
        self._turn_timing["speech_end_to_result_s"] = round(
            time.perf_counter() - (self._speech_end_t or turn.started), 3
        )
        kind, lang, cfg = str(event.get("type")), turn.lang, self._settings()
        raw = event.get("error")
        error: dict[str, Any] = raw if isinstance(raw, dict) else {}
        full = "".join(turn.text)
        parts: list[str] = []
        if kind == "chat.blocked" and str(error.get("cause")) == "awaiting_approval":
            await self._ask(event, lang)
        elif kind in ("chat.failed", "chat.blocked"):
            message = str(event.get("text") or error.get("message") or full)
            why = spoken.reason(message, lang)
            parts.append(self._words.line("failed", lang, cfg, why=why).strip())
        elif kind == "chat.clarification":
            parts.append(spoken.summary(str(event.get("text") or full), lang, sentences=2))
        elif kind != "chat.cancelled" and turn.said == 0:
            result = spoken.summary(full, lang, sentences=self._limit)
            if spoken.failed_check(full):  # first and plainly
                parts.append(self._words.line("unverified", lang, cfg))
            parts.append(result or self._words.line("done_screen", lang, cfg))
        text = " ".join(p for p in parts if p)
        if text:
            self._queue(self._speech_gen, text, lang)
            self._remember_reply(turn, text, first=True)
        self._speech_q.put_nowait((self._speech_gen, None))

    def _pace(self, turn: _Turn, gen: int, *, greeting: bool = False) -> None:
        """A word at once, then a line now and then while the work takes long."""

        async def run() -> None:
            quiet = self._settings().talk == "minimal"
            if not greeting:
                await asyncio.sleep(self.cfg.ack_delay_s)
                if not turn.done and turn.said == 0 and not (quiet and not turn.tool_work):
                    line = self._words.line("start", turn.lang, self._settings())
                    self._queue(self._speech_gen, line, turn.lang, keep=True)
            pauses = self.cfg.progress_s
            k = 0
            while pauses:
                await asyncio.sleep(pauses[min(k, len(pauses) - 1)])
                k += 1
                if turn.done or gen != self._gen:
                    return
                if turn.said or self._client_playing or not self._speech_q.empty():
                    continue
                if quiet and k % 2:
                    continue
                moment, values = "progress", {}
                if turn.steps > 1 and turn.step and not turn.announced:
                    moment, values = "progress_step", {"k": turn.step, "n": turn.steps}
                turn.announced = moment == "progress_step"
                line = self._words.line(moment, turn.lang, self._settings(), **values)
                self._queue(self._speech_gen, line, turn.lang)

        if self._pace_task is not None:
            self._pace_task.cancel()
        self._pace_task = asyncio.create_task(run())

    async def _say_line(self, moment: str, lang: str, **values: object) -> None:
        await self._say(self._words.line(moment, lang, self._settings(), **values), lang)

    async def _say(self, text: str, lang: str) -> None:
        """Say something outside a reply; the work that is running goes on."""
        await self._hush("speak")
        self._queue(self._speech_gen, text, lang)
        if self._turn is None or self._turn.done:
            self._speech_q.put_nowait((self._speech_gen, None))

    def _said_lately(self) -> list[str]:
        now = time.monotonic()
        self._recent = [(t, s) for t, s in self._recent if now - t < 40]
        return [s for _, s in self._recent]

    def _queue(self, gen: int, text: str, lang_hint: str, *, keep: bool = False) -> None:
        if keep and (lang_hint, text) in self._phrases:
            self._speech_q.put_nowait((gen, (lang_hint, text)))
            return
        # One queue item per sentence: the speaker synthesises an item completely before sending
        # it, so a paragraph queued whole would be heard only after all of it was synthesised.
        for sentence in split_sentences(clean_for_speech(text)):
            if sentence.strip():
                lang = detect_script_language(sentence, lang_hint)
                self._speech_q.put_nowait((gen, (lang, sentence)))

    async def speak(self, text: str, language: str | None = None) -> None:
        """Speak text that did not come from a voice turn (e.g. "read this reply aloud")."""
        await self.interrupt("speak_text", notify=False)
        gen = self._speech_gen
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
            if gen != self._speech_gen:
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
                chunks = self._phrases.get(item) or await self._run(
                    _synthesize_all, self.tts, text, lang, self.cfg.speed
                )
            except VoiceUnavailable as exc:
                await self._unavailable(exc)  # the reply stays text; no other voice is ever used
                continue
            except Exception as exc:
                log.exception("synthesis failed")
                await self._send_event(
                    {"type": "error", "code": "tts_failed", "detail": str(exc)[:200]}
                )
                continue
            if gen != self._speech_gen:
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
            self._recent.append((time.monotonic(), text))
            for chunk in chunks:
                if gen != self._speech_gen:
                    break
                self._echo.sent(chunk.pcm16, chunk.sample_rate)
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
        if playing:
            self._echo.playing(time.monotonic())
        else:
            self._quiet_since = time.monotonic()
            self._echo.reset()
            if self.state == "speaking" and not self._reply_done:
                await self._set_state("thinking")  # between "on it" and the result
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
        self._speech_gen += 1
        while not self._speech_q.empty():
            self._speech_q.get_nowait()
        if self._pace_task is not None:
            self._pace_task.cancel()
            self._pace_task = None
        task, self._core_task = self._core_task, None
        if self._turn is not None:
            self._turn.done = True
        if task is not None and not task.done():
            task.cancel()
            with contextlib.suppress(BaseException):
                await task
        if active and notify:
            await self._send_event({"type": "playback.stop", "reason": reason})
        self._client_playing = False if active else self._client_playing
        self._echo.reset()
        self._turn_timing = {}
        return active

    async def _hush(self, reason: str) -> None:
        """Stop speaking; what is being worked on goes on."""
        talking = self.state == "speaking" or self._client_playing or not self._speech_q.empty()
        ended = self._turn is None or self._turn.done
        self._speech_gen += 1
        while not self._speech_q.empty():
            self._speech_q.get_nowait()
        if talking:
            await self._send_event({"type": "playback.stop", "reason": reason})
            self._client_playing = False
            self._quiet_since = time.monotonic()
            self._echo.reset()
        if ended:
            self._reply_done = True

    async def cancel_turn(self) -> None:
        await self.interrupt("cancelled")
        await self._back_to_listening()

    # ---- helpers
    # --------------------------------------------------------------------------------------------
    async def _back_to_listening(self) -> None:
        if not self.mic_on:
            await self._set_state("idle")
        elif self._turn is not None and not self._turn.done:
            await self._set_state("thinking")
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
            vocabulary=self.cfg.vocabulary if recognizer is None else None,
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
            "commands": s.commands,
            "echoes": s.echoes,
            "early_hits": s.early_hits,
            "audio_out_s": round(s.audio_out_s, 2),
            "timings": s.timings[-10:],
            "sample_rate_in": SAMPLE_RATE,
        }


def _count_steps(turn: _Turn, event: dict[str, Any]) -> None:
    if event.get("type") == "plan.proposed":
        plan = event.get("plan")
        steps = plan.get("steps") if isinstance(plan, dict) else None
        turn.steps = len(steps) if isinstance(steps, list) else 0
    elif event.get("type") == "plan.step" and event.get("state") == "run":
        turn.step += 1
        turn.steps = max(turn.steps, turn.step)


def _the_step(lang: str) -> str:
    return "الخطوة دي" if lang == "ar" else "this step"


def _synthesize_all(tts: SpeechSynthesizer, text: str, language: str, speed: float) -> list[Any]:
    return list(tts.synthesize(text, language=language, speed=speed))


__all__ = ["SessionConfig", "SessionStats", "State", "Transcript", "VoiceSession"]
