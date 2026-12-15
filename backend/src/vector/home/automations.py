"""Automation rules: a trigger and a list of device actions (pure data and evaluation).

**There is no scheduler.** ``SCHEDULER_ENABLED`` is ``False`` and nothing in V.E.C.T.O.R. runs an
automation on its own. A rule can be

* stored and listed,
* *evaluated* (does its trigger match the current states/time? — a read-only answer), and
* *run on request*: each action is proposed as a ``home.command`` tool execution carrying the
  automation id, which adds the ``home.automation`` capability (R4). Guardian therefore asks the
  owner for **every** action of every run, whatever the device.

Turning on unattended execution would need a design decision (standing approvals) that does not
exist yet; see docs/smart-home.md.
"""

from __future__ import annotations

import re
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from vector.home.model import ID_PATTERN, Command, DeviceState

SCHEDULER_ENABLED = False

StateField = Literal[
    "on", "lock", "temperature_c", "setpoint_c", "position_pct", "brightness_pct", "cover"
]


class _M(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Trigger(_M):
    kind: Literal["manual", "time", "state"]
    at: str | None = None  # "HH:MM" local time, kind = time
    device_id: str | None = Field(default=None, pattern=ID_PATTERN)
    field: StateField | None = None
    op: Literal["eq", "lt", "gt"] = "eq"
    value: float | bool | str | None = None

    @model_validator(mode="after")
    def _check(self) -> Trigger:
        if self.kind == "time" and (
            not self.at or not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", self.at)
        ):
            raise ValueError("a time trigger needs at = 'HH:MM'")
        if self.kind == "state":
            if not self.device_id or self.field is None or self.value is None:
                raise ValueError("a state trigger needs device_id, field and value")
            if self.op in ("lt", "gt") and not isinstance(self.value, int | float):
                raise ValueError("lt/gt compare numbers only")
        return self


class AutomationAction(_M):
    device_id: str = Field(pattern=ID_PATTERN)
    command: Command


class AutomationSpec(_M):
    name: str = Field(min_length=1, max_length=120)
    trigger: Trigger
    actions: tuple[AutomationAction, ...] = Field(min_length=1, max_length=10)


class Automation(AutomationSpec):
    id: str = Field(pattern=r"^auto-[a-f0-9]{8,32}$")


def trigger_matches(trigger: Trigger, states: dict[str, DeviceState], now: datetime) -> bool:
    """Whether the trigger holds now (read-only; never runs anything)."""
    if trigger.kind == "manual":
        return False
    if trigger.kind == "time":
        return now.strftime("%H:%M") == trigger.at
    assert trigger.device_id is not None and trigger.field is not None
    st = states.get(trigger.device_id)
    if st is None:
        return False
    got = getattr(st, trigger.field)
    if got is None:
        return False
    want = trigger.value
    if trigger.op == "eq":
        return bool(got == want)
    if isinstance(got, bool) or not isinstance(got, int | float):
        return False
    assert isinstance(want, int | float)
    return got < want if trigger.op == "lt" else got > want
