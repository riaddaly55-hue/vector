"""Perception tools (Day 5, ADR-0026): ``perception.status``, ``perception.latest`` and
``perception.describe``.

The browser runs the detectors and sends structured observations (never pixels) to the API. This
service keeps them **in memory only**, per conversation, for a short time (``ttl_s``); a restart
forgets them. Nothing is written to disk unless the user explicitly asks to remember an observation
(the API turns that into a user-confirmed memory with :meth:`MemoryService.remember`).

Camera state here is what the client *reports* (consent, started, stopped ...). The browser's
indicator follows the capture tracks themselves; this side records the events for the Guardian
audit and refuses observations when consent was not given or perception is disabled.

All tools are read-only and need the R0 capability ``perception.observe``.
"""

from __future__ import annotations

import asyncio
import secrets
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, Literal

from pydantic import Field

from vector.perception import explain as EX
from vector.perception import spatial as SP
from vector.perception.observation import Observation
from vector.tools.base import Args, Handler, Out, Tool, ToolContext, define
from vector.tools.models import Limits, ToolError

CAPABILITY = "perception.observe"
STATUS, LATEST, DESCRIBE = "perception.status", "perception.latest", "perception.describe"
GLOBAL = "_global"
NOTE = (
    "Observations are produced in the user's browser from an explicitly started camera; frames "
    "never leave the browser. Positions are image positions (image_2d), not measurements."
)

EventType = Literal[
    "consent_granted",
    "consent_revoked",
    "camera_started",
    "camera_paused",
    "camera_resumed",
    "camera_stopped",
    "camera_error",
    "camera_disconnected",
    "gesture_mode_changed",
    "gesture_action",
    "ocr_run",
    "request_declined",
]
CAMERA_ON = {"camera_started", "camera_resumed"}
CAMERA_OFF = {"camera_stopped", "camera_error", "camera_disconnected", "consent_revoked"}


class PerceptionError(Exception):
    def __init__(self, code: str, message: str, status: int = 400) -> None:
        super().__init__(message)
        self.code, self.message, self.status = code, message, status


@dataclass
class Stored:
    observation: Observation
    received_at: float
    conversation_id: str
    request_id: str | None

    def age(self, now: float) -> float:
        return max(0.0, now - self.received_at)


@dataclass
class Pending:
    id: str
    kind: str
    language: str
    conversation_id: str
    future: asyncio.Future[Stored | None]
    reason: str = ""


@dataclass
class ClientState:
    consent: bool = False
    camera: Literal["off", "on", "paused"] = "off"
    gesture_mode: str = "off"
    last_event: str | None = None
    last_event_at: float | None = None
    error: str | None = None
    counts: dict[str, int] = field(default_factory=dict)


class PerceptionService:
    def __init__(
        self,
        *,
        enabled: bool = True,
        ttl_s: float = 600.0,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.enabled = enabled
        self.ttl_s = max(10.0, min(ttl_s, 3600.0))
        self._clock = clock
        self.state = ClientState()
        self._obs: dict[str, Stored] = {}
        self._pending: dict[str, Pending] = {}

    def now(self) -> float:
        return self._clock()

    # ---- client events -----------------------------------------------------------------------

    def record_event(self, kind: EventType, detail: dict[str, Any]) -> dict[str, Any]:
        """Apply a client-reported camera event; returns the state after it."""
        s = self.state
        if kind == "consent_granted":
            if not self.enabled:
                raise PerceptionError("disabled", "perception is disabled in settings", 403)
            s.consent = True
        elif kind == "consent_revoked":
            s.consent = False
        if kind in CAMERA_ON:
            if not s.consent:
                raise PerceptionError("no_consent", "camera consent was not recorded", 403)
            s.camera = "on"
        elif kind == "camera_paused":
            s.camera = "paused"
        elif kind in CAMERA_OFF:
            s.camera = "off"
            s.gesture_mode = "off"
        if kind == "gesture_mode_changed":
            mode = str(detail.get("mode", "off"))
            s.gesture_mode = mode if mode in ("off", "armed", "active") else "off"
        s.error = str(detail.get("reason"))[:120] if kind in ("camera_error",) else None
        s.last_event, s.last_event_at = kind, self._clock()
        s.counts[kind] = s.counts.get(kind, 0) + 1
        if kind == "consent_revoked":
            self.forget(None)
        return self.status()

    # ---- observations ------------------------------------------------------------------------

    def accept(self, obs: Observation, *, conversation_id: str | None) -> Stored:
        if not self.enabled:
            raise PerceptionError("disabled", "perception is disabled in settings", 403)
        if not self.state.consent:
            raise PerceptionError("no_consent", "camera consent was not recorded", 403)
        cid = conversation_id or GLOBAL
        st = Stored(obs, self._clock(), cid, obs.request_id)
        self._obs[cid] = st
        if cid != GLOBAL:
            self._obs[GLOBAL] = st
        p = self._pending.get(obs.request_id or "")
        if p is not None and not p.future.done():
            p.future.set_result(st)
        return st

    def latest(self, conversation_id: str | None) -> Stored | None:
        now = self._clock()
        for k, v in list(self._obs.items()):
            if v.age(now) > self.ttl_s:
                del self._obs[k]
        # one owner: an observation made outside a conversation (the workspace's "Observe"
        # button) is also the latest one for any conversation
        return self._obs.get(conversation_id or GLOBAL) or self._obs.get(GLOBAL)

    def forget(self, conversation_id: str | None) -> int:
        if conversation_id is None:
            n = len({id(v) for v in self._obs.values()})
            self._obs.clear()
            return n
        st = self._obs.pop(conversation_id, None)
        if st is not None and self._obs.get(GLOBAL) is st:
            del self._obs[GLOBAL]
        return 0 if st is None else 1

    # ---- requests from the Core --------------------------------------------------------------

    def open_request(self, kind: str, language: str, conversation_id: str) -> Pending:
        fut: asyncio.Future[Stored | None] = asyncio.get_running_loop().create_future()
        p = Pending("pr_" + secrets.token_hex(8), kind, language, conversation_id, fut)
        self._pending[p.id] = p
        return p

    def decline(self, request_id: str, reason: str) -> bool:
        p = self._pending.get(request_id)
        if p is None or p.future.done():
            return False
        p.reason = reason[:120] or "declined"
        p.future.set_result(None)
        return True

    async def wait(self, p: Pending, timeout_s: float) -> Stored | None:
        try:
            return await asyncio.wait_for(asyncio.shield(p.future), timeout=timeout_s)
        except TimeoutError:
            p.reason = p.reason or "timeout"
            return None
        finally:
            self._pending.pop(p.id, None)

    def status(self) -> dict[str, Any]:
        s = self.state
        g = self._obs.get(GLOBAL)
        return {
            "enabled": self.enabled,
            "consent": s.consent,
            "camera": s.camera,
            "camera_state_source": "reported by the client",
            "gesture_mode": s.gesture_mode,
            "last_event": s.last_event,
            "error": s.error,
            "processing": "local_browser",
            "stores_frames": False,
            "observation_ttl_s": self.ttl_s,
            "latest_age_s": None if g is None else round(g.age(self._clock()), 1),
            "pending_requests": len(self._pending),
            "spatial": SP.capabilities(),
        }


# ---- tools -------------------------------------------------------------------------------------


class StatusArgs(Args):
    pass


class LatestArgs(Args):
    conversation_id: str | None = Field(default=None, max_length=64)


class DescribeArgs(Args):
    conversation_id: str | None = Field(default=None, max_length=64)
    language: Literal["en", "ar"] = "en"


class PerceptionOut(Out):
    data: dict[str, Any]
    text: str = ""


def _svc(ctx: ToolContext) -> PerceptionService:
    svc: PerceptionService | None = ctx.perception
    if svc is None:
        raise ToolError("unavailable", "perception is not configured", status=503)
    return svc


def _health(ctx: ToolContext) -> tuple[str, list[str]]:
    svc: PerceptionService | None = ctx.perception
    if svc is None:
        return "unavailable", ["perception is not configured"]
    if not svc.enabled:
        return "unavailable", ["perception is disabled in settings"]
    return "available", []


def _require(svc: PerceptionService, cid: str | None) -> Stored:
    st = svc.latest(cid)
    if st is None:
        raise ToolError("not_found", "no recent camera observation", status=404)
    return st


async def _status(a: StatusArgs, ctx: ToolContext) -> PerceptionOut:
    st = _svc(ctx).status()
    return PerceptionOut(data=st, text=f"camera {st['camera']}, consent {st['consent']}")


async def _latest(a: LatestArgs, ctx: ToolContext) -> PerceptionOut:
    svc = _svc(ctx)
    st = _require(svc, a.conversation_id)
    scene = EX.scene(st.observation)
    scene["age_s"] = round(st.age(svc.now()), 1)
    return PerceptionOut(data=scene, text=EX.explain(st.observation)["summary"])


async def _describe(a: DescribeArgs, ctx: ToolContext) -> PerceptionOut:
    st = _require(_svc(ctx), a.conversation_id)
    ex = EX.explain(st.observation, a.language)
    return PerceptionOut(data=dict(ex), text=ex["summary"])


def _scopes(tool_id: str) -> Callable[[Any, ToolContext], list[tuple[str, str | None]]]:
    return lambda args, ctx: [(CAPABILITY, tool_id)]


def _sources(args: Any, out: Any) -> tuple[str, str, str | None, list[str]]:
    # recognised text comes from the camera: it is untrusted data and is inspected as such
    texts = [str(t.get("text", "")) for t in out.data.get("text", []) if isinstance(t, dict)]
    return ("tool", "perception:latest", None, [out.text, *texts])


def perception_tools() -> list[Tool]:
    defs: list[tuple[str, str, str, type[Args], Handler]] = [
        (
            STATUS,
            "Perception Status",
            "Camera consent and state as reported by the client, gesture mode, spatial levels "
            "this client can reach, and whether a recent observation exists.",
            StatusArgs,
            _status,
        ),
        (
            LATEST,
            "Perception Latest",
            "The latest structured camera observation (objects with scores and image positions, "
            "image-plane relations, hands, recognised text, models used).",
            LatestArgs,
            _latest,
        ),
        (
            DESCRIBE,
            "Perception Describe",
            "Explain the latest observation in English or Arabic, separating what was observed, "
            "what is inferred (with its assumption) and what is not established.",
            DescribeArgs,
            _describe,
        ),
    ]
    tools: list[Tool] = []
    for tid, name, desc, a_model, handler in defs:
        d = define(
            id=tid,
            name=name,
            description=desc,
            category="perception",
            input_model=a_model,
            output_model=PerceptionOut,
            capabilities=(CAPABILITY,),
            risk=0,
            side_effect="none",
            status="implemented",
            timeout_s=5.0,
            limits=Limits(max_input_bytes=2_000, max_output_bytes=200_000),
            idempotent=True,
            documentation=desc + " " + NOTE,
        )
        tools.append(Tool(d, a_model, PerceptionOut, handler, _scopes(tid), _sources, _health))
    return tools


__all__ = ["CAPABILITY", "PerceptionError", "PerceptionService", "perception_tools"]
