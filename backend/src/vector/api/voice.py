"""Voice conversation over WebSocket, plus the voice status endpoint.

WebSocket ``/api/v1/voice`` (protocol ``vector.voice.v1``; API token as subprotocol ``token.<t>``,
checked with Host/Origin before accept, exactly like ``/api/v1/chat``).

Client -> server, JSON text frames:
  {"type": "session.start", "consent": {"microphone": true}, "wake_mode"?: bool}
  {"type": "mic.state", "on": bool, "muted"?: bool}
  {"type": "wake.mode", "enabled": bool}
  {"type": "speak.text", "text": "...", "language"?: "ar"|"en"}
  {"type": "ui.context", "model_open": bool, "studio"?: {...}, "conversation_id"?: "...",
   "showing"?: "<execution id of the result on the screen>"}
  {"type": "approval.decided", "approval_id": "...", "approve": bool}
  {"type": "ui.unable"}  (what is open cannot do the last ``ui.command``: VECTOR says so)
  {"type": "turn.cancel"} | {"type": "playback.state", "playing": bool}
  {"type": "session.stop"} | {"type": "ping"}
Client -> server, binary frames: PCM16 little-endian mono 16 kHz, whole 512-sample frames;
accepted only after ``session.start`` with consent and while the client reports the microphone
on and unmuted.

Server -> client, JSON: ``ready``, ``voice.state``, ``vad.start``, ``vad.end``, ``vad.discard``,
``stt.partial``, ``stt.final``, ``wake.detected``, Core's ``task.*``/``chat.*`` events (marked
``"source": "voice"``), ``tts.start``, ``tts.chunk`` (followed by its audio as one binary frame:
PCM16 mono at the chunk's sample rate), ``tts.end``, ``playback.stop``, ``voice.unavailable``,
``error``, ``pong``, ``session.stopped``; ``turn.started`` (request id and words of a spoken
request), ``ui.command`` (``vector.voice.commands``: what the interface is asked to do),
``approval.ask`` (with the one-time word to show, for low-risk steps) and ``approval.closed``.
All of them are documented in docs/interface-contract.md.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
from typing import Annotated, Any, Literal

from fastapi import APIRouter, WebSocket
from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, ValidationError
from starlette.websockets import WebSocketDisconnect, WebSocketState

from vector.api.auth import tokens_match
from vector.api.data import Ctx
from vector.api.voice_approvals import GuardianApprovals
from vector.core import StudioModel
from vector.kernel import persona
from vector.voice.audio import FRAME_BYTES
from vector.voice.ports import VoiceUnavailable
from vector.voice.session import ViewContext, VoiceSession
from vector.voice.wake import WakePhrases, WakeSpotter

log = logging.getLogger(__name__)

VOICE_PROTOCOL = "vector.voice.v1"
MAX_TEXT_FRAME = 16_000
MAX_AUDIO_FRAME = 64 * FRAME_BYTES  # ~2 s of audio per binary message at most
ACTOR = "user:owner"


class _Consent(BaseModel):
    model_config = ConfigDict(extra="forbid")
    microphone: bool


class _Start(BaseModel):
    model_config = ConfigDict(extra="forbid")
    type: Literal["session.start"]
    consent: _Consent
    wake_mode: bool = False


class _Mic(BaseModel):
    model_config = ConfigDict(extra="forbid")
    type: Literal["mic.state"]
    on: bool
    muted: bool = False


class _Wake(BaseModel):
    model_config = ConfigDict(extra="forbid")
    type: Literal["wake.mode"]
    enabled: bool


class _Speak(BaseModel):
    model_config = ConfigDict(extra="forbid")
    type: Literal["speak.text"]
    text: str = Field(min_length=1, max_length=4000)
    language: Literal["ar", "en"] | None = None


class _Simple(BaseModel):
    model_config = ConfigDict(extra="forbid")
    type: Literal["turn.cancel", "ui.unable", "session.stop", "ping"]


class _Playback(BaseModel):
    model_config = ConfigDict(extra="forbid")
    type: Literal["playback.state"]
    playing: bool


class _Context(BaseModel):
    """What the interface shows: commands about "it", and requests about the open model."""

    model_config = ConfigDict(extra="forbid")
    type: Literal["ui.context"]
    model_open: bool = False
    studio: StudioModel | None = None
    conversation_id: str | None = Field(default=None, max_length=64)
    showing: str | None = Field(default=None, max_length=64)


class _Decided(BaseModel):
    """A button of the approval card was pressed and Guardian has the decision."""

    model_config = ConfigDict(extra="forbid")
    type: Literal["approval.decided"]
    approval_id: str = Field(max_length=80)
    approve: bool


_Inbound = TypeAdapter(
    Annotated[
        _Start | _Mic | _Wake | _Speak | _Simple | _Playback | _Context | _Decided,
        Field(discriminator="type"),
    ]
)


async def voice_socket(ws: WebSocket) -> None:
    c: Any = ws.app.state.ctx
    offered = ws.scope.get("subprotocols", [])
    supplied = next((p[6:] for p in offered if p.startswith("token.")), None)
    if VOICE_PROTOCOL not in offered or not tokens_match(supplied, c.token):
        await ws.close(code=1008, reason="invalid token")
        return
    if not (c.settings.voice_enabled and c.settings.chat_enabled):
        c.guardian.audit.append(ACTOR, "voice.connect", "denied", {"reason": "disabled"})
        await ws.close(code=1008, reason="voice is disabled in this profile")
        return
    await ws.accept(subprotocol=VOICE_PROTOCOL)
    c.guardian.audit.append(ACTOR, "voice.connect", "ok", {})
    service = c.voice
    lock = asyncio.Lock()
    warm: asyncio.Task[None] | None = None
    session: VoiceSession | None = None

    def audit(action: str, result: str, detail: dict[str, Any]) -> None:
        c.guardian.audit.append(ACTOR, action, result, detail)

    def save_settings(settings: persona.OwnerSettings) -> None:
        persona.OwnerSettingsStore(c.db).save(settings)
        audit("owner.settings.update", "ok", {"by": "voice"})

    async def send(event: dict[str, Any]) -> None:
        if ws.client_state is not WebSocketState.CONNECTED:
            raise ConnectionError("socket closed")
        async with lock:
            await ws.send_text(json.dumps(event, ensure_ascii=False, default=str))

    async def send_audio(pcm: bytes) -> None:
        if ws.client_state is not WebSocketState.CONNECTED:
            raise ConnectionError("socket closed")
        async with lock:
            await ws.send_bytes(pcm)

    async def unavailable(exc: VoiceUnavailable) -> None:
        await send(
            {
                "type": "voice.unavailable",
                "component": exc.component,
                "cause": exc.cause,
                "detail": exc.detail[:300],
            }
        )

    async def start(msg: _Start) -> VoiceSession | None:
        if not msg.consent.microphone:
            audit("voice.session", "denied", {"reason": "no_consent"})
            await send({"type": "error", "code": "consent_required"})
            return None
        loop = asyncio.get_running_loop()
        await send({"type": "voice.loading"})
        try:
            vad = await loop.run_in_executor(service.executor, service.vad)
            stt = await loop.run_in_executor(service.executor, service.recognizer)
        except VoiceUnavailable as exc:
            audit("voice.session", "error", {"component": exc.component, "cause": exc.cause})
            await unavailable(exc)
            return None
        tts = None
        try:
            tts = await loop.run_in_executor(service.executor, service.synthesizer)
        except VoiceUnavailable as exc:
            await unavailable(exc)  # listening still works; replies stay text, no other voice
        wake = None
        try:
            wake_stt = await loop.run_in_executor(service.executor, service.wake_recognizer)
            wake = WakeSpotter(wake_stt, WakePhrases(service.config.wake_phrases))
        except (VoiceUnavailable, ValueError) as exc:
            if msg.wake_mode:
                cause = exc if isinstance(exc, VoiceUnavailable) else None
                await unavailable(cause or VoiceUnavailable("wake", "not_configured", str(exc)))
        s = VoiceSession(
            vad=vad,
            recognizer=stt,
            synthesizer=tts,
            core_handle=c.core.handle,
            send_event=send,
            send_audio=send_audio,
            executor=service.executor,
            config=service.session_config(wake_mode=msg.wake_mode and wake is not None),
            wake=wake,
            audit=audit,
            actor=ACTOR,
            approvals=GuardianApprovals(c),
            save_settings=save_settings,
            phrases=service.phrases,
        )
        await s.start()
        service.acquire()
        audit("voice.session", "ok", {"consent": True, "wake_mode": s.wake_mode})
        await send(
            {
                "type": "ready",
                "protocol": VOICE_PROTOCOL,
                "input": {"sample_rate": 16000, "frame_samples": FRAME_BYTES // 2},
                "voice": tts.info.voice_id if tts is not None else None,
                "output_sample_rate": tts.info.sample_rate if tts is not None else None,
                "wake_available": wake is not None,
                "wake_mode": s.wake_mode,
                "stt_model": stt.name,
                "privacy": {"stores_audio": False, "audio_leaves_device": False},
            }
        )
        return s

    try:
        while True:
            message = await ws.receive()
            if message.get("type") == "websocket.disconnect":
                break
            data = message.get("bytes")
            if data is not None:
                if session is None or len(data) > MAX_AUDIO_FRAME or len(data) % FRAME_BYTES:
                    if session is not None:
                        session.stats.frames_dropped += max(1, len(data) // FRAME_BYTES)
                    continue
                for i in range(0, len(data), FRAME_BYTES):
                    await session.on_frame(data[i : i + FRAME_BYTES])
                continue
            raw = message.get("text") or ""
            if len(raw) > MAX_TEXT_FRAME:
                await send({"type": "error", "code": "frame_too_large"})
                continue
            try:
                msg = _Inbound.validate_json(raw)
            except ValidationError as exc:
                detail = [{"loc": list(e["loc"]), "msg": e["msg"]} for e in exc.errors()[:5]]
                await send({"type": "error", "code": "invalid_message", "detail": detail})
                continue
            if isinstance(msg, _Simple) and msg.type == "ping":
                await send({"type": "pong"})
            elif isinstance(msg, _Start):
                if session is not None:
                    await send({"type": "error", "code": "already_started"})
                else:
                    session = await start(msg)
                    if session is not None:
                        warm = asyncio.create_task(session.warm_up())
            elif session is None:
                await send({"type": "error", "code": "not_started"})
            elif isinstance(msg, _Mic):
                await session.set_mic(msg.on, msg.muted)
            elif isinstance(msg, _Wake):
                try:
                    await session.set_wake_mode(msg.enabled)
                except VoiceUnavailable as exc:
                    await unavailable(exc)
            elif isinstance(msg, _Speak):
                await session.speak(msg.text, msg.language)
            elif isinstance(msg, _Context):
                session.view = ViewContext(
                    model_open=msg.model_open, studio=msg.studio, showing=msg.showing
                )
                if msg.conversation_id:
                    session.conversation_id = msg.conversation_id
            elif isinstance(msg, _Decided):
                await session.decided(msg.approval_id, msg.approve)
            elif isinstance(msg, _Playback):
                await session.on_playback(msg.playing)
            elif msg.type == "turn.cancel":
                await session.cancel_turn()
            elif msg.type == "ui.unable":
                await session.unable()
            elif msg.type == "session.stop":
                await session.close()
                audit("voice.session", "stopped", session.snapshot() | {"timings": None})
                service.release()
                session = None
                await send({"type": "session.stopped"})
    except (WebSocketDisconnect, ConnectionError):
        pass
    finally:
        if warm is not None:
            warm.cancel()
        if session is not None:
            with contextlib.suppress(BaseException):
                await session.close()
            audit("voice.session", "closed", {"turns": session.stats.turns})
            service.release()


def build_router(api_prefix: str, deps: list[Any]) -> APIRouter:
    router = APIRouter(prefix=f"{api_prefix}/voice", dependencies=deps)

    @router.get("/status")
    def status(c: Ctx) -> dict[str, Any]:
        """What is installed, pinned, present and loaded; the privacy contract. Loads nothing."""
        out: dict[str, Any] = c.voice.status()
        out["enabled"] = bool(out["enabled"] and c.settings.chat_enabled)
        return out

    return router
