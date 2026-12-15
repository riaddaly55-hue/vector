"""Virtual home: a **simulator** adapter, clearly labelled as such everywhere it appears.

It exists so the whole control path (validation, Guardian approval, execution, read-back
verification, audit, history) can be demonstrated and tested without hardware. Nothing here
reads or changes anything in the physical world. Every device it reports has
``simulated = True``; every API response that involves one carries the simulation notice.

Behaviour is simple physics, integrated exactly between reads (deterministic for a given clock):

* **Thermostat** — the room temperature ``T`` relaxes exponentially: towards the setpoint with
  time constant ``tau_heat_s`` while heating (on and ``T`` below the setpoint), towards the
  ambient temperature with ``tau_loss_s`` otherwise; while on, the thermostat holds ``T`` at the
  setpoint instead of letting it fall below it. So ``T(t) = Ts + (T0 - Ts)·exp(-t/tau)``.
* **Lock** — the motor takes ``lock_transition_s``: ``locking``/``unlocking`` first, then
  ``locked``/``unlocked``.
* **Cover** — moves at ``cover_speed_pct_s`` towards its target (``opening``/``closing``).
* **Kettle** (appliance) — draws ``2000 W`` while on and switches itself off after
  ``kettle_boil_s``.
* **Lights** — change instantly.
"""

from __future__ import annotations

import math
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field

from vector.home.adapters import AdapterKind, Discovered
from vector.home.model import (
    SIMULATION_NOTICE,
    Capability,
    Command,
    Device,
    DeviceClass,
    DeviceState,
    HomeError,
    Reading,
    Room,
)

ADAPTER = "simulator"
KETTLE_W = 2000.0

ROOMS: tuple[Room, ...] = (
    Room(id="living_room", name="Living room"),
    Room(id="hallway", name="Hallway"),
    Room(id="bedroom", name="Bedroom"),
    Room(id="kitchen", name="Kitchen"),
)


def _dev(
    local: str, name: str, room: str, cls: DeviceClass, caps: tuple[Capability, ...]
) -> Device:
    return Device(
        id=f"sim.{local}",
        adapter=ADAPTER,
        external_id=local,
        name=name,
        room_id=room,
        device_class=cls,
        capabilities=caps,
        simulated=True,
    )


DEVICES: tuple[Device, ...] = (
    _dev(
        "living_room.light",
        "Living room ceiling light",
        "living_room",
        DeviceClass.LIGHT,
        (Capability(kind="switch"), Capability(kind="dimmer", min=0, max=100, step=1, unit="%")),
    ),
    _dev(
        "hallway.light", "Hallway light", "hallway", DeviceClass.LIGHT, (Capability(kind="switch"),)
    ),
    _dev(
        "living_room.thermostat",
        "Living room thermostat",
        "living_room",
        DeviceClass.THERMOSTAT,
        (
            Capability(kind="switch"),
            Capability(kind="thermostat", min=5, max=30, step=0.5, unit="°C"),
        ),
    ),
    _dev(
        "hallway.front_door",
        "Front door lock",
        "hallway",
        DeviceClass.LOCK,
        (Capability(kind="lock"),),
    ),
    _dev(
        "bedroom.blind",
        "Bedroom blind",
        "bedroom",
        DeviceClass.COVER,
        (Capability(kind="cover", min=0, max=100, step=1, unit="%"),),
    ),
    _dev(
        "kitchen.kettle",
        "Kettle",
        "kitchen",
        DeviceClass.APPLIANCE,
        (Capability(kind="switch"), Capability(kind="sensor", readings=("power",))),
    ),
    _dev(
        "bedroom.sensor",
        "Bedroom climate sensor",
        "bedroom",
        DeviceClass.SENSOR,
        (Capability(kind="sensor", readings=("temperature", "humidity")),),
    ),
)


@dataclass
class SimConfig:
    ambient_c: float = 16.0
    initial_c: float = 16.0
    tau_heat_s: float = 600.0
    tau_loss_s: float = 3600.0
    lock_transition_s: float = 1.5
    cover_speed_pct_s: float = 25.0
    kettle_boil_s: float = 180.0
    bedroom_humidity_pct: float = 45.0


@dataclass
class _Thermal:
    temperature: float
    setpoint: float = 20.0
    on: bool = False

    def advance(self, dt: float, cfg: SimConfig) -> None:
        if dt <= 0:
            return
        t, sp, amb = self.temperature, self.setpoint, cfg.ambient_c
        if self.on and t < sp:
            # heating: approaches the setpoint, never exceeds it
            self.temperature = sp + (t - sp) * math.exp(-dt / cfg.tau_heat_s)
            return
        new = amb + (t - amb) * math.exp(-dt / cfg.tau_loss_s)
        if self.on and new < sp <= t:
            new = sp  # the thermostat resumes heating and holds the setpoint
        self.temperature = new

    @property
    def action(self) -> str:
        if not self.on:
            return "off"
        return "heating" if self.temperature < self.setpoint - 0.05 else "idle"


@dataclass
class _World:
    lights: dict[str, tuple[bool, float]] = field(default_factory=dict)  # on, brightness %
    living: _Thermal = field(default_factory=lambda: _Thermal(16.0))
    bedroom: _Thermal = field(default_factory=lambda: _Thermal(16.0))  # unheated room
    lock: str = "locked"
    lock_target: str = "locked"
    lock_done_at: float = 0.0
    cover_pos: float = 0.0
    cover_target: float = 0.0
    kettle_on_until: float | None = None


class VirtualHome:
    """The simulator adapter (``kind = "simulator"``, ``simulated = True``, ``real = False``)."""

    name = ADAPTER
    kind: AdapterKind = "simulator"
    simulated = True
    real = False

    def __init__(
        self, config: SimConfig | None = None, clock: Callable[[], float] = time.monotonic
    ) -> None:
        self.cfg = config or SimConfig()
        self._clock = clock
        self._lock = threading.Lock()
        self._w = _World(
            lights={"living_room.light": (False, 100.0), "hallway.light": (False, 100.0)},
            living=_Thermal(self.cfg.initial_c),
            bedroom=_Thermal(self.cfg.initial_c),
        )
        self._t = clock()

    # ---- port ------------------------------------------------------------------------------

    def describe(self) -> dict[str, object]:
        return {
            "name": self.name,
            "kind": self.kind,
            "simulated": True,
            "real": False,
            "notice": SIMULATION_NOTICE,
            "physics": {
                "ambient_c": self.cfg.ambient_c,
                "tau_heat_s": self.cfg.tau_heat_s,
                "tau_loss_s": self.cfg.tau_loss_s,
                "lock_transition_s": self.cfg.lock_transition_s,
                "cover_speed_pct_s": self.cfg.cover_speed_pct_s,
            },
        }

    def health(self) -> tuple[str, list[str]]:
        return "available", ["simulator (no physical devices)"]

    def network_host(self) -> str | None:
        return None

    def rooms(self) -> tuple[Room, ...]:
        return ROOMS

    def discover(self) -> list[Discovered]:
        return [Discovered(d, self.read(d)) for d in DEVICES]

    def read(self, device: Device) -> DeviceState:
        with self._lock:
            self._advance()
            return self._state(self._local(device))

    def apply(self, device: Device, command: Command) -> None:
        local = self._local(device)
        a, v = command.action, command.value
        with self._lock:
            self._advance()
            w, now = self._w, self._t
            if local in w.lights:
                _, level = w.lights[local]
                if a == "turn_on":
                    w.lights[local] = (True, level)
                elif a == "turn_off":
                    w.lights[local] = (False, level)
                elif a == "set_brightness" and v is not None:
                    w.lights[local] = (v > 0, v if v > 0 else level)
                else:
                    raise self._unsupported(device, a)
            elif local == "living_room.thermostat":
                if a == "turn_on":
                    w.living.on = True
                elif a == "turn_off":
                    w.living.on = False
                elif a == "set_setpoint" and v is not None:
                    w.living.setpoint = v
                else:
                    raise self._unsupported(device, a)
            elif local == "hallway.front_door":
                if a not in ("lock", "unlock"):
                    raise self._unsupported(device, a)
                target = "locked" if a == "lock" else "unlocked"
                if w.lock != target:
                    w.lock = "locking" if a == "lock" else "unlocking"
                    w.lock_target = target
                    w.lock_done_at = now + self.cfg.lock_transition_s
            elif local == "bedroom.blind":
                if a == "set_position" and v is not None:
                    w.cover_target = v
                elif a == "open":
                    w.cover_target = 100.0
                elif a == "close":
                    w.cover_target = 0.0
                else:
                    raise self._unsupported(device, a)
            elif local == "kitchen.kettle":
                if a == "turn_on":
                    w.kettle_on_until = now + self.cfg.kettle_boil_s
                elif a == "turn_off":
                    w.kettle_on_until = None
                else:
                    raise self._unsupported(device, a)
            else:
                raise self._unsupported(device, a)

    # ---- internals -------------------------------------------------------------------------

    @staticmethod
    def _unsupported(device: Device, action: str) -> HomeError:
        return HomeError("unsupported_command", f"{device.id} cannot {action}", status=422)

    @staticmethod
    def _local(device: Device) -> str:
        if device.adapter != ADAPTER or not any(
            d.external_id == device.external_id for d in DEVICES
        ):
            raise HomeError("unknown_device", f"{device.id} is not a simulator device", status=404)
        return device.external_id

    def _advance(self) -> None:
        now = self._clock()
        dt = now - self._t
        if dt <= 0:
            return
        w, cfg = self._w, self.cfg
        w.living.advance(dt, cfg)
        w.bedroom.advance(dt, cfg)
        if w.lock in ("locking", "unlocking") and now >= w.lock_done_at:
            w.lock = w.lock_target
        if w.cover_pos != w.cover_target:
            step = cfg.cover_speed_pct_s * dt
            delta = w.cover_target - w.cover_pos
            w.cover_pos = (
                w.cover_target if abs(delta) <= step else w.cover_pos + math.copysign(step, delta)
            )
        if w.kettle_on_until is not None and now >= w.kettle_on_until:
            w.kettle_on_until = None
        self._t = now

    def _state(self, local: str) -> DeviceState:
        w = self._w
        if local in w.lights:
            on, level = w.lights[local]
            if local == "living_room.light":
                return DeviceState(on=on, brightness_pct=level if on else 0.0)
            return DeviceState(on=on)
        if local == "living_room.thermostat":
            th = w.living
            return DeviceState(
                on=th.on,
                setpoint_c=th.setpoint,
                temperature_c=round(th.temperature, 3),
                hvac_action=th.action,
            )
        if local == "hallway.front_door":
            return DeviceState(lock=w.lock)
        if local == "bedroom.blind":
            if w.cover_pos != w.cover_target:
                cover = "opening" if w.cover_target > w.cover_pos else "closing"
            else:
                cover = "closed" if w.cover_pos == 0 else "open"
            return DeviceState(position_pct=round(w.cover_pos, 3), cover=cover)
        if local == "kitchen.kettle":
            on = w.kettle_on_until is not None
            return DeviceState(
                on=on, readings={"power": Reading(value=KETTLE_W if on else 0.0, unit="W")}
            )
        if local == "bedroom.sensor":
            return DeviceState(
                readings={
                    "temperature": Reading(value=round(w.bedroom.temperature, 3), unit="°C"),
                    "humidity": Reading(value=self.cfg.bedroom_humidity_pct, unit="%"),
                }
            )
        raise HomeError("unknown_device", f"{local} is not a simulator device", status=404)
