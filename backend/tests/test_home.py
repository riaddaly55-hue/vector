"""Smart home (docs/smart-home.md): device model, virtual-home simulator physics, the Home
Assistant REST adapter against a local fake HA server (a test double for the remote hub, reached
only through an explicit allowlist), and the Guardian-controlled command path."""

from __future__ import annotations

import asyncio
import json
import math
import threading
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib import resources
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr, ValidationError

from vector.guardian import USER, AuditLog, Guardian
from vector.home import (
    SIMULATION_NOTICE,
    AutomationSpec,
    Capability,
    Command,
    Device,
    DeviceClass,
    DeviceState,
    HomeAssistantAdapter,
    HomeError,
    HomeService,
    HomeStore,
    SimConfig,
    VirtualHome,
)
from vector.home.automations import Trigger, trigger_matches
from vector.home.home_assistant import parse_entity, service_call
from vector.home.model import Reading, Safety, validate_command, verify
from vector.kernel.events import EventBus
from vector.persistence import Database
from vector.persistence import migrator as migrator_mod
from vector.tools import NetPolicy, ToolContext, ToolError, ToolRegistry, ToolService, WebClient
from vector.tools.home import WebClientTransport, home_tools

TOKEN = "ha-test-token-7f3a9c"
AGENT = "agent:assistant"

# ---- migration placeholder -----------------------------------------------------------------


@pytest.fixture(autouse=True)
def _renumber_placeholder_migrations(monkeypatch: pytest.MonkeyPatch) -> None:
    """The home migration ships as ``9001_home`` and is renumbered by the integrator to follow
    the latest migration. Until then, discovery here applies exactly that renumbering."""

    def discover(package: str = "vector.persistence.migrations") -> list[Any]:
        found: dict[int, dict[str, str]] = {}
        for entry in resources.files(package).iterdir():
            m = migrator_mod._FILE.match(entry.name)
            if m:
                slot = found.setdefault(int(m[1]), {"name": m[2]})
                slot[m[3]] = entry.read_text(encoding="utf-8")
        regular = sorted(v for v in found if v < 9000)
        placeholders = sorted(v for v in found if v >= 9000)
        number = {v: v for v in regular}
        number.update({v: regular[-1] + i + 1 for i, v in enumerate(placeholders)})
        return [
            migrator_mod.Migration(number[v], found[v]["name"], found[v]["up"], found[v]["down"])
            for v in sorted(found)
        ]

    monkeypatch.setattr(migrator_mod, "discover", discover)


# ---- fake clock --------------------------------------------------------------------------


@dataclass
class Clock:
    t: float = 1000.0

    def __call__(self) -> float:
        return self.t

    async def sleep(self, s: float) -> None:
        self.t += s


# ---- fake Home Assistant -------------------------------------------------------------------


def ha_entities() -> dict[str, dict[str, Any]]:
    def e(eid: str, state: str, **attrs: Any) -> dict[str, Any]:
        return {"entity_id": eid, "state": state, "attributes": attrs}

    return {
        x["entity_id"]: x
        for x in (
            e(
                "light.kitchen",
                "on",
                brightness=128,
                supported_color_modes=["brightness"],
                friendly_name="Kitchen light",
            ),
            e("switch.coffee", "off", device_class="outlet", friendly_name="Coffee machine"),
            e(
                "climate.hall",
                "heat",
                temperature=20,
                current_temperature=19.5,
                min_temp=7,
                max_temp=35,
                hvac_action="heating",
                friendly_name="Hall thermostat",
            ),
            e("lock.front", "locked", friendly_name="Front door"),
            e("lock.stuck", "locked", friendly_name="Shed lock"),
            e("cover.garage", "closed", current_position=0, friendly_name="Garage door"),
            e("sensor.outdoor", "4.5", unit_of_measurement="°C", device_class="temperature"),
            e("sensor.power", "1.2", unit_of_measurement="kW", device_class="power"),
            e("binary_sensor.door", "off", device_class="door"),
            e("sensor.weather", "sunny"),
            e("media_player.tv", "playing"),
        )
    }


class FakeHA(BaseHTTPRequestHandler):
    """Implements the HA REST endpoints used by the adapter (GET /api/config, /api/states,
    /api/states/<id>, POST /api/services/<domain>/<service>) with bearer-token checks."""

    def log_message(self, *a: Any) -> None:
        pass

    @property
    def hub(self) -> Hub:
        hub: Hub = self.server.hub  # type: ignore[attr-defined]
        return hub

    def _json(self, code: int, body: Any) -> None:
        data = json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _authorized(self) -> bool:
        if self.headers.get("Authorization") != f"Bearer {TOKEN}":
            self._json(401, {"message": "Invalid authentication"})
            return False
        return True

    def do_GET(self) -> None:
        hub = self.hub
        hub.calls.append(("GET", self.path, None, self.headers.get("Authorization")))
        if not self._authorized():
            return
        if self.path == "/api/config":
            self._json(200, {"unit_system": {"temperature": hub.unit}})
        elif self.path == "/api/states":
            self._json(200, list(hub.states.values()))
        elif self.path.startswith("/api/states/"):
            eid = self.path.removeprefix("/api/states/")
            if eid in hub.states:
                self._json(200, hub.states[eid])
            else:
                self._json(404, {"message": "Entity not found."})
        else:
            self._json(404, {"message": "not found"})

    def do_POST(self) -> None:
        hub = self.hub
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", "0"))) or b"{}")
        hub.calls.append(("POST", self.path, body, self.headers.get("Authorization")))
        if not self._authorized():
            return
        _, _, _, domain, service = self.path.split("/")
        eid = body.get("entity_id")
        st = hub.states.get(eid)
        if st is None or eid in hub.stuck:
            self._json(200, [])  # HA accepts the call; the device does nothing
            return
        a = st["attributes"]
        if domain in ("light", "switch") and service in ("turn_on", "turn_off"):
            st["state"] = "on" if service == "turn_on" else "off"
            if "brightness_pct" in body:
                a["brightness"] = round(body["brightness_pct"] * 255 / 100)
        elif domain == "climate" and service == "set_temperature":
            a["temperature"] = body["temperature"]
        elif domain == "climate" and service == "set_hvac_mode":
            st["state"] = body["hvac_mode"]
        elif domain == "lock" and service in ("lock", "unlock"):
            st["state"] = "locked" if service == "lock" else "unlocked"
        elif domain == "cover" and service == "set_cover_position":
            a["current_position"] = body["position"]
            st["state"] = "closed" if body["position"] == 0 else "open"
        else:
            self._json(400, {"message": "unsupported"})
            return
        self._json(200, [st])


@dataclass
class Hub:
    states: dict[str, dict[str, Any]] = field(default_factory=ha_entities)
    calls: list[tuple[str, str, Any, str | None]] = field(default_factory=list)
    stuck: set[str] = field(default_factory=lambda: {"lock.stuck"})
    unit: str = "°C"

    def posts(self) -> list[tuple[str, Any]]:
        return [(p, b) for m, p, b, _ in self.calls if m == "POST"]


@pytest.fixture
def ha() -> Iterator[tuple[Hub, int]]:
    hub = Hub()
    srv = ThreadingHTTPServer(("127.0.0.1", 0), FakeHA)
    srv.hub = hub  # type: ignore[attr-defined]
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    yield hub, srv.server_address[1]
    srv.shutdown()


def ha_adapter(port: int, token: str = TOKEN, allow: bool = True) -> HomeAssistantAdapter:
    policy = NetPolicy(allowed_hosts=frozenset({"127.0.0.1"}) if allow else frozenset())
    return HomeAssistantAdapter(
        f"http://127.0.0.1:{port}", SecretStr(token), WebClientTransport(WebClient(policy))
    )


# ---- environment ---------------------------------------------------------------------------


@dataclass
class Env:
    db: Database
    guardian: Guardian
    svc: ToolService
    home: HomeService
    sim: VirtualHome
    clock: Clock

    def run(
        self, args: dict[str, Any], actor: str = "user:owner", tool: str = "home.command"
    ) -> Any:
        return asyncio.run(self.svc.submit(tool, args, actor=actor))

    def approve(self, rec: Any, yes: bool = True) -> Any:
        assert rec.status == "awaiting_approval" and rec.approval_id
        self.guardian.resolve(rec.approval_id, yes, by=USER)
        return asyncio.run(self.svc.execute_approved(rec.id, by="user:owner"))

    def audit_text(self) -> str:
        return json.dumps([r.__dict__ for r in self.guardian.audit.recent(500)], default=str)


def make_env(tmp: Path, ha_port: int | None = None) -> Env:
    db = Database.open(tmp / "home.db")
    guardian = Guardian(AuditLog(tmp / "audit.db"), EventBus(), [tmp])
    clock = Clock()
    sim = VirtualHome(SimConfig(), clock=clock)
    adapters: list[Any] = [sim]
    if ha_port is not None:
        adapters.append(ha_adapter(ha_port))
    home = HomeService(
        HomeStore(db),
        adapters,
        audit=guardian.audit,
        sleep=clock.sleep,
        verify_timeout_s=3.0,
        verify_interval_s=0.25,
    )
    home.bootstrap()
    reg = ToolRegistry(db)
    for t in home_tools(home):
        reg.register(t)
    svc = ToolService(db, reg, guardian, context=ToolContext())
    return Env(db, guardian, svc, home, sim, clock)


@pytest.fixture
def env(tmp_path: Path) -> Iterator[Env]:
    e = make_env(tmp_path)
    yield e
    e.db.close()


# ---- model ---------------------------------------------------------------------------------


def test_model_validation_units_ranges_and_safety() -> None:
    with pytest.raises(ValidationError):
        Capability(kind="thermostat", min=5, max=30, unit="%")
    with pytest.raises(ValidationError):
        Capability(kind="dimmer", min=0, max=150)
    with pytest.raises(ValidationError):
        Capability(kind="lock", min=0)
    with pytest.raises(ValidationError):
        Reading(value=12.0)  # numeric reading without a unit
    with pytest.raises(ValidationError):
        Reading(value=True, unit="%")
    with pytest.raises(ValidationError):
        Reading(value=140.0, unit="%")
    with pytest.raises(ValidationError):
        DeviceState(brightness_pct=101)
    assert Reading(value=21.5, unit="°C").unit == "°C"

    lock = Device(
        id="x.lock",
        adapter="simulator",
        external_id="l",
        name="Lock",
        device_class=DeviceClass.LOCK,
        capabilities=(Capability(kind="lock"),),
        safety=Safety.LOW,  # asked for low: a lock is never below high
    )
    assert lock.safety is Safety.HIGH
    stat = Device(
        id="x.t",
        adapter="simulator",
        external_id="t",
        name="T",
        device_class=DeviceClass.THERMOSTAT,
        capabilities=(Capability(kind="thermostat", min=5, max=30, step=0.5, unit="°C"),),
    )
    assert validate_command(stat, Command(action="set_setpoint", value=21.5)).value == 21.5
    for bad, code in (
        (Command(action="set_setpoint", value=31), "out_of_range"),
        (Command(action="set_setpoint", value=21.3), "invalid_step"),
        (Command(action="set_setpoint"), "invalid_value"),
        (Command(action="lock"), "unsupported_command"),
        (Command(action="set_setpoint", value=float("nan")), "invalid_value"),
    ):
        with pytest.raises(HomeError) as exc:
            validate_command(stat, bad)
        assert exc.value.code == code
    with pytest.raises(HomeError):
        validate_command(lock, Command(action="lock", value=1))
    # read-back rules
    assert verify(lock, Command(action="lock"), DeviceState(lock="locked"))[0]
    assert not verify(lock, Command(action="lock"), DeviceState(lock="locking"))[0]
    assert not verify(lock, Command(action="lock"), DeviceState(available=False, lock="locked"))[0]
    sp = Command(action="set_setpoint", value=21)
    assert verify(stat, sp, DeviceState(setpoint_c=21.1))[0]
    assert not verify(stat, sp, DeviceState(setpoint_c=20))[0]


# ---- simulator -----------------------------------------------------------------------------


def _dev(sim: VirtualHome, local: str) -> Device:
    return next(d.device for d in sim.discover() if d.device.external_id == local)


def test_simulator_physics_against_analytic_solutions() -> None:
    clock = Clock()
    cfg = SimConfig(ambient_c=16, initial_c=16, tau_heat_s=600, tau_loss_s=3600)
    sim = VirtualHome(cfg, clock=clock)
    assert all(d.device.simulated for d in sim.discover())
    th = _dev(sim, "living_room.thermostat")
    sim.apply(th, Command(action="set_setpoint", value=21))
    sim.apply(th, Command(action="turn_on"))
    assert sim.read(th).hvac_action == "heating"
    # T(t) = Ts + (T0 - Ts) exp(-t / tau): after tau*ln2 the gap halves (21 - 5/2 = 18.5)
    clock.t += 600 * math.log(2)
    assert sim.read(th).temperature_c == pytest.approx(18.5, abs=1e-3)
    clock.t += 600 * 3  # read in steps or at once: exact integration gives the same value
    expected = 21 - 5 * math.exp(-(600 * math.log(2) + 1800) / 600)
    assert sim.read(th).temperature_c == pytest.approx(expected, abs=1e-3)
    clock.t += 600 * 40
    assert sim.read(th).temperature_c == pytest.approx(21, abs=1e-3)  # never overshoots
    assert sim.read(th).hvac_action == "idle"
    # off: decays towards ambient with tau_loss
    sim.apply(th, Command(action="turn_off"))
    t0 = sim.read(th).temperature_c
    assert t0 is not None
    clock.t += 3600
    assert sim.read(th).temperature_c == pytest.approx(16 + (t0 - 16) * math.exp(-1), abs=1e-3)
    # the unheated bedroom sensor stays at ambient
    sensor = _dev(sim, "bedroom.sensor")
    assert sim.read(sensor).readings["temperature"].value == pytest.approx(16)

    lock = _dev(sim, "hallway.front_door")
    sim.apply(lock, Command(action="unlock"))
    assert sim.read(lock).lock == "unlocking"
    clock.t += cfg.lock_transition_s
    assert sim.read(lock).lock == "unlocked"

    blind = _dev(sim, "bedroom.blind")
    sim.apply(blind, Command(action="set_position", value=50))
    clock.t += 1.0
    assert sim.read(blind).position_pct == pytest.approx(25) and sim.read(blind).cover == "opening"
    clock.t += 1.0
    assert sim.read(blind).position_pct == pytest.approx(50) and sim.read(blind).cover == "open"

    kettle = _dev(sim, "kitchen.kettle")
    sim.apply(kettle, Command(action="turn_on"))
    assert sim.read(kettle).readings["power"].value == 2000.0
    clock.t += cfg.kettle_boil_s
    assert sim.read(kettle).on is False and sim.read(kettle).readings["power"].value == 0.0


# ---- Home Assistant adapter ----------------------------------------------------------------


def test_ha_adapter_parses_states_and_posts_service_calls(ha: tuple[Hub, int]) -> None:
    hub, port = ha
    adapter = ha_adapter(port)
    found = {d.device.external_id: d for d in adapter.discover()}
    # unsupported domains and text sensors are skipped, not guessed
    assert set(found) == {
        "light.kitchen",
        "switch.coffee",
        "climate.hall",
        "lock.front",
        "lock.stuck",
        "cover.garage",
        "sensor.outdoor",
        "sensor.power",
        "binary_sensor.door",
    }
    light = found["light.kitchen"]
    assert light.device.id == "ha.light.kitchen" and light.device.name == "Kitchen light"
    assert light.device.capability("dimmer") is not None and light.device.safety is Safety.LOW
    assert light.state.brightness_pct == pytest.approx(128 / 255 * 100, abs=0.05)
    assert found["switch.coffee"].device.device_class is DeviceClass.OUTLET
    assert found["switch.coffee"].device.safety is Safety.HIGH
    clim = found["climate.hall"]
    assert clim.state.setpoint_c == 20 and clim.state.temperature_c == 19.5
    assert found["sensor.power"].state.readings["power"] == Reading(value=1200.0, unit="W")
    assert found["binary_sensor.door"].state.readings["door"].value is False
    assert found["cover.garage"].state.position_pct == 0
    # every request carried the bearer token in its header
    assert all(auth == f"Bearer {TOKEN}" for _, _, _, auth in hub.calls)

    adapter.apply(light.device, Command(action="set_brightness", value=40))
    adapter.apply(clim.device, Command(action="set_setpoint", value=21.5))
    adapter.apply(found["cover.garage"].device, Command(action="set_position", value=30))
    adapter.apply(found["lock.front"].device, Command(action="unlock"))
    assert hub.posts() == [
        ("/api/services/light/turn_on", {"entity_id": "light.kitchen", "brightness_pct": 40}),
        (
            "/api/services/climate/set_temperature",
            {"entity_id": "climate.hall", "temperature": 21.5},
        ),
        ("/api/services/cover/set_cover_position", {"entity_id": "cover.garage", "position": 30}),
        ("/api/services/lock/unlock", {"entity_id": "lock.front"}),
    ]
    assert adapter.read(light.device).brightness_pct == pytest.approx(102 / 255 * 100, abs=0.05)
    assert adapter.read(found["lock.front"].device).lock == "unlocked"


def test_ha_adapter_units_token_and_allowlist(ha: tuple[Hub, int]) -> None:
    hub, port = ha
    # a hub in °F: readings converted to °C, setpoints converted back to °F
    hub.unit = "°F"
    hub.states["climate.hall"]["attributes"].update(temperature=68, current_temperature=50)
    adapter = ha_adapter(port)
    clim = next(d for d in adapter.discover() if d.device.external_id == "climate.hall")
    assert clim.state.setpoint_c == pytest.approx(20.0) and clim.state.temperature_c == 10.0
    adapter.apply(clim.device, Command(action="set_setpoint", value=22))
    assert hub.posts()[-1][1]["temperature"] == pytest.approx(71.6)
    assert service_call(clim.device, Command(action="turn_off"))[1:] == (
        "set_hvac_mode",
        {"entity_id": "climate.hall", "hvac_mode": "off"},
    )
    # a wrong token: refused, and the error never contains a token
    with pytest.raises(HomeError) as bad:
        ha_adapter(port, token="wrong-token-xyz").discover()
    assert bad.value.code == "unauthorized"
    assert "wrong-token" not in json.dumps(bad.value.to_dict()) and TOKEN not in str(bad.value)
    assert TOKEN not in repr(adapter)
    # a host that is not allowlisted is never contacted
    before = len(hub.calls)
    with pytest.raises(HomeError):
        ha_adapter(port, allow=False).discover()
    assert len(hub.calls) == before
    # malformed entities are skipped rather than guessed
    assert (
        parse_entity(
            {
                "entity_id": "sensor.x",
                "state": "9",
                "attributes": {"unit_of_measurement": "furlongs"},
            }
        )
        is None
    )


# ---- Guardian-controlled command path ------------------------------------------------------


def test_real_device_needs_approval_and_nothing_changes_before(
    tmp_path: Path, ha: tuple[Hub, int]
) -> None:
    hub, port = ha
    e = make_env(tmp_path, ha_port=port)
    try:
        listed = e.run({"refresh": True, "adapter": "home_assistant"}, tool="home.list")
        assert listed.status == "completed", listed.error
        caps = [c["name"] for c in listed.capabilities]
        assert caps == ["home.read", "net.fetch"]
        assert any(
            d["id"] == "ha.light.kitchen" and d["real"] for d in listed.result["output"]["devices"]
        )
        # a low-risk class (a light), but a real device: Guardian asks, even the owner
        rec = e.run({"device_id": "ha.light.kitchen", "action": "turn_off"})
        assert rec.status == "awaiting_approval" and rec.decision["rule"] == "high_risk"
        assert {c["name"] for c in rec.capabilities} >= {"home.control", "home.control_sensitive"}
        assert hub.posts() == []  # nothing was sent to the hub
        assert hub.states["light.kitchen"]["state"] == "on"
        done = e.approve(rec)
        assert done.status == "completed", done.error
        out = done.result["output"]
        assert (
            out["verification"] == "verified" and out["real"] is True and out["simulated"] is False
        )
        assert out["before"]["on"] is True and out["after"]["on"] is False
        assert hub.posts() == [("/api/services/light/turn_off", {"entity_id": "light.kitchen"})]
        # the approval was single use
        with pytest.raises(ToolError) as again:
            asyncio.run(e.svc.execute_approved(rec.id, by="user:owner"))
        assert again.value.code == "invalid_state"
        # a device that accepts the call but does not change: reported unverified
        stuck = e.approve(e.run({"device_id": "ha.lock.stuck", "action": "unlock"}))
        assert stuck.status == "completed"
        assert stuck.result["output"]["verification"] == "unverified"
        assert stuck.result["output"]["verification_attempts"] > 1
        hist = e.home.history("ha.lock.stuck")
        assert hist["commands"][0]["outcome"] == "unverified"
        # audit: decision, approval, consumption, execution and the device outcome; no token
        actions = [r.action for r in e.guardian.audit.recent(500)]
        for needed in (
            "authorize:tool:home.command@0.1.0",
            "approval.resolve",
            "approval.consume:tool:home.command@0.1.0",
            "execute:home.command",
            "home.device.command",
        ):
            assert needed in actions, needed
        outcomes = {
            r.outcome for r in e.guardian.audit.recent(500) if r.action == "home.device.command"
        }
        assert outcomes == {"verified", "unverified"}
        assert TOKEN not in e.audit_text()
        assert e.guardian.audit.verify().ok
    finally:
        e.db.close()


def test_simulator_low_risk_runs_high_risk_waits_and_denial_changes_nothing(env: Env) -> None:
    # a simulated light (low risk, R1): within the owner's and an agent's autonomy
    on = env.run({"device_id": "sim.living_room.light", "action": "set_brightness", "value": 60})
    assert on.status == "completed" and on.decision["rule"] == "within_autonomy"
    out = on.result["output"]
    assert out["simulated"] is True and out["simulation_notice"] == SIMULATION_NOTICE
    assert out["verification"] == "verified" and out["after"]["brightness_pct"] == 60
    agent = env.run({"device_id": "sim.hallway.light", "action": "turn_on"}, actor=AGENT)
    assert agent.status == "completed"
    # a simulated lock (high risk): approval even on the simulator, and nothing moves before
    lock = env.home.device("sim.hallway.front_door")
    rec = env.run({"device_id": lock.id, "action": "unlock"})
    assert rec.status == "awaiting_approval" and rec.decision["rule"] == "high_risk"
    assert env.sim.read(lock).lock == "locked"
    denied = env.approve(rec, yes=False)
    assert denied.status == "refused" and denied.error["code"] == "approval_denied"
    assert env.sim.read(lock).lock == "locked"
    assert env.home.history(lock.id)["commands"] == []
    # approved: the lock motor takes 1.5 s; read-back retries until it is confirmed
    done = env.approve(env.run({"device_id": lock.id, "action": "unlock"}))
    o = done.result["output"]
    assert o["verification"] == "verified" and o["after"]["lock"] == "unlocked"
    assert o["verification_attempts"] == 7  # 1.5 s / 0.25 s + the first read
    assert o["before"]["lock"] == "locked"
    # thermostat (heating) is high risk on the simulator too
    t = env.run({"device_id": "sim.living_room.thermostat", "action": "set_setpoint", "value": 21})
    assert t.status == "awaiting_approval"
    # history: before/verify states and the command log
    sources = [s["source"] for s in env.home.history(lock.id)["states"]]
    assert "before" in sources and "verify" in sources
    assert env.guardian.audit.verify().ok


def test_invalid_commands_are_refused_before_guardian(env: Env) -> None:
    for args, code in (
        (
            {"device_id": "sim.living_room.light", "action": "set_brightness", "value": 150},
            "out_of_range",
        ),
        (
            {"device_id": "sim.hallway.light", "action": "set_brightness", "value": 50},
            "unsupported_command",
        ),
        ({"device_id": "sim.nothing", "action": "turn_on"}, "unknown_device"),
        ({"device_id": "sim.bedroom.sensor", "action": "turn_on"}, "unsupported_command"),
    ):
        rec = env.run(args)
        assert rec.status == "refused" and rec.error["code"] == code, rec.error
        assert rec.approval_id is None
    assert env.guardian.pending() == []


def test_automation_actions_always_need_approval(env: Env) -> None:
    spec = AutomationSpec.model_validate(
        {
            "name": "Evening",
            "trigger": {"kind": "time", "at": "19:30"},
            "actions": [
                {"device_id": "sim.living_room.light", "command": {"action": "turn_on"}},
                {"device_id": "sim.bedroom.blind", "command": {"action": "close"}},
            ],
        }
    )
    with pytest.raises(HomeError):
        env.home.create_automation(spec, actor=AGENT)
    auto = env.home.create_automation(spec, actor="user:owner")
    # even the low-risk light needs approval when it runs as an automation action
    rec = env.run(
        {"device_id": "sim.living_room.light", "action": "turn_on", "automation_id": auto.id}
    )
    assert rec.status == "awaiting_approval"
    assert "home.automation" in [c["name"] for c in rec.capabilities]
    assert env.sim.read(env.home.device("sim.living_room.light")).on is False
    other = env.run(
        {"device_id": "sim.hallway.light", "action": "turn_on", "automation_id": auto.id}
    )
    assert other.status == "refused" and other.error["code"] == "not_in_automation"
    # trigger evaluation is read-only
    assert trigger_matches(auto.trigger, {}, datetime(2026, 1, 1, 19, 30))
    assert not trigger_matches(auto.trigger, {}, datetime(2026, 1, 1, 19, 31))
    temp = Trigger(kind="state", device_id="sim.x", field="temperature_c", op="lt", value=18)
    assert trigger_matches(temp, {"sim.x": DeviceState(temperature_c=17)}, datetime.now())
    ev = env.home.evaluate_automation(auto.id, datetime(2026, 1, 1, 19, 30))
    assert ev["trigger_matches"] and ev["scheduler_enabled"] is False


def test_registry_and_history_persist_across_restart(tmp_path: Path) -> None:
    e = make_env(tmp_path)
    e.home.update_device("sim.living_room.light", actor="user:owner", safety=Safety.HIGH)
    with pytest.raises(HomeError) as low:
        e.home.update_device("sim.hallway.front_door", actor="user:owner", safety=Safety.LOW)
    assert low.value.code == "safety_lowering_refused"
    # raised to high: the light now needs approval as well
    rec = e.run({"device_id": "sim.living_room.light", "action": "turn_on"})
    assert rec.status == "awaiting_approval"
    e.db.close()
    e2 = make_env(tmp_path)  # same database file: bootstrap keeps the owner's edit
    try:
        listing = e2.home.list_devices()
        assert listing["simulated"] is True and len(listing["devices"]) == 7
        light = next(d for d in listing["devices"] if d["id"] == "sim.living_room.light")
        assert light["safety"] == "high" and light["last_state"] is not None
    finally:
        e2.db.close()


# ---- API -----------------------------------------------------------------------------------


def test_home_api(client: TestClient, auth: dict[str, str], ctx: Any) -> None:
    from vector.api import home as home_routes

    svc = HomeService(
        HomeStore(ctx.db),
        [VirtualHome(SimConfig(lock_transition_s=0.2))],
        audit=ctx.guardian.audit,
        verify_interval_s=0.05,
    )
    svc.bootstrap()
    for t in home_tools(svc):
        ctx.tools.registry.register(t)
    ctx.home = svc
    client.app.include_router(home_routes.build_router("/api/v1", []))  # type: ignore[attr-defined]

    devices = client.get("/api/v1/home/devices", headers=auth).json()
    assert devices["simulated"] is True and devices["simulation_notice"] == SIMULATION_NOTICE
    assert all(d["simulated"] and d["simulation_notice"] for d in devices["devices"])
    r = client.post(
        "/api/v1/home/commands",
        json={"device_id": "sim.hallway.front_door", "action": "unlock"},
        headers=auth,
    )
    assert r.status_code == 201
    body = r.json()
    assert body["simulated"] is True and body["execution"]["status"] == "awaiting_approval"
    approval = body["execution"]["approval_id"]
    eid = body["execution"]["id"]
    assert client.post(f"/api/v1/home/commands/{eid}/execute", headers=auth).status_code == 409
    ok = client.post(f"/api/v1/guardian/approvals/{approval}", json={"approve": True}, headers=auth)
    assert ok.status_code == 200
    done = client.post(f"/api/v1/home/commands/{eid}/execute", headers=auth).json()
    assert done["simulated"] is True
    assert done["execution"]["status"] == "completed"
    hist = client.get("/api/v1/home/devices/sim.hallway.front_door/history", headers=auth).json()
    assert hist["commands"][0]["outcome"] == "verified" and hist["simulated"] is True
    st = client.post(
        "/api/v1/home/status", json={"device_ids": ["sim.living_room.thermostat"]}, headers=auth
    ).json()
    assert st["simulated"] is True and st["execution"]["status"] == "completed"
    assert client.get("/api/v1/home", headers=auth).json()["automation_scheduler_enabled"] is False
