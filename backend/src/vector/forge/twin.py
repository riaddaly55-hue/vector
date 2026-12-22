"""Digital-twin sessions (Directive #5 item E): a MuJoCo model stepped in a sandboxed worker.

``TwinManager`` owns at most ``max_sessions`` live sessions. Each ``TwinSession`` is one
``python -I -m vector.forge.twin_worker`` process (empty environment, its own process group,
a fresh temporary directory, the forge worker's isolation and resource limits) that the server
talks to over pipes, one JSON line per command and per event. The server never imports MuJoCo.

Limits per session: model size (``ModelSpec``: at most 40 bodies, 40 actuators), wall-clock
lifetime ``session_s``, idle time ``idle_s`` without a client command, memory and CPU of the
worker, command size and rate. Commands are validated here (``TwinCommand``) before they reach
the worker, which validates models again.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import os
import shutil
import signal
import sys
import tempfile
import time
import uuid
from collections.abc import Awaitable, Callable
from itertools import pairwise
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, model_validator

from vector.forge.multibody import (
    BenchmarkSpec,
    ModelSpec,
    double_pendulum_model,
    pendulum_model,
    slider_crank_model,
)

ENV = {
    "PATH": os.defpath,
    "LANG": "C.UTF-8",
    "PYTHONDONTWRITEBYTECODE": "1",
    "OPENBLAS_NUM_THREADS": "1",
    "OMP_NUM_THREADS": "1",
    "MKL_NUM_THREADS": "1",
}
MAX_EVENT_BYTES = 1_000_000
PRESETS = ("robot_arm", "double_pendulum", "pendulum", "slider_crank")
CmdId = Annotated[int, Field(ge=0, le=2**53)] | Annotated[str, Field(max_length=40)]
Name = Annotated[str, Field(min_length=1, max_length=48, pattern=r"^[A-Za-z0-9_\-]+$")]
Value = Annotated[float, Field(ge=-1e6, le=1e6, allow_inf_nan=False)]


class TwinLimits(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    max_sessions: int = Field(default=2, ge=1, le=8)
    session_s: float = Field(default=900.0, ge=10, le=3600)
    idle_s: float = Field(default=120.0, ge=5, le=3600)
    memory_mb: int = Field(default=1024, ge=256, le=4096)
    start_timeout_s: float = Field(default=30.0, gt=0, le=120)
    max_commands_per_s: int = Field(default=200, ge=10, le=2000)


class _C(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: CmdId | None = None


class LoadCmd(_C):
    cmd: Literal["load"]
    model: ModelSpec | None = None
    preset: Literal["robot_arm", "double_pendulum", "pendulum", "slider_crank"] | None = None
    params: dict[Name, float] = Field(default_factory=dict, max_length=16)

    @model_validator(mode="after")
    def _one(self) -> LoadCmd:
        if (self.model is None) == (self.preset is None):
            raise ValueError("give exactly one of 'model' or 'preset'")
        return self


class TargetCmd(_C):
    cmd: Literal["set_target"]
    joint: Name | None = None
    actuator: Name | None = None
    value: Value

    @model_validator(mode="after")
    def _one(self) -> TargetCmd:
        if (self.joint is None) == (self.actuator is None):
            raise ValueError("give exactly one of 'joint' or 'actuator'")
        return self


class FollowKey(BaseModel):
    model_config = ConfigDict(extra="forbid")
    t: Annotated[float, Field(ge=0, le=600)]
    targets: dict[Name, Value] = Field(max_length=40)


class FollowCmd(_C):
    """Joint targets over time, followed by the worker at the physics timestep. No keys: stop."""

    cmd: Literal["follow"]
    keys: list[FollowKey] = Field(max_length=200)

    @model_validator(mode="after")
    def _ordered(self) -> FollowCmd:
        if any(b.t <= a.t for a, b in pairwise(self.keys)):
            raise ValueError("key times must increase")
        return self


class GainsCmd(_C):
    cmd: Literal["set_gains"]
    joint: Name | None = None
    actuator: Name | None = None
    kp: Annotated[float, Field(ge=0, le=1e5)] | None = None
    kv: Annotated[float, Field(ge=0, le=1e4)] | None = None

    @model_validator(mode="after")
    def _one(self) -> GainsCmd:
        if (self.joint is None) == (self.actuator is None):
            raise ValueError("give exactly one of 'joint' or 'actuator'")
        return self


class StepCmd(_C):
    cmd: Literal["step"]
    n: Annotated[int, Field(ge=1, le=20_000)] = 1


class RunCmd(_C):
    cmd: Literal["run"]
    speed: Annotated[float, Field(ge=0.05, le=4.0)] = 1.0
    rate_hz: Annotated[float, Field(ge=30, le=100)] = 50.0


class SimpleCmd(_C):
    cmd: Literal["pause", "reset", "get_state"]


TwinCommand = TypeAdapter(
    Annotated[
        LoadCmd | TargetCmd | FollowCmd | GainsCmd | StepCmd | RunCmd | SimpleCmd,
        Field(discriminator="cmd"),
    ]
)


class TwinError(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


def preset_model(name: str, params: dict[str, float]) -> dict[str, Any]:
    """A textbook model with servos, ready for the twin (robot_arm is built by the forge)."""
    if name == "pendulum":
        length = float(params.get("length_m", 1.0))
        BenchmarkSpec(name="pendulum", length_m=length)  # validates the range
        m = pendulum_model(length, float(params.get("amplitude_deg", 30.0)))
        m["actuators"] = [
            {"name": "swing_motor", "joint": "swing", "kind": "motor", "ctrlrange": [-20, 20]}
        ]
        return m
    if name == "double_pendulum":
        # unactuated: run, pause, reset and watch the chaotic motion
        b = BenchmarkSpec(name="double_pendulum")
        return double_pendulum_model(*b.masses_kg, *b.lengths_m, 2.0, 1.0, dt=1e-3)
    if name == "slider_crank":
        b = BenchmarkSpec(name="slider_crank", rpm=float(params.get("rpm", 60.0)))
        omega = b.rpm * 2 * 3.141592653589793 / 60
        return slider_crank_model(b.crank_m, b.rod_m, omega, dt=5e-4)
    raise TwinError("invalid_input", f"no preset {name!r}")


Send = Callable[[dict[str, Any]], Awaitable[None]]


class TwinSession:
    def __init__(self, sid: str, limits: TwinLimits, python: str | None = None) -> None:
        self.id = sid
        self.limits = limits
        self.python = python or sys.executable
        self.proc: asyncio.subprocess.Process | None = None
        self.workdir = ""
        self.started = time.monotonic()
        self.last_command = self.started
        self.isolation: dict[str, Any] = {}
        self.engines: dict[str, Any] = {}
        self.commands = 0
        self.model_name: str | None = None
        self._window: list[float] = []

    async def start(self) -> None:
        self.workdir = tempfile.mkdtemp(prefix="vector-twin-")
        lim = self.limits
        self.proc = await asyncio.create_subprocess_exec(
            self.python,
            "-I",
            "-m",
            "vector.forge.twin_worker",
            "--memory-mb",
            str(lim.memory_mb),
            "--cpu-s",
            str(int(lim.session_s) + 60),
            "--session-s",
            str(lim.session_s),
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL,
            cwd=self.workdir,
            env={**ENV, "HOME": self.workdir, "TMPDIR": self.workdir},
            start_new_session=True,
            limit=MAX_EVENT_BYTES,
        )
        try:
            ready = await asyncio.wait_for(self.read(), timeout=lim.start_timeout_s)
        except (TimeoutError, TwinError) as exc:
            await self.close()
            raise TwinError("worker_failed", f"the twin worker did not start: {exc}") from exc
        if ready is None or ready.get("type") != "ready":
            await self.close()
            raise TwinError("worker_failed", "the twin worker did not start")
        self.isolation = dict(ready.get("isolation") or {})
        self.engines = dict(ready.get("engines") or {})

    async def read(self) -> dict[str, Any] | None:
        """The next event from the worker, or None when it has exited."""
        assert self.proc is not None and self.proc.stdout is not None
        try:
            line = await self.proc.stdout.readline()
        except (ValueError, asyncio.LimitOverrunError) as exc:
            raise TwinError("event_too_large", "a worker event exceeded the size limit") from exc
        if not line:
            return None
        try:
            event = json.loads(line)
        except ValueError as exc:
            raise TwinError("bad_event", "the worker sent an unreadable event") from exc
        return event if isinstance(event, dict) else None

    def rate_ok(self) -> bool:
        now = time.monotonic()
        self._window = [t for t in self._window if now - t < 1.0]
        if len(self._window) >= self.limits.max_commands_per_s:
            return False
        self._window.append(now)
        return True

    async def send(self, command: dict[str, Any]) -> None:
        if self.proc is None or self.proc.stdin is None or self.proc.returncode is not None:
            raise TwinError("closed", "the twin worker is not running")
        self.last_command = time.monotonic()
        self.commands += 1
        self.proc.stdin.write(json.dumps(command, separators=(",", ":")).encode() + b"\n")
        await self.proc.stdin.drain()

    def expired(self) -> str | None:
        now = time.monotonic()
        if now - self.started > self.limits.session_s:
            return "session time limit"
        if now - self.last_command > self.limits.idle_s:
            return "idle timeout"
        return None

    async def close(self) -> None:
        proc = self.proc
        if proc is not None and proc.returncode is None:
            with contextlib.suppress(Exception):
                assert proc.stdin is not None
                proc.stdin.write(b'{"cmd":"quit"}\n')
                await proc.stdin.drain()
            try:
                await asyncio.wait_for(proc.wait(), timeout=1.0)
            except TimeoutError:
                with contextlib.suppress(ProcessLookupError, PermissionError, OSError):
                    os.killpg(proc.pid, signal.SIGKILL)
                with contextlib.suppress(Exception):
                    await asyncio.wait_for(proc.wait(), timeout=2.0)
        if proc is not None:
            with contextlib.suppress(ProcessLookupError, PermissionError, OSError):
                os.killpg(proc.pid, signal.SIGKILL)  # anything left in the group
        if self.workdir:
            shutil.rmtree(self.workdir, ignore_errors=True)


class TwinManager:
    def __init__(self, limits: TwinLimits | None = None, python: str | None = None) -> None:
        self.limits = limits or TwinLimits()
        self.python = python
        self.sessions: dict[str, TwinSession] = {}
        self._lock = asyncio.Lock()

    async def open(self) -> TwinSession:
        async with self._lock:
            if len(self.sessions) >= self.limits.max_sessions:
                raise TwinError(
                    "too_many_sessions",
                    f"at most {self.limits.max_sessions} twin sessions run at once",
                )
            session = TwinSession(f"tw_{uuid.uuid4().hex[:12]}", self.limits, self.python)
            self.sessions[session.id] = session
        try:
            await session.start()
        except BaseException:
            self.sessions.pop(session.id, None)
            raise
        return session

    async def close(self, session: TwinSession) -> None:
        self.sessions.pop(session.id, None)
        await session.close()

    async def close_all(self) -> None:
        for s in list(self.sessions.values()):
            await self.close(s)
