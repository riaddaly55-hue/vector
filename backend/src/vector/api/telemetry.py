"""Live telemetry into the HUD (Directive #4 capabilities 9 and 13; protocol in docs/telemetry.md).

``/api/v1/telemetry/ws`` (``vector.telemetry.v1``) is the viewer: the API token travels as a
subprotocol, never in the URL. It shows a simulated device behind a simulated link, or one device of
the owner. That device connects to ``/api/v1/telemetry/device`` (``vector.telemetry.device.v1``)
with a code made for this viewer: random, good once, for ten minutes, and for nothing else, so
no API token is ever put into a device. The device only sends: nothing goes back to it.

Guardian decides every session as ``telemetry.feed`` (R1). Readings stay in memory; the HUD can save
what it received."""

from __future__ import annotations

import asyncio
import contextlib
import heapq
import json
import logging
import secrets
import time
from collections import deque
from dataclasses import dataclass, field
from typing import Annotated, Any, Literal

from fastapi import FastAPI, WebSocket
from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, ValidationError
from starlette.websockets import WebSocketDisconnect, WebSocketState

from vector.api.auth import tokens_match
from vector.guardian.models import USER, ActionRequest, CapabilityRequest, Risk
from vector.telemetry.device import Bench, Head
from vector.telemetry.frames import (
    MOST,
    Channel,
    Decoder,
    FirmwareDecoder,
    Frame,
    TelemetryError,
    encode,
)
from vector.telemetry.link import Link, LinkSpec, Receiver

log = logging.getLogger(__name__)
VIEW = "vector.telemetry.v1"
DEVICE = "vector.telemetry.device.v1"
CAPABILITY = "telemetry.feed"
VIEWERS = 3
SESSION_S = 3600.0
CODE_S = 600.0
TICK_S = 0.04
#: bytes a second from a device, and in one message
RATE, CHUNK = 200_000, 65_536
ROWS = 1000
#: a viewer that does not read for this long is gone; refused devices: one audit entry each ...
SEND_S, AUDIT_S, WAITING = 5.0, 10.0, 20


class _Cmd(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


class Start(_Cmd):
    cmd: Literal["start"]
    device: Literal["bench", "head"] = "bench"
    rate_hz: float = Field(100, ge=5, le=200)
    link: LinkSpec = LinkSpec()


class SetLink(_Cmd):
    cmd: Literal["link"]
    link: LinkSpec


class Machine(_Cmd):
    cmd: Literal["machine"]
    target: float | None = Field(None, ge=0, le=4000)
    load: float | None = Field(None, ge=0, le=3)
    fault: Literal["none", "sensor", "bearing", "cooling"] | None = None


class Pair(_Cmd):
    cmd: Literal["pair"]


class Stop(_Cmd):
    cmd: Literal["stop"]


Command = TypeAdapter(
    Annotated[Start | SetLink | Machine | Pair | Stop, Field(discriminator="cmd")]
)


class ChannelSpec(_Cmd):
    name: str = Field(max_length=24)
    unit: str = Field("", max_length=10)
    low: float
    high: float


class Hello(_Cmd):
    """First message of a device: what its frames hold."""

    format: Literal["frames", "firmware"] = "frames"
    channels: list[ChannelSpec] = Field(default_factory=list, max_length=MOST)


def _refused(c: Any, summary: str) -> str | None:
    decision = c.guardian.authorize(
        USER,
        ActionRequest(
            tool="telemetry.session",
            capabilities=(CapabilityRequest(name=CAPABILITY, scope="session"),),
            risk=Risk.R1,
            summary=summary,
            sandboxed=False,
        ),
    )
    return None if decision.allowed else str(decision.reason)


@dataclass(eq=False)
class Session:
    """One viewer: where its frames come from and what it knows about them."""

    send: Any
    started: float = field(default_factory=time.monotonic)
    code: str = ""
    code_until: float = 0.0
    device: WebSocket | None = None
    decoder: Decoder | FirmwareDecoder | None = None
    rx: Receiver = field(default_factory=Receiver)
    rows: deque[list[Any]] = field(default_factory=lambda: deque(maxlen=ROWS))
    skipped: int = 0
    frames: int = 0
    began: float = 0.0
    # simulated
    sim: Bench | Head | None = None
    link: Link | None = None
    rate_hz: float = 100.0
    count: int = 0
    ways: list[tuple[float, int, bytes]] = field(default_factory=list)

    def reset(self, decoder: Decoder | FirmwareDecoder) -> None:
        self.decoder, self.rx, self.frames = decoder, Receiver(), 0
        self.rows.clear()
        self.ways.clear()
        self.sim = self.link = None
        self.count = self.skipped = 0
        self.began = time.monotonic()

    def now(self) -> float:
        return time.monotonic() - self.began

    def take(self, data: bytes, now: float) -> None:
        d = self.decoder
        if d is None:
            return
        got: list[Frame] = d.feed(data, now) if isinstance(d, FirmwareDecoder) else d.feed(data)
        for f in got:
            fresh, t = self.rx.take(f, now)
            self.frames += 1
            if len(self.rows) == ROWS:
                self.skipped += 1
            age = self.rx.older_than_best_s(t, now)
            vals = [None if v is None else float(f"{v:.5g}") for v in f.values]
            head = [round(t, 4), round(now, 4), round(age * 1000, 2), f.state, fresh]
            self.rows.append([*head, *vals])

    def advance(self) -> None:
        """Let the simulated device and its link catch up with the clock on the wall."""
        if self.sim is None or self.link is None:
            return
        now, dt = self.now(), 1 / self.rate_hz
        due = int(now * self.rate_hz)
        if due - self.count > self.rate_hz:  # the server slept: go on from here
            self.count = due
        while self.count < due:
            t = self.count * dt
            self.sim.step(dt)
            self.sim.t = t  # the clock of its frames, also after a pause
            vals, state = self.sim.read()
            data = encode(self.sim.chans, 1, self.count, round(t * 1e6), state, vals)
            got = self.link.send(t, data)
            if got:
                heapq.heappush(self.ways, (got[0], self.count, got[1]))
            self.count += 1
        while self.ways and self.ways[0][0] <= now:
            at, _, data = heapq.heappop(self.ways)
            self.take(data, at)

    def batch(self) -> dict[str, Any]:
        rows, skipped = list(self.rows), self.skipped
        self.rows.clear()
        self.skipped = 0
        now, rx, d = self.now(), self.rx, self.decoder
        out: dict[str, Any] = {
            "type": "data", "now": round(now, 4), "rows": rows, "skipped": skipped,
            "stale": rx.stale(now),
            "quiet_ms": None if rx.arrived is None else round((now - rx.arrived) * 1000, 1),
            "stats": {"got": rx.seen, "missing": rx.missing, "late": rx.late, "again": rx.again,
                      "damaged": d.damaged if d else 0, "outages": rx.outages,
                      "longest_ms": round(rx.longest_s * 1000, 1), "share": round(rx.share, 5),
                      "dropped": self.link.dropped if self.link else 0},
        }  # fmt: skip
        if isinstance(self.sim, Head):  # where the head really is, to draw the world
            t = now
            out["real"] = [round(self.sim.at(self.sim.YAW, t)[0], 3),
                           round(self.sim.at(self.sim.PITCH, t)[0], 3)]  # fmt: skip
        return out


def _sessions(app: FastAPI) -> set[Session]:
    got = getattr(app.state, "telemetry_sessions", None)
    if got is None:
        got = app.state.telemetry_sessions = set()
    out: set[Session] = got
    return out


def _supplied(ws: WebSocket, prefix: str) -> str | None:
    offered = ws.scope.get("subprotocols", [])
    return next((p[len(prefix) :] for p in offered if p.startswith(prefix)), None)


def _describe(chans: list[Channel], source: str) -> dict[str, Any]:
    return {
        "type": "channels", "source": source,
        "channels": [{"name": c.name, "unit": c.unit, "low": c.low, "high": c.high} for c in chans],
    }  # fmt: skip


async def _drop_device(s: Session, reason: str) -> None:
    s.code, dev, s.device = "", s.device, None
    if dev is not None and dev.client_state is WebSocketState.CONNECTED:
        with contextlib.suppress(Exception):
            await asyncio.wait_for(dev.close(code=1000, reason=reason), SEND_S)


async def view_socket(ws: WebSocket) -> None:
    c: Any = ws.app.state.ctx
    if VIEW not in ws.scope.get("subprotocols", []) or not tokens_match(
        _supplied(ws, "token."), c.token
    ):
        await ws.close(code=1008, reason="invalid token")
        return
    if not c.settings.tools_enabled:
        await ws.close(code=1008, reason="tools are disabled in this profile")
        return
    everyone = _sessions(ws.app)
    await ws.accept(subprotocol=VIEW)
    lock = asyncio.Lock()

    async def send(event: dict[str, Any]) -> None:
        if ws.client_state is not WebSocketState.CONNECTED:
            raise ConnectionError("socket closed")
        try:
            async with asyncio.timeout(SEND_S), lock:
                await ws.send_text(json.dumps(event, ensure_ascii=False))
        except TimeoutError as exc:
            raise ConnectionError("the viewer does not read") from exc

    why = _refused(c, "show live readings in the HUD, simulated or from one device of the owner")
    if why is None and len(everyone) >= VIEWERS:
        why = f"{VIEWERS} live feeds are open already; close one"
    if why:
        with contextlib.suppress(ConnectionError, WebSocketDisconnect):
            await send({"type": "error", "message": why})
        await ws.close(code=1013)
        return
    s = Session(send)
    everyone.add(s)
    c.guardian.audit.append("user:owner", "telemetry.open", "ok", {})
    pump = asyncio.create_task(_pump(s))
    reason = "client closed"
    try:
        await send({"type": "ready", "session_s": SESSION_S, "viewers": VIEWERS})
        reason = await _commands(ws, c, s, pump)
    except (WebSocketDisconnect, ConnectionError):
        pass
    finally:
        everyone.discard(s)
        if pump.done() and not pump.cancelled() and (broke := pump.exception()) is not None:
            log.error("the live feed broke", exc_info=broke)
            reason = f"broke: {type(broke).__name__}"
        pump.cancel()
        c.guardian.audit.append(
            "user:owner", "telemetry.close", "ok",
            {"reason": reason, "frames": s.frames, "seconds": round(time.monotonic() - s.started)},
        )  # fmt: skip
        await _drop_device(s, "the viewer closed")
        if ws.client_state is WebSocketState.CONNECTED:
            with contextlib.suppress(Exception):
                await asyncio.wait_for(ws.close(code=1000), SEND_S)


async def _pump(s: Session) -> None:
    while True:
        await asyncio.sleep(TICK_S)
        if s.decoder is None:
            continue
        s.advance()
        try:
            await s.send(s.batch())
        except (ConnectionError, RuntimeError, WebSocketDisconnect):
            return


async def _commands(ws: WebSocket, c: Any, s: Session, pump: asyncio.Task[None]) -> str:
    times: deque[float] = deque(maxlen=40)
    while True:
        left = s.started + SESSION_S - time.monotonic()
        if left <= 0:
            await s.send({"type": "error", "message": "closed after an hour; open it again"})
            return "time over"
        if pump.done():
            return "client closed"
        try:
            raw = await asyncio.wait_for(ws.receive_text(), timeout=min(5.0, left))
        except TimeoutError:
            continue
        except KeyError:  # a binary message
            await s.send({"type": "error", "message": "commands are JSON text"})
            continue
        t = time.monotonic()
        if len(raw) > 4000 or (len(times) == 40 and t - times[0] < 1):
            await s.send({"type": "error", "message": "too much at once"})
            await asyncio.sleep(0.2)
            continue
        times.append(t)
        try:
            cmd = Command.validate_json(raw)
        except ValidationError as exc:
            first = exc.errors(include_url=False, include_input=False, include_context=False)[0]
            at = ".".join(str(x) for x in first["loc"])
            await s.send({"type": "error", "message": f"{at}: {first['msg']}"})
            continue
        if isinstance(cmd, Start):
            await _drop_device(s, "the viewer chose a simulated device")
            sim = Bench() if cmd.device == "bench" else Head()
            s.reset(Decoder(sim.chans))
            s.sim, s.link, s.rate_hz = sim, Link(cmd.link), cmd.rate_hz
            await s.send(_describe(sim.chans, cmd.device))
        elif isinstance(cmd, SetLink):
            if s.link:
                s.link.change(cmd.link)
        elif isinstance(cmd, Machine):
            bench = s.sim.bench if isinstance(s.sim, Head) else s.sim
            if bench is not None:
                bench.target = bench.target if cmd.target is None else cmd.target
                bench.load = bench.load if cmd.load is None else cmd.load
                bench.fault = bench.fault if cmd.fault is None else cmd.fault
        elif isinstance(cmd, Pair):
            await _drop_device(s, "a new code was made")
            s.decoder = s.sim = s.link = None
            s.code, s.code_until = secrets.token_hex(16), time.monotonic() + CODE_S
            c.guardian.audit.append("user:owner", "telemetry.pair", "ok", {})
            await s.send({"type": "pair", "code": s.code, "seconds": CODE_S,
                          "path": str(ws.url.path).replace("/ws", "/device")})  # fmt: skip
        else:
            await _drop_device(s, "the viewer stopped")
            s.decoder = s.sim = s.link = None
            await s.send({"type": "stopped"})


@dataclass
class _Refusals:
    """Refused devices: anyone who reaches the port can cause them, so they are counted together."""

    told: float = -1e9
    since: int = 0
    waiting: int = 0


async def _refuse(ws: WebSocket, c: Any) -> None:
    r = getattr(ws.app.state, "telemetry_refusals", None)
    if r is None:
        r = ws.app.state.telemetry_refusals = _Refusals()
    r.since += 1
    if time.monotonic() - r.told >= AUDIT_S:
        c.guardian.audit.append(
            "device", "telemetry.device", "denied", {"reason": "code", "attempts": r.since}
        )
        r.told, r.since = time.monotonic(), 0
    if r.waiting < WAITING and any(x.code for x in _sessions(ws.app)):
        r.waiting += 1
        try:
            await asyncio.sleep(0.3)
        finally:
            r.waiting -= 1
    await ws.close(code=1008, reason="no such code")


async def device_socket(ws: WebSocket) -> None:
    c: Any = ws.app.state.ctx
    code, now = _supplied(ws, "code.") or "", time.monotonic()
    s = None
    if DEVICE in ws.scope.get("subprotocols", []) and len(code) >= 20:
        for x in list(_sessions(ws.app)):
            if x.code and now < x.code_until and secrets.compare_digest(
                x.code.encode(), code.encode("utf-8", "replace")
            ):  # fmt: skip
                s = x
    if s is None:
        await _refuse(ws, c)
        return
    s.code, s.device = "", ws  # good once
    await ws.accept(subprotocol=DEVICE)
    reason = "device closed"
    try:
        hello = Hello.model_validate_json(
            (await asyncio.wait_for(ws.receive_text(), timeout=10))[:8000]
        )
        made: Decoder | FirmwareDecoder
        if hello.format == "firmware":
            made = FirmwareDecoder()
        else:
            if not hello.channels:
                raise TelemetryError("name the channels")
            if len({x.name.casefold() for x in hello.channels}) < len(hello.channels):
                raise TelemetryError("two channels have the same name")
            made = Decoder([Channel(x.name, x.unit, x.low, x.high) for x in hello.channels])
        if s.device is not ws:
            return
        s.reset(made)
        c.guardian.audit.append("device", "telemetry.device", "ok",
                                {"channels": len(made.chans), "format": hello.format})  # fmt: skip
        await s.send(_describe(made.chans, "device"))
        room, last = float(RATE), time.monotonic()
        while s.device is ws:
            got = await ws.receive()
            if got["type"] == "websocket.disconnect":
                raise WebSocketDisconnect(got.get("code", 1000))
            data = got.get("bytes")
            if data is None:
                reason = "after the first message only frames are read, as bytes"
                break
            t = time.monotonic()
            room = min(float(RATE), room + (t - last) * RATE) - len(data)
            last = t
            if len(data) > CHUNK or room < 0:
                reason = f"more than {RATE // 1000} kB a second"
                break
            if s.device is ws:
                s.take(data, s.now())
    except (WebSocketDisconnect, ConnectionError):
        pass
    except TimeoutError:
        reason = "the device did not say what it sends"
    except (ValidationError, TelemetryError, KeyError) as exc:
        reason = "the first message must describe the channels as JSON" if not isinstance(
            exc, TelemetryError) else str(exc)  # fmt: skip
    finally:
        if s.device is ws:
            s.device = None
            with contextlib.suppress(Exception):
                await s.send({"type": "gone", "message": reason})
        if ws.client_state is WebSocketState.CONNECTED:
            with contextlib.suppress(Exception):
                await ws.close(code=1000, reason=reason[:100])
