"""Digital twin (Directive #5 item E): sandboxed MuJoCo sessions and the WebSocket protocol."""

from __future__ import annotations

import asyncio
import importlib.util
import json
import time
from typing import Any

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError
from starlette.websockets import WebSocketDisconnect

from vector.api.app import AppContext
from vector.forge.multibody import double_pendulum_model
from vector.forge.twin import TwinCommand, TwinError, TwinLimits, TwinManager, preset_model
from vector.guardian.models import CAPABILITIES, Risk

mujoco_only = pytest.mark.skipif(
    importlib.util.find_spec("mujoco") is None, reason="forge extra (MuJoCo) not installed"
)
WS = "ws://127.0.0.1:8765/api/v1/twin/ws"


def arm_like() -> dict[str, Any]:
    m = double_pendulum_model(1.0, 1.0, 0.5, 0.5, 0.3, 0.3, dt=1e-3)
    m["actuators"] = [
        {"name": "s1", "joint": "shoulder", "kind": "position", "kp": 2000, "kv": 60},
        {"name": "s2", "joint": "elbow", "kind": "position", "kp": 1000, "kv": 30},
    ]
    return m


def test_commands_are_validated_before_the_worker() -> None:
    TwinCommand.validate_python({"cmd": "set_target", "joint": "shoulder", "value": 10, "id": 1})
    for bad in (
        {"cmd": "exec", "code": "import os"},
        {"cmd": "set_target", "value": 1},  # neither joint nor actuator
        {"cmd": "set_target", "joint": "a", "value": float("inf")},
        {"cmd": "load", "mjcf": "<mujoco/>"},
        {"cmd": "load"},
        {"cmd": "run", "speed": 100},
        {"cmd": "step", "n": 10**9},
        {"cmd": "set_target", "joint": "a b", "value": 1},
        {"cmd": "follow", "keys": [{"t": 1, "targets": {}}, {"t": 1, "targets": {}}]},
        {"cmd": "follow", "keys": [{"t": 0, "targets": {"a": float("nan")}}]},
        {"cmd": "follow", "keys": [{"t": i, "targets": {}} for i in range(201)]},
    ):
        with pytest.raises(ValidationError):
            TwinCommand.validate_python(bad)
    assert CAPABILITIES["forge.twin"].min_risk == Risk.R1
    assert preset_model("pendulum", {})["actuators"][0]["kind"] == "motor"
    with pytest.raises(TwinError):
        preset_model("robot_arm", {})  # built by the forge, not here


@mujoco_only
def test_a_followed_study_is_smooth_and_ends_on_its_last_targets() -> None:
    import vector.forge.catalog  # noqa: F401  (registers the operations first, as the worker does)
    from vector.forge.twin_worker import TwinState

    s = TwinState()
    # starts at rest on its first targets, so only the motion itself loads the servos
    s.handle({"cmd": "load", "model": arm_like() | {"initial": {"shoulder": 0, "elbow": 0}}})
    keys = [{"t": 0, "targets": {"shoulder": 0}}, {"t": 1, "targets": {"shoulder": 30}}]
    s.handle({"cmd": "follow", "keys": keys})
    s.handle({"cmd": "step", "n": 500})
    half = s.telemetry([])
    assert half["follow_s"] == pytest.approx(0.5) and half["ctrl"][0] == pytest.approx(0.2618, 0.01)
    assert half["tau_max"][0] >= abs(half["tau"][0]) > 0
    s.handle({"cmd": "step", "n": 1600})
    end = s.telemetry([])
    assert end["follow_s"] is None and end["ctrl"][0] == pytest.approx(0.5236, 1e-3)
    # the same motion as coarse 20 Hz steps needs far more torque: why the worker follows it
    s.handle({"cmd": "reset"})
    worst = 0.0
    for i in range(20):
        s.handle({"cmd": "set_target", "joint": "shoulder", "value": 15 * (1 - np_cos(i / 20))})
        for _ in range(50):
            s.handle({"cmd": "step", "n": 1})
            worst = max(worst, abs(s.telemetry([])["tau"][0]))
    s.handle({"cmd": "reset"})
    s.handle({"cmd": "follow", "keys": keys})
    s.handle({"cmd": "step", "n": 1000})
    assert s.telemetry([])["tau_max"][0] < 0.7 * worst
    with pytest.raises(LookupError):
        s.handle({"cmd": "follow", "keys": [{"t": 0, "targets": {"nope": 1}}]})


@mujoco_only
def test_a_diverged_simulation_is_reported_and_stops_following() -> None:
    import vector.forge.catalog  # noqa: F401
    from vector.forge.twin_worker import TwinState

    s = TwinState()
    s.handle({"cmd": "load", "model": arm_like() | {"initial": {"shoulder": 0, "elbow": 0}}})
    s.handle({"cmd": "follow", "keys": [{"t": 0, "targets": {"shoulder": 0}},
                                         {"t": 1, "targets": {"shoulder": 30}}]})  # fmt: skip
    s.handle({"cmd": "step", "n": 10})
    s.sim.d.qvel[:] = 1e20  # MuJoCo resets such a state silently
    with pytest.raises(FloatingPointError):
        s.handle({"cmd": "step", "n": 200})
    after = s.telemetry([])
    assert after["follow_s"] is None and not after["running"] and after["t"] == 0


def np_cos(u: float) -> float:
    import math

    return math.cos(math.pi * u)


@mujoco_only
def test_session_steps_in_a_sandboxed_worker_with_latency_and_rate() -> None:
    async def scenario() -> dict[str, Any]:
        mgr = TwinManager(TwinLimits(max_sessions=1))
        s = await mgr.open()
        try:
            assert "audit_hook" in s.isolation and s.engines["mujoco"]
            with pytest.raises(TwinError, match="at most 1"):
                await mgr.open()
            await s.send({"id": 1, "cmd": "load", "model": arm_like()})
            loaded = await s.read()
            assert loaded and loaded["type"] == "loaded" and len(loaded["joints"]) == 2
            first = await s.read()
            assert first and first["ack"] == [1]
            await s.send({"id": 2, "cmd": "run"})
            t0 = time.monotonic()
            frames = 0
            while time.monotonic() - t0 < 1.0:
                ev = await s.read()
                assert ev is not None
                frames += ev["type"] == "telemetry"
            lat = []
            for i in range(30):
                start = time.perf_counter()
                await s.send({"id": 100 + i, "cmd": "set_target", "joint": "shoulder", "value": i})
                while True:
                    ev = await s.read()
                    assert ev is not None
                    if ev["type"] == "telemetry" and 100 + i in ev["ack"]:
                        break
                lat.append(time.perf_counter() - start)
            await s.send({"id": 200, "cmd": "set_target", "joint": "shoulder", "value": 40})
            await asyncio.sleep(1.5)
            await s.send({"id": 201, "cmd": "get_state"})
            while True:
                ev = await s.read()
                assert ev is not None
                if ev["type"] == "telemetry" and 201 in ev["ack"]:
                    break
            await s.send({"id": 202, "cmd": "set_target", "joint": "nope", "value": 1})
            while True:
                err = await s.read()
                assert err is not None
                if err["type"] == "error":
                    break
            return {"frames": frames, "lat": sorted(lat), "state": ev, "err": err}
        finally:
            await mgr.close_all()
            assert not mgr.sessions

    out = asyncio.run(scenario())
    assert out["frames"] >= 30  # ≥ 30 Hz telemetry while running (50 Hz configured)
    assert out["lat"][len(out["lat"]) // 2] < 0.05  # pipe round trip, median
    assert out["state"]["q"][0] == pytest.approx(40, abs=2.0)  # the servo reached its target
    assert out["err"]["id"] == 202 and "no actuator" in out["err"]["message"]


@mujoco_only
def test_session_idle_and_lifetime_limits() -> None:
    async def scenario() -> tuple[str | None, str | None]:
        mgr = TwinManager(TwinLimits(idle_s=5, session_s=10))
        s = await mgr.open()
        try:
            s.last_command -= 6
            idle = s.expired()
            s.last_command = time.monotonic()
            s.started -= 11
            life = s.expired()
            return idle, life
        finally:
            await mgr.close_all()

    assert asyncio.run(scenario()) == ("idle timeout", "session time limit")


def _protocols(ctx: AppContext, token: str | None = None) -> list[str]:
    return ["vector.twin.v1", f"token.{token or ctx.token}"]


def _until(ws: Any, pred: Any, limit: int = 500) -> dict[str, Any]:
    for _ in range(limit):
        ev = json.loads(ws.receive_text())
        if pred(ev):
            return ev  # type: ignore[no-any-return]
    raise AssertionError("event not received")


def test_websocket_requires_the_token(client: TestClient, ctx: AppContext) -> None:
    for protocols in ([], ["vector.twin.v1", "token.wrong"], [f"token.{ctx.token}"]):
        with (
            pytest.raises(WebSocketDisconnect) as exc,
            client.websocket_connect(WS, subprotocols=protocols) as ws,
        ):
            ws.receive_text()
        assert exc.value.reason == "invalid token"


@mujoco_only
def test_websocket_session_loads_runs_and_is_audited(client: TestClient, ctx: AppContext) -> None:
    with client.websocket_connect(WS, subprotocols=_protocols(ctx)) as ws:
        ready = json.loads(ws.receive_text())
        assert ready["type"] == "ready" and ready["protocol"] == "vector.twin.v1"
        assert "robot_arm" in ready["presets"] and ready["limits"]["idle_s"] > 0
        ws.send_text(json.dumps({"id": 1, "cmd": "load", "preset": "pendulum"}))
        loaded = _until(ws, lambda e: e["type"] == "loaded")
        assert loaded["joints"][0]["name"] == "swing"
        ws.send_text(json.dumps({"id": 2, "cmd": "load", "mjcf": "<mujoco/>"}))
        bad = _until(ws, lambda e: e["type"] == "error")
        assert bad["code"] == "invalid_command" and bad["id"] == 2
        ws.send_text(json.dumps({"id": 3, "cmd": "load", "model": arm_like()}))
        _until(ws, lambda e: e["type"] == "loaded")
        ws.send_text(json.dumps({"id": 4, "cmd": "run", "rate_hz": 50}))
        _until(ws, lambda e: e["type"] == "telemetry" and 4 in e["ack"])
        ws.send_text(json.dumps({"id": 5, "cmd": "set_target", "joint": "elbow", "value": 20}))
        tel = _until(ws, lambda e: e["type"] == "telemetry" and 5 in e["ack"])
        assert tel["running"] and len(tel["q"]) == 2 and len(tel["pose"]) % 7 == 0
        ws.send_text(json.dumps({"id": 6, "cmd": "pause"}))
        _until(ws, lambda e: e["type"] == "telemetry" and 6 in e["ack"])
    for _ in range(100):  # the server closes the session after the client has gone
        actions = [r.action for r in ctx.guardian.audit.recent(200)]
        if "twin.close" in actions:
            break
        time.sleep(0.05)
    assert "twin.connect" in actions and "twin.close" in actions
    assert "authorize:twin.session" in actions and "authorize:twin.load" in actions


@mujoco_only
def test_websocket_refuses_a_session_over_the_limit(client: TestClient, ctx: AppContext) -> None:
    client.app.state.twin_manager = TwinManager(TwinLimits(max_sessions=1))  # type: ignore[attr-defined]
    with client.websocket_connect(WS, subprotocols=_protocols(ctx)) as first:
        assert json.loads(first.receive_text())["type"] == "ready"
        with client.websocket_connect(WS, subprotocols=_protocols(ctx)) as second:
            err = json.loads(second.receive_text())
            assert err["type"] == "error" and err["code"] == "too_many_sessions"


@pytest.mark.skipif(
    importlib.util.find_spec("cadquery") is None or importlib.util.find_spec("mujoco") is None,
    reason="forge extra (CadQuery, MuJoCo) not installed",
)
def test_websocket_loads_the_robot_arm_from_cad(client: TestClient, ctx: AppContext) -> None:
    with client.websocket_connect(WS, subprotocols=_protocols(ctx)) as ws:
        assert json.loads(ws.receive_text())["type"] == "ready"
        ws.send_text(json.dumps({"id": 1, "cmd": "load", "preset": "robot_arm"}))
        loaded = _until(ws, lambda e: e["type"] in ("loaded", "error"))
        assert loaded["type"] == "loaded", loaded
        assert [j["name"] for j in loaded["joints"]] == ["turret", "upper_arm", "forearm"]
        assert loaded["mass_kg"] == pytest.approx(3.9289, rel=1e-3)  # the CAD engine's mass
        ws.send_text(json.dumps({"id": 2, "cmd": "set_target", "joint": "turret", "value": 30}))
        tel = _until(ws, lambda e: e["type"] == "telemetry" and 2 in e["ack"])
        assert tel["ctrl"][0] == pytest.approx(0.523599, abs=1e-5)  # 30° in radians
    actions = [r.action for r in ctx.guardian.audit.recent(200)]
    assert "authorize:tool:forge.multibody@0.1.0" in actions or any(
        "forge.multibody" in a for a in actions
    )
