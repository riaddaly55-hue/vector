"""The digital-twin worker: one long-lived, isolated MuJoCo process per twin session.

    python -I -m vector.forge.twin_worker --memory-mb 1024 --cpu-s 960 --session-s 900

stdin carries one JSON command per line, stdout one JSON event per line. The parent
(``vector.forge.twin``) validates every command before it is written here, and this process
validates it again. Before reading a command the worker applies the forge worker's isolation
(``vector.forge.worker.isolate`` and ``arm``): an empty network namespace where the OS allows
it, address-space / CPU / file-size limits, and the audit-hook tripwire (no sockets, no
processes, writes only in its temporary directory). Models arrive as a ``ModelSpec`` and are
compiled from ``build_mjcf``; no MJCF or code comes from a client.

Commands (``id`` is echoed in ``ack``):

* ``load``       {"model": ModelSpec}           compile and reset; replies ``loaded``
* ``set_target`` {"joint" | "actuator", "value"} target of a position servo (deg or m), speed of
                                                 a velocity servo (deg/s or m/s), or the
                                                 torque / force of a motor (N·m or N)
* ``follow``     {"keys": [{"t", "targets": {joint: value}}]}   joint targets over simulated time,
                                                 eased between keys and applied at every physics
                                                 step; empty keys or a ``set_target`` stop it
* ``set_gains``  {"joint" | "actuator", "kp"?, "kv"?}
* ``step``       {"n"}                          advance n physics steps (while paused)
* ``run``        {"speed"?, "rate_hz"?}          real time × speed, telemetry at rate_hz
* ``pause`` / ``reset`` / ``get_state`` / ``quit``

Events: ``ready`` (isolation report), ``loaded``, ``telemetry`` (t, q, qd, tau, tau_max, ctrl,
pose, running, follow_s, ack, seq, lag), ``error`` (id, code, message), ``bye``.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import select
import sys
import time
from bisect import bisect_right
from typing import Any

MAX_LINE = 2_000_000
MAX_STEPS_PER_TICK = 20_000


def _emit(event: dict[str, Any]) -> None:
    try:
        line = json.dumps(event, separators=(",", ":"), allow_nan=False)
    except ValueError:
        line = json.dumps(
            {
                "type": "error",
                "id": event.get("ack"),
                "code": "non_finite",
                "message": "the simulation state is not finite (diverged); reset or reload",
            }
        )
    sys.stdout.write(line + "\n")
    sys.stdout.flush()


class TwinState:
    def __init__(self) -> None:
        self.sim: Any = None
        self.running = False
        self.speed = 1.0
        self.rate_hz = 50.0
        self.wall0 = 0.0
        self.sim0 = 0.0
        self.seq = 0
        self.lag = False
        self.keys: list[tuple[float, dict[str, float]]] = []
        self.follow0 = 0.0
        self.tau_max: list[float] | None = None  # largest |torque| since the last frame

    # ---- helpers --------------------------------------------------------------------------
    def _actuator(self, cmd: dict[str, Any]) -> Any:
        spec = self.sim.spec
        if "actuator" in cmd and cmd["actuator"] is not None:
            for a in spec.actuators:
                if a.name == cmd["actuator"]:
                    return a
            raise LookupError(f"no actuator {str(cmd['actuator'])[:48]!r}")
        joint = cmd.get("joint")
        for a in spec.actuators:
            if a.joint == joint:
                return a
        raise LookupError(f"no actuator on joint {str(joint)[:48]!r}")

    def telemetry(self, ack: list[Any]) -> dict[str, Any]:
        sim = self.sim
        names = [j.name for j in sim.joints]
        self.seq += 1
        tau = [round(sim.joint_force(n), 6) for n in names]
        peak, self.tau_max = self.tau_max, None
        return {
            "type": "telemetry",
            "seq": self.seq,
            "t": round(float(sim.d.time), 6),
            "q": [round(sim.q(n), 6) for n in names],
            "qd": [round(sim.qd(n), 6) for n in names],
            "tau": tau,
            "tau_max": [round(x, 6) for x in peak] if peak else [abs(x) for x in tau],
            "ctrl": [round(float(c), 6) for c in sim.d.ctrl],
            "pose": sim.frame(),
            "running": self.running,
            "follow_s": round(float(sim.d.time) - self.follow0, 4) if self.keys else None,
            "lag": self.lag,
            "ack": ack,
        }

    # ---- commands -------------------------------------------------------------------------
    def handle(self, cmd: dict[str, Any]) -> dict[str, Any] | None:
        """Apply one command; return an event to send now (None: send telemetry with ack)."""
        from vector.forge.multibody import ModelSpec
        from vector.forge.ops.multibody import Sim

        kind = cmd.get("cmd")
        if kind == "load":
            spec = ModelSpec.model_validate(cmd.get("model"))
            self.sim = Sim(spec)
            self.keys, self.tau_max = [], None
            self.running = False
            self.seq = 0
            sim = self.sim
            joints = []
            for j in sim.joints:
                joints.append(
                    {
                        "name": j.name,
                        "type": j.type,
                        "unit": "deg" if j.type == "hinge" else "m",
                        "range": list(j.range) if j.range else None,
                        "initial": spec.initial.get(j.name, 0.0),
                    }
                )
            return {
                "type": "loaded",
                "id": cmd.get("id"),
                "model": spec.name,
                "joints": joints,
                "actuators": [
                    {
                        "name": a.name,
                        "joint": a.joint,
                        "kind": a.kind,
                        "kp": a.kp,
                        "kv": a.kv,
                        "ctrlrange": list(a.ctrlrange) if a.ctrlrange else None,
                    }
                    for a in spec.actuators
                ],
                "geoms": sim.geoms(),
                "timestep": spec.timestep,
                "dof": int(sim.m.nv),
                "mass_kg": float(sim.m.body_subtreemass[0]),
            }
        if self.sim is None:
            raise LookupError("no model loaded (send load first)")
        sim = self.sim
        if kind == "set_target":
            a = self._actuator(cmd)
            value = float(cmd["value"])
            if a.ctrlrange is not None:
                value = min(max(value, a.ctrlrange[0]), a.ctrlrange[1])
            sim.set_ctrl({a.name: value})
            self.keys = []
        elif kind == "follow":
            keys = []
            for key in cmd.get("keys") or []:
                row = {}
                for joint, value in key["targets"].items():
                    a = self._actuator({"joint": joint})
                    v = float(value)
                    if a.ctrlrange is not None:
                        v = min(max(v, a.ctrlrange[0]), a.ctrlrange[1])
                    row[a.name] = v
                keys.append((float(key["t"]), row))
            self.keys = keys
            self.follow0 = float(sim.d.time)
        elif kind == "set_gains":
            a = self._actuator(cmd)
            k = sim.aid[a.name]
            # gains act on radians or metres (kp in N·m/rad or N/m), as in the model spec
            if a.kind == "position":
                kp = float(cmd.get("kp", sim.m.actuator_gainprm[k, 0]))
                kv = float(cmd.get("kv", -sim.m.actuator_biasprm[k, 2]))
                sim.m.actuator_gainprm[k, 0] = kp
                sim.m.actuator_biasprm[k, 1] = -kp
                sim.m.actuator_biasprm[k, 2] = -kv
            elif a.kind == "velocity":
                kv = float(cmd.get("kv", sim.m.actuator_gainprm[k, 0]))
                sim.m.actuator_gainprm[k, 0] = kv
                sim.m.actuator_biasprm[k, 2] = -kv
            else:
                raise LookupError(f"actuator {a.name} is a motor: it has no gains")
        elif kind == "step":
            n = int(cmd.get("n", 1))
            if not 1 <= n <= MAX_STEPS_PER_TICK:
                raise ValueError(f"step n must be 1..{MAX_STEPS_PER_TICK}")
            self._step(n)
        elif kind == "run":
            self.speed = float(cmd.get("speed", self.speed))
            self.rate_hz = float(cmd.get("rate_hz", self.rate_hz))
            self.running = True
            self.wall0 = time.monotonic()
            self.sim0 = float(sim.d.time)
        elif kind == "pause":
            self.running = False
        elif kind == "reset":
            sim.reset()
            self.keys, self.tau_max = [], None
            self.running = False
            self.lag = False
        elif kind == "get_state":
            pass
        else:
            raise ValueError(f"unknown command {str(kind)[:32]!r}")
        return None

    def _targets(self, t: float) -> dict[str, float]:
        """The followed targets at time ``t``: held outside the keys, cosine ease between them."""
        keys = self.keys
        k = max(1, bisect_right(keys, t, key=lambda key: key[0]))
        t0, a = keys[k - 1]
        if k == len(keys):
            return a
        t1, b = keys[k]
        u = 0.5 - 0.5 * math.cos(math.pi * min(1.0, max(0.0, (t - t0) / (t1 - t0))))
        return {n: a.get(n, b[n]) + (b[n] - a.get(n, b[n])) * u for n in b}

    def _step(self, n: int, budget_s: float = math.inf) -> int:
        """Step ``n`` times (fewer when following a study takes longer than the budget)."""
        sim = self.sim
        before = float(sim.d.time)
        done = n
        if not self.keys:
            sim.mj.mj_step(sim.m, sim.d, nstep=n)
            self._check(before, n)
            return n
        names = [j.name for j in sim.joints]
        top = self.tau_max or [0.0] * len(names)
        stop = time.monotonic() + budget_s
        for i in range(n):
            t = float(sim.d.time) - self.follow0
            sim.set_ctrl(self._targets(t))
            sim.mj.mj_step(sim.m, sim.d)
            top = [max(x, abs(sim.joint_force(j))) for x, j in zip(top, names, strict=True)]
            if i % 100 == 99:
                self._check(before, i + 1)
                if time.monotonic() > stop:
                    done = i + 1
                    break
        self._check(before, done)
        self.tau_max = top
        if float(sim.d.time) - self.follow0 > self.keys[-1][0] + 1.0:
            self.keys = []  # the last targets stay
        return done

    def _check(self, before: float, n: int) -> None:
        """MuJoCo resets a state that has blown up, so its clock then runs behind the steps."""
        d = self.sim.d
        late = before + (n - 0.5) * self.sim.spec.timestep
        if float(d.time) >= late and all(math.isfinite(float(x)) for x in d.qpos):
            return
        self.sim.reset()
        self.running = False
        self.keys, self.tau_max = [], None
        raise FloatingPointError("the simulation diverged and was reset")

    def advance(self) -> None:
        """Step the physics up to the wall clock × speed (bounded work per call)."""
        sim = self.sim
        target = self.sim0 + (time.monotonic() - self.wall0) * self.speed
        dt = sim.spec.timestep
        n = int((target - float(sim.d.time)) / dt)
        if n <= 0:
            return
        if n > MAX_STEPS_PER_TICK:  # cannot keep up: re-anchor and say so
            n = MAX_STEPS_PER_TICK
            self.lag = True
            self.wall0 = time.monotonic()
            self.sim0 = float(sim.d.time) + n * dt
        if self._step(n, 0.1) < n:
            self.lag = True
            self.wall0 = time.monotonic()
            self.sim0 = float(sim.d.time)


def _parse(line: bytes) -> dict[str, Any]:
    obj = json.loads(line)
    if not isinstance(obj, dict):
        raise ValueError("a command is a JSON object")
    return obj


def serve(session_s: float) -> None:
    import vector.forge.catalog  # noqa: F401  (loads the operation modules in order)

    state = TwinState()
    fd = sys.stdin.fileno()
    buf = b""
    deadline = time.monotonic() + session_s
    next_tick = time.monotonic()
    while True:
        now = time.monotonic()
        if now > deadline:
            _emit({"type": "bye", "reason": "session time limit"})
            return
        timeout = max(0.0, next_tick - now) if state.running else 1.0
        ready, _, _ = select.select([fd], [], [], timeout)
        acks: list[Any] = []
        if ready:
            chunk = os.read(fd, 65536)
            if not chunk:
                _emit({"type": "bye", "reason": "input closed"})
                return
            buf += chunk
            if len(buf) > MAX_LINE and b"\n" not in buf:
                _emit({"type": "error", "code": "line_too_long", "message": "command too large"})
                buf = b""
            while b"\n" in buf:
                line, buf = buf.split(b"\n", 1)
                if not line.strip():
                    continue
                cid: Any = None
                try:
                    cmd = _parse(line)
                    cid = cmd.get("id")
                    if cmd.get("cmd") == "quit":
                        _emit({"type": "bye", "reason": "quit", "id": cid})
                        return
                    event = state.handle(cmd)
                except Exception as exc:  # report, keep serving
                    code = type(exc).__name__
                    _emit({"type": "error", "id": cid, "code": code, "message": str(exc)[:500]})
                    continue
                if event is not None:
                    _emit(event)
                    if state.sim is not None:
                        _emit(state.telemetry([cid]))
                else:
                    acks.append(cid)
        if state.sim is None:
            continue
        if state.running:
            try:
                state.advance()
            except FloatingPointError as exc:
                _emit({"type": "error", "code": "diverged", "message": str(exc)})
        if acks:
            # the state after the commands, at once (this is what the latency measures); an extra
            # frame: the periodic clock below keeps its own schedule
            _emit(state.telemetry(acks))
        if state.running and time.monotonic() >= next_tick:
            _emit(state.telemetry([]))
            next_tick += 1.0 / state.rate_hz
            if next_tick < time.monotonic():
                next_tick = time.monotonic() + 1.0 / state.rate_hz


def main() -> None:
    p = argparse.ArgumentParser(add_help=False)
    p.add_argument("--memory-mb", type=int, default=1024)
    p.add_argument("--cpu-s", type=int, default=960)
    p.add_argument("--session-s", type=float, default=900.0)
    a, _ = p.parse_known_args()
    from vector.forge import worker

    worker._JOB_DIR[0] = os.path.realpath(os.getcwd())
    report = worker.isolate(
        min(max(a.memory_mb, 256), 4096), min(max(a.cpu_s, 10), 3600), max_file_mb=16
    )
    worker.arm(("numpy", "mujoco"), report)
    report["processes"] = "none (the twin starts no solver binaries)"
    import mujoco

    _emit({"type": "ready", "isolation": report, "engines": {"mujoco": mujoco.__version__}})
    serve(min(max(a.session_s, 10.0), 3600.0))


if __name__ == "__main__":
    main()
