"""Smart-home device model: rooms, devices, capabilities, typed states with units, commands,
safety classes and read-back verification rules (pure data, no I/O).

* A **capability** says what a device can do (``switch``, ``dimmer``, ``thermostat``, ``lock``,
  ``cover``, ``sensor``) with its range, step and unit. Every command is validated against the
  device's capabilities *before* anything is sent to an adapter.
* A **state** is typed: each field has a fixed unit (``brightness_pct`` and ``position_pct`` in
  %, temperatures in degrees Celsius); sensor readings carry their unit explicitly.
* The **safety class** decides how much Guardian control a command needs. Lights are ``low``;
  locks, heating, covers, switches/outlets and appliances are ``high``. A device's safety can be
  raised by the owner but never lowered below its class default.
"""

from __future__ import annotations

import math
from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

ID_PATTERN = r"^[a-z0-9][a-z0-9_.:-]{0,119}$"
ROOM_PATTERN = r"^[a-z0-9][a-z0-9_-]{0,63}$"

SIMULATION_NOTICE = (
    "SIMULATED: this device belongs to the virtual home simulator. No physical device exists "
    "and nothing in the real world was read or changed."
)


class HomeError(Exception):
    """A structured smart-home failure (never carries a credential)."""

    def __init__(self, code: str, message: str, *, status: int = 400, **detail: Any) -> None:
        super().__init__(message)
        self.code, self.message, self.status, self.detail = code, message, status, detail

    def to_dict(self) -> dict[str, Any]:
        return {"code": self.code, "message": self.message, **self.detail}


class DeviceClass(StrEnum):
    LIGHT = "light"
    SWITCH = "switch"
    OUTLET = "outlet"
    APPLIANCE = "appliance"
    THERMOSTAT = "thermostat"
    HEATER = "heater"
    LOCK = "lock"
    COVER = "cover"
    SENSOR = "sensor"


class Safety(StrEnum):
    LOW = "low"
    HIGH = "high"


# Lights (and read-only sensors) are low risk; anything that secures the home, produces heat,
# moves, or switches an unknown load is high risk.
DEFAULT_SAFETY: dict[DeviceClass, Safety] = {
    DeviceClass.LIGHT: Safety.LOW,
    DeviceClass.SENSOR: Safety.LOW,
    DeviceClass.SWITCH: Safety.HIGH,
    DeviceClass.OUTLET: Safety.HIGH,
    DeviceClass.APPLIANCE: Safety.HIGH,
    DeviceClass.THERMOSTAT: Safety.HIGH,
    DeviceClass.HEATER: Safety.HIGH,
    DeviceClass.LOCK: Safety.HIGH,
    DeviceClass.COVER: Safety.HIGH,
}

Unit = Literal["°C", "%", "W", "kWh", "lx", "ppm", "hPa"]
CapabilityKind = Literal["switch", "dimmer", "thermostat", "lock", "cover", "sensor"]
LockState = Literal["locked", "unlocked", "locking", "unlocking", "jammed", "open"]
CoverState = Literal["open", "closed", "opening", "closing", "stopped"]
HvacAction = Literal["heating", "idle", "off"]
Action = Literal[
    "turn_on",
    "turn_off",
    "set_brightness",
    "set_setpoint",
    "lock",
    "unlock",
    "set_position",
    "open",
    "close",
]

# plausible physical bounds per unit (a reading outside them is rejected as malformed)
UNIT_BOUNDS: dict[str, tuple[float, float]] = {
    "°C": (-60.0, 120.0),
    "%": (0.0, 100.0),
    "W": (0.0, 100_000.0),
    "kWh": (0.0, 1e9),
    "lx": (0.0, 200_000.0),
    "ppm": (0.0, 100_000.0),
    "hPa": (300.0, 1200.0),
}


class _M(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Capability(_M):
    kind: CapabilityKind
    min: float | None = None
    max: float | None = None
    step: float | None = Field(default=None, gt=0)
    unit: Unit | None = None
    positionable: bool = True  # covers only: False when the cover only opens and closes
    readings: tuple[str, ...] = ()  # sensors only: reading names it reports

    @model_validator(mode="after")
    def _check(self) -> Capability:
        k = self.kind
        if k in ("dimmer", "cover"):
            if self.unit not in (None, "%"):
                raise ValueError(f"{k} is expressed in %")
            lo, hi = self.min if self.min is not None else 0.0, self.max if self.max else 100.0
            if not 0.0 <= lo < hi <= 100.0:
                raise ValueError(f"{k} range must lie within 0..100 %")
        elif k == "thermostat":
            if self.unit not in (None, "°C"):
                raise ValueError("thermostat setpoints are expressed in °C")
            if self.min is None or self.max is None:
                raise ValueError("a thermostat needs a setpoint range")
            if not -10.0 <= self.min < self.max <= 40.0:
                raise ValueError("thermostat range must lie within -10..40 °C")
        elif self.min is not None or self.max is not None or self.step is not None:
            raise ValueError(f"{k} has no numeric range")
        if self.readings and k != "sensor":
            raise ValueError("only sensors report readings")
        return self

    @property
    def low(self) -> float:
        return self.min if self.min is not None else 0.0

    @property
    def high(self) -> float:
        return self.max if self.max is not None else 100.0


class Reading(_M):
    value: float | bool
    unit: Unit | None = None

    @model_validator(mode="after")
    def _check(self) -> Reading:
        if isinstance(self.value, bool):
            if self.unit is not None:
                raise ValueError("a binary reading has no unit")
            return self
        if self.unit is None:
            raise ValueError("a numeric reading needs a unit")
        if not math.isfinite(self.value):
            raise ValueError("reading must be finite")
        lo, hi = UNIT_BOUNDS[self.unit]
        if not lo <= self.value <= hi:
            raise ValueError(f"reading {self.value} {self.unit} outside {lo}..{hi}")
        return self


class DeviceState(_M):
    """What a device reported. Fields not supported by a device stay ``None``."""

    available: bool = True
    on: bool | None = None
    brightness_pct: float | None = Field(default=None, ge=0, le=100)
    setpoint_c: float | None = Field(default=None, ge=-10, le=40)
    temperature_c: float | None = Field(default=None, ge=-60, le=120)
    hvac_action: HvacAction | None = None
    lock: LockState | None = None
    position_pct: float | None = Field(default=None, ge=0, le=100)
    cover: CoverState | None = None
    readings: dict[str, Reading] = Field(default_factory=dict, max_length=32)

    @field_validator("readings")
    @classmethod
    def _names(cls, v: dict[str, Reading]) -> dict[str, Reading]:
        for name in v:
            if not name or len(name) > 40 or not name.replace("_", "").isalnum():
                raise ValueError(f"invalid reading name {name!r}")
        return v

    def public(self) -> dict[str, Any]:
        return self.model_dump(mode="json", exclude_none=True)


class Room(_M):
    id: str = Field(pattern=ROOM_PATTERN)
    name: str = Field(min_length=1, max_length=80)


class Device(_M):
    id: str = Field(pattern=ID_PATTERN)
    adapter: str = Field(pattern=r"^[a-z_]{1,32}$")
    external_id: str = Field(min_length=1, max_length=255)
    name: str = Field(min_length=1, max_length=120)
    room_id: str | None = Field(default=None, pattern=ROOM_PATTERN)
    device_class: DeviceClass
    capabilities: tuple[Capability, ...] = Field(min_length=1, max_length=8)
    safety: Safety = Safety.LOW
    simulated: bool = False

    @model_validator(mode="after")
    def _check(self) -> Device:
        kinds = [c.kind for c in self.capabilities]
        if len(kinds) != len(set(kinds)):
            raise ValueError("a capability kind may appear only once per device")
        # never below the class default
        if DEFAULT_SAFETY[self.device_class] is Safety.HIGH and self.safety is Safety.LOW:
            object.__setattr__(self, "safety", Safety.HIGH)
        return self

    def capability(self, kind: str) -> Capability | None:
        return next((c for c in self.capabilities if c.kind == kind), None)

    def public(self) -> dict[str, Any]:
        out = self.model_dump(mode="json")
        out["controllable"] = any(c.kind != "sensor" for c in self.capabilities)
        if self.simulated:
            out["simulation_notice"] = SIMULATION_NOTICE
        return out


class Command(_M):
    action: Action
    value: float | None = None

    def public(self) -> dict[str, Any]:
        return self.model_dump(mode="json", exclude_none=True)


NEEDS: dict[str, CapabilityKind] = {
    "turn_on": "switch",
    "turn_off": "switch",
    "set_brightness": "dimmer",
    "set_setpoint": "thermostat",
    "lock": "lock",
    "unlock": "lock",
    "set_position": "cover",
    "open": "cover",
    "close": "cover",
}
WITH_VALUE = frozenset({"set_brightness", "set_setpoint", "set_position"})


def validate_command(device: Device, command: Command) -> Command:
    """The command, normalised (``open``/``close`` on a positionable cover keep their action;
    values are checked against range and step). Raises ``HomeError`` when the device cannot do
    it."""
    kind = NEEDS[command.action]
    cap = device.capability(kind)
    if cap is None:
        raise HomeError(
            "unsupported_command",
            f"{device.id} ({device.device_class.value}) has no {kind} capability for "
            f"{command.action}",
            status=422,
        )
    if command.action in WITH_VALUE:
        v = command.value
        if v is None or not math.isfinite(v):
            raise HomeError("invalid_value", f"{command.action} needs a finite value", status=422)
        unit = "°C" if kind == "thermostat" else "%"
        if not cap.low <= v <= cap.high:
            raise HomeError(
                "out_of_range",
                f"{v:g} {unit} is outside {cap.low:g}..{cap.high:g} {unit} for {device.id}",
                status=422,
            )
        if cap.step:
            steps = (v - cap.low) / cap.step
            if abs(steps - round(steps)) > 1e-6:
                raise HomeError(
                    "invalid_step",
                    f"{v:g} {unit} is not a multiple of the {cap.step:g} {unit} step",
                    status=422,
                )
        if kind == "cover" and not cap.positionable:
            raise HomeError("unsupported_command", f"{device.id} only opens and closes", status=422)
        return Command(action=command.action, value=float(v))
    if command.value is not None:
        raise HomeError("invalid_value", f"{command.action} takes no value", status=422)
    return command


def risk_class(device: Device, *, real: bool) -> Safety:
    """``high`` for any real device and for high-risk classes on the simulator."""
    return Safety.HIGH if real else device.safety


TOLERANCE = {"brightness_pct": 1.0, "position_pct": 1.0, "setpoint_c": 0.3}


def verify(device: Device, command: Command, state: DeviceState) -> tuple[bool, str]:
    """Whether ``state`` (read back from the device) shows the command took effect."""
    if not state.available:
        return False, "the device reports itself unavailable"
    a, v = command.action, command.value

    def near(field: str, got: float | None, want: float) -> tuple[bool, str]:
        if got is None:
            return False, f"the device did not report {field}"
        ok = abs(got - want) <= TOLERANCE[field]
        return ok, f"{field} = {got:g} (wanted {want:g})"

    if a == "turn_on":
        return state.on is True, f"on = {state.on}"
    if a == "turn_off":
        return state.on is False, f"on = {state.on}"
    if a == "set_brightness":
        assert v is not None
        if v == 0:
            return state.on is False or (state.brightness_pct or 0) == 0, f"on = {state.on}"
        ok, why = near("brightness_pct", state.brightness_pct, v)
        return ok and state.on is not False, why
    if a == "set_setpoint":
        assert v is not None
        return near("setpoint_c", state.setpoint_c, v)
    if a in ("lock", "unlock"):
        want = "locked" if a == "lock" else "unlocked"
        return state.lock == want, f"lock = {state.lock}"
    cap = device.capability("cover")
    target = v if a == "set_position" else (100.0 if a == "open" else 0.0)
    assert target is not None
    if cap is not None and cap.positionable:
        return near("position_pct", state.position_pct, target)
    want_cover = "open" if a == "open" else "closed"
    return state.cover == want_cover, f"cover = {state.cover}"
