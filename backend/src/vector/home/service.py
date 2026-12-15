"""Home service: registry, reads, command execution with read-back verification, automations.

This service is **not** an authorization point and has no public way to run a command on its
own initiative: commands reach it only from the ``home.command`` tool handler, i.e. after the
ToolService pipeline (schema validation, scope resolution, Guardian decision and, when Guardian
asks, the owner's approval). ``command_scopes`` tells that pipeline which Guardian capabilities a
command needs:

* ``home.control`` (R1) scoped ``<adapter>:<device id>`` — always;
* ``home.control_sensitive`` (R4: always approval) — every real device, and every high-risk
  device class on the simulator (locks, heating, covers, switches, appliances);
* ``home.automation`` (R4) — when the command is an action of a stored automation;
* ``net.fetch`` (R2) on the hub's host — when the adapter talks to the network.

After a command, the device is read back until the expected state appears or the verification
window passes: the result is ``verified`` or ``unverified`` (never assumed).
"""

from __future__ import annotations

import asyncio
import secrets
import time
from collections.abc import Awaitable, Callable, Sequence
from datetime import datetime
from typing import Any

from vector.guardian.audit import AuditLog
from vector.home.adapters import HomeAdapter
from vector.home.automations import (
    SCHEDULER_ENABLED,
    Automation,
    AutomationSpec,
    trigger_matches,
)
from vector.home.model import (
    DEFAULT_SAFETY,
    SIMULATION_NOTICE,
    Command,
    Device,
    DeviceState,
    HomeError,
    Safety,
    risk_class,
    validate_command,
    verify,
)
from vector.home.repository import HomeStore
from vector.home.simulator import VirtualHome

Sleep = Callable[[float], Awaitable[None]]
SYSTEM = "system:home"


class HomeService:
    def __init__(
        self,
        store: HomeStore,
        adapters: Sequence[HomeAdapter],
        *,
        audit: AuditLog | None = None,
        sleep: Sleep = asyncio.sleep,
        verify_timeout_s: float = 6.0,
        verify_interval_s: float = 0.25,
    ) -> None:
        self.store = store
        self.adapters: dict[str, HomeAdapter] = {a.name: a for a in adapters}
        self.audit = audit
        self._sleep = sleep
        self.verify_timeout_s = verify_timeout_s
        self.verify_interval_s = verify_interval_s

    # ---- registry --------------------------------------------------------------------------

    def bootstrap(self) -> int:
        """Register the simulator's rooms and devices (local, no device is changed). Owner
        edits (room, raised safety, name) of devices already registered are kept."""
        sim = self.adapters.get("simulator")
        if not isinstance(sim, VirtualHome):
            return 0
        added = 0
        found = sim.discover()
        with self.store.write() as repo:
            for room in sim.rooms():
                repo.put_room(room)
            for item in found:
                if repo.device(item.device.id) is None:
                    repo.put_device(item.device)
                    repo.add_state(item.device.id, "read", item.state)
                    added += 1
        return added

    def device(self, device_id: str) -> Device:
        with self.store.read() as repo:
            d = repo.device(device_id)
        if d is None:
            raise HomeError("unknown_device", f"no device {device_id!r} is registered", status=404)
        return d

    def adapter_for(self, device: Device) -> HomeAdapter:
        a = self.adapters.get(device.adapter)
        if a is None:
            raise HomeError(
                "adapter_unavailable",
                f"the {device.adapter} adapter is not configured",
                status=503,
            )
        return a

    def adapter_info(self) -> list[dict[str, Any]]:
        out = []
        for a in self.adapters.values():
            state, reasons = a.health()
            out.append({**a.describe(), "health": state, "reasons": reasons})
        return out

    def list_devices(self) -> dict[str, Any]:
        """The registry with the last stored state of each device (no device is contacted)."""
        with self.store.read() as repo:
            devices = repo.devices()
            rooms = repo.rooms()
            latest = {d.id: repo.latest_state(d.id) for d in devices}
        items = []
        for d in devices:
            row = latest[d.id]
            items.append(
                {
                    **d.public(),
                    "real": self._real(d),
                    "last_state": row.state.public() if row else None,
                    "last_observed_at": row.observed_at if row else None,
                }
            )
        return {
            **mark(any(d.simulated for d in devices)),
            "rooms": [r.model_dump() for r in rooms],
            "devices": items,
            "adapters": self.adapter_info(),
        }

    def update_device(
        self,
        device_id: str,
        *,
        actor: str,
        name: str | None = None,
        room_id: str | None = None,
        safety: Safety | None = None,
    ) -> Device:
        """Owner metadata: name, room, and safety — which may only be **raised**."""
        if not actor.startswith("user:"):
            raise HomeError("forbidden", "only the owner can edit devices", status=403)
        current = self.device(device_id)
        if safety is Safety.LOW and (
            current.safety is Safety.HIGH or DEFAULT_SAFETY[current.device_class] is Safety.HIGH
        ):
            raise HomeError(
                "safety_lowering_refused",
                "a device's safety class can be raised but never lowered",
                status=409,
            )
        with self.store.write() as repo:
            if room_id is not None and room_id not in {r.id for r in repo.rooms()}:
                raise HomeError("unknown_room", f"no room {room_id!r}", status=404)
            updated = current.model_copy(
                update={
                    "name": name or current.name,
                    "room_id": room_id if room_id is not None else current.room_id,
                    "safety": safety or current.safety,
                }
            )
            updated = Device.model_validate(updated.model_dump())
            repo.put_device(updated)
        self._audit(
            actor,
            "home.device.update",
            "ok",
            {"device_id": device_id, "safety": updated.safety.value, "room_id": updated.room_id},
        )
        return updated

    def _real(self, device: Device) -> bool:
        a = self.adapters.get(device.adapter)
        return not device.simulated if a is None else a.real

    # ---- Guardian scopes -------------------------------------------------------------------

    def plan(self, device_id: str, command: Command) -> tuple[Device, Command, HomeAdapter]:
        device = self.device(device_id)
        adapter = self.adapter_for(device)
        return device, validate_command(device, command), adapter

    def command_scopes(
        self, device_id: str, command: Command, automation_id: str | None = None
    ) -> list[tuple[str, str | None]]:
        device, _, adapter = self.plan(device_id, command)
        scope = f"{device.adapter}:{device.id}"
        caps: list[tuple[str, str | None]] = [("home.control", scope)]
        if risk_class(device, real=adapter.real) is Safety.HIGH:
            caps.append(("home.control_sensitive", scope))
        if automation_id is not None:
            caps.append(("home.automation", automation_id))
        host = adapter.network_host()
        if host:
            caps.append(("net.fetch", host))
        return caps

    def read_scopes(
        self, device_ids: Sequence[str] | None, *, refresh: bool
    ) -> list[tuple[str, str | None]]:
        caps: list[tuple[str, str | None]] = [("home.read", "registry")]
        if device_ids:
            names = {self.device(i).adapter for i in device_ids}
        elif refresh:
            names = set(self.adapters)
        else:
            names = set()
        for name in sorted(names):
            a = self.adapters.get(name)
            host = a.network_host() if a else None
            if host:
                caps.append(("net.fetch", host))
        return caps

    # ---- reads (called from tool handlers) -------------------------------------------------

    async def refresh(self, adapter: str | None = None) -> dict[str, Any]:
        """Discover devices from the adapters and record their states."""
        names = [adapter] if adapter else list(self.adapters)
        report: dict[str, Any] = {}
        for name in names:
            a = self.adapters.get(name)
            if a is None:
                raise HomeError("adapter_unavailable", f"no adapter {name!r}", status=503)
            found = await asyncio.to_thread(a.discover)
            added = 0
            with self.store.write() as repo:
                for item in found:
                    known = repo.device(item.device.id)
                    dev = item.device
                    if known is not None:  # keep the owner's room, name and raised safety
                        dev = Device.model_validate(
                            {
                                **dev.model_dump(),
                                "name": known.name,
                                "room_id": known.room_id,
                                "safety": Safety.HIGH
                                if Safety.HIGH in (known.safety, dev.safety)
                                else Safety.LOW,
                            }
                        )
                    added += int(repo.put_device(dev))
                    repo.add_state(dev.id, "read", item.state)
            report[name] = {"devices": len(found), "added": added, "simulated": a.simulated}
        return report

    async def status(self, device_ids: Sequence[str]) -> list[dict[str, Any]]:
        out = []
        for device_id in device_ids:
            d = self.device(device_id)
            a = self.adapter_for(d)
            state = await asyncio.to_thread(a.read, d)
            with self.store.write() as repo:
                row = repo.add_state(d.id, "read", state)
            out.append(
                {
                    "device": d.public(),
                    "state": state.public(),
                    "observed_at": row.observed_at,
                    "simulated": d.simulated,
                    "real": a.real,
                }
            )
        return out

    # ---- commands (called only by the home.command tool handler) --------------------------

    async def execute_command(
        self,
        device_id: str,
        command: Command,
        *,
        execution_id: str,
        actor: str,
        automation_id: str | None = None,
    ) -> dict[str, Any]:
        device, cmd, adapter = self.plan(device_id, command)  # validated again before sending
        base = {
            "device_id": device.id,
            "adapter": adapter.name,
            "action": cmd.action,
            "execution_id": execution_id,
            "simulated": device.simulated,
            "automation_id": automation_id,
        }
        before = await asyncio.to_thread(adapter.read, device)
        with self.store.write() as repo:
            repo.add_state(device.id, "before", before)
        try:
            await asyncio.to_thread(adapter.apply, device, cmd)
        except HomeError as exc:
            with self.store.write() as repo:
                repo.add_command(
                    device_id=device.id,
                    execution_id=execution_id,
                    actor=actor,
                    command=cmd.public(),
                    outcome="failed",
                    detail={"error": exc.code},
                    simulated=device.simulated,
                    automation_id=automation_id,
                )
            self._audit(actor, "home.device.command", "failed", {**base, "error": exc.code})
            raise
        verified, detail, after, attempts = await self._verify(device, cmd, adapter)
        outcome = "verified" if verified else "unverified"
        with self.store.write() as repo:
            repo.add_state(device.id, "verify", after)
            repo.add_command(
                device_id=device.id,
                execution_id=execution_id,
                actor=actor,
                command=cmd.public(),
                outcome=outcome,
                detail={"verification": detail, "attempts": attempts},
                simulated=device.simulated,
                automation_id=automation_id,
            )
        self._audit(actor, "home.device.command", outcome, {**base, "attempts": attempts})
        return {
            **mark(device.simulated),
            "device": device.public(),
            "adapter": adapter.name,
            "real": adapter.real,
            "command": cmd.public(),
            "before": before.public(),
            "after": after.public(),
            "verification": outcome,
            "verification_detail": detail,
            "verification_attempts": attempts,
            "automation_id": automation_id,
        }

    async def _verify(
        self, device: Device, cmd: Command, adapter: HomeAdapter
    ) -> tuple[bool, str, DeviceState, int]:
        deadline = time.monotonic() + self.verify_timeout_s
        attempts = 0
        waited = 0.0
        while True:
            attempts += 1
            state = await asyncio.to_thread(adapter.read, device)
            ok, why = verify(device, cmd, state)
            if ok:
                return True, why, state, attempts
            if time.monotonic() >= deadline or waited >= self.verify_timeout_s:
                return False, f"not confirmed after {attempts} read(s): {why}", state, attempts
            await self._sleep(self.verify_interval_s)
            waited += self.verify_interval_s

    # ---- history ---------------------------------------------------------------------------

    def history(self, device_id: str, limit: int = 50) -> dict[str, Any]:
        d = self.device(device_id)
        with self.store.read() as repo:
            states = [s.public() for s in repo.states(device_id, limit)]
            commands = [c.public() for c in repo.commands(device_id, limit)]
        return {**mark(d.simulated), "device": d.public(), "states": states, "commands": commands}

    def commands(self, limit: int = 50) -> dict[str, Any]:
        with self.store.read() as repo:
            rows = [c.public() for c in repo.commands(None, limit)]
        return {**mark(any(r["simulated"] for r in rows)), "commands": rows}

    # ---- automations -----------------------------------------------------------------------

    def create_automation(self, spec: AutomationSpec, *, actor: str) -> Automation:
        if not actor.startswith("user:"):
            raise HomeError("forbidden", "only the owner can define automations", status=403)
        for action in spec.actions:  # every action must be valid for its device now
            self.plan(action.device_id, action.command)
        auto = Automation(id=f"auto-{secrets.token_hex(8)}", **spec.model_dump())
        with self.store.write() as repo:
            repo.put_automation(auto)
        self._audit(actor, "home.automation.create", "ok", {"automation_id": auto.id})
        return auto

    def automation(self, automation_id: str) -> Automation:
        with self.store.read() as repo:
            a = repo.automation(automation_id)
        if a is None:
            raise HomeError("not_found", f"no automation {automation_id!r}", status=404)
        return a

    def automations(self) -> list[Automation]:
        with self.store.read() as repo:
            return repo.automations()

    def delete_automation(self, automation_id: str, *, actor: str) -> bool:
        if not actor.startswith("user:"):
            raise HomeError("forbidden", "only the owner can delete automations", status=403)
        with self.store.write() as repo:
            gone = repo.delete_automation(automation_id)
        self._audit(
            actor,
            "home.automation.delete",
            "ok" if gone else "not_found",
            {"automation_id": automation_id},
        )
        return gone

    def evaluate_automation(self, automation_id: str, now: datetime) -> dict[str, Any]:
        """Read-only: would the trigger fire on the last stored states? Runs nothing."""
        auto = self.automation(automation_id)
        states: dict[str, DeviceState] = {}
        if auto.trigger.device_id:
            with self.store.read() as repo:
                row = repo.latest_state(auto.trigger.device_id)
            if row is not None:
                states[auto.trigger.device_id] = row.state
        return {
            "automation_id": auto.id,
            "trigger_matches": trigger_matches(auto.trigger, states, now),
            "scheduler_enabled": SCHEDULER_ENABLED,
            "note": "evaluation only: automations never run by themselves; running one proposes "
            "each action for the owner's approval",
        }

    # ---- audit -----------------------------------------------------------------------------

    def _audit(self, actor: str, action: str, outcome: str, payload: dict[str, Any]) -> None:
        if self.audit is not None:
            self.audit.append(actor, action, outcome, payload)


def mark(simulated: bool) -> dict[str, Any]:
    """The simulation marker every response carries."""
    out: dict[str, Any] = {"simulated": simulated}
    if simulated:
        out["simulation_notice"] = SIMULATION_NOTICE
    return out
