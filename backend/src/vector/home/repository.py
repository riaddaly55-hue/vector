"""SQLite storage for the device registry, state history, command log and automations.

The repository works on the connection of a ``Database`` unit of work, so every write shares the
store's transaction, lock and WAL file (tables from migration ``9001_home``; renumbered at
integration). Parameterised SQL only.
"""

from __future__ import annotations

import json
import sqlite3
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from vector.home.automations import Automation
from vector.home.model import Device, DeviceState, Room
from vector.persistence import Database

STATE_HISTORY_KEPT = 500  # per device


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="microseconds")


def _dumps(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


@dataclass(frozen=True)
class StateRow:
    device_id: str
    source: str
    state: DeviceState
    observed_at: str

    def public(self) -> dict[str, Any]:
        return {
            "device_id": self.device_id,
            "source": self.source,
            "state": self.state.public(),
            "observed_at": self.observed_at,
        }


@dataclass(frozen=True)
class CommandRow:
    id: str
    device_id: str
    execution_id: str
    actor: str
    command: dict[str, Any]
    outcome: str
    detail: dict[str, Any]
    simulated: bool
    automation_id: str | None
    created_at: str

    def public(self) -> dict[str, Any]:
        return {**self.__dict__}


class HomeRepo:
    def __init__(self, conn: sqlite3.Connection) -> None:
        self.conn = conn

    # ---- rooms -----------------------------------------------------------------------------

    def put_room(self, room: Room) -> None:
        self.conn.execute(
            "INSERT INTO home_room (id, name, created_at) VALUES (?, ?, ?)"
            " ON CONFLICT (id) DO UPDATE SET name = excluded.name",
            (room.id, room.name, _now()),
        )

    def rooms(self) -> list[Room]:
        rows = self.conn.execute("SELECT id, name FROM home_room ORDER BY id").fetchall()
        return [Room(id=r["id"], name=r["name"]) for r in rows]

    # ---- devices ---------------------------------------------------------------------------

    def put_device(self, device: Device) -> bool:
        """Insert or update; returns True when the device is new."""
        now = _now()
        existed = self.conn.execute(
            "SELECT 1 FROM home_device WHERE id = ?", (device.id,)
        ).fetchone()
        self.conn.execute(
            "INSERT INTO home_device (id, adapter, external_id, name, room_id, device_class,"
            " capabilities, safety, simulated, created_at, updated_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)"
            " ON CONFLICT (id) DO UPDATE SET name = excluded.name, room_id = excluded.room_id,"
            " device_class = excluded.device_class, capabilities = excluded.capabilities,"
            " safety = excluded.safety, simulated = excluded.simulated,"
            " updated_at = excluded.updated_at",
            (
                device.id,
                device.adapter,
                device.external_id,
                device.name,
                device.room_id,
                device.device_class.value,
                _dumps([c.model_dump(mode="json") for c in device.capabilities]),
                device.safety.value,
                int(device.simulated),
                now,
                now,
            ),
        )
        return existed is None

    def _device(self, r: sqlite3.Row) -> Device:
        return Device.model_validate(
            {
                "id": r["id"],
                "adapter": r["adapter"],
                "external_id": r["external_id"],
                "name": r["name"],
                "room_id": r["room_id"],
                "device_class": r["device_class"],
                "capabilities": json.loads(r["capabilities"]),
                "safety": r["safety"],
                "simulated": bool(r["simulated"]),
            }
        )

    def device(self, device_id: str) -> Device | None:
        r = self.conn.execute("SELECT * FROM home_device WHERE id = ?", (device_id,)).fetchone()
        return None if r is None else self._device(r)

    def devices(self, adapter: str | None = None) -> list[Device]:
        if adapter is None:
            rows = self.conn.execute("SELECT * FROM home_device ORDER BY id").fetchall()
        else:
            rows = self.conn.execute(
                "SELECT * FROM home_device WHERE adapter = ? ORDER BY id", (adapter,)
            ).fetchall()
        return [self._device(r) for r in rows]

    # ---- state history ---------------------------------------------------------------------

    def add_state(self, device_id: str, source: str, state: DeviceState) -> StateRow:
        at = _now()
        self.conn.execute(
            "INSERT INTO home_state (id, device_id, source, state, observed_at)"
            " VALUES (?, ?, ?, ?, ?)",
            (str(uuid.uuid4()), device_id, source, _dumps(state.model_dump(mode="json")), at),
        )
        self.conn.execute(
            "DELETE FROM home_state WHERE device_id = ? AND id NOT IN (SELECT id FROM home_state"
            " WHERE device_id = ? ORDER BY observed_at DESC LIMIT ?)",
            (device_id, device_id, STATE_HISTORY_KEPT),
        )
        return StateRow(device_id, source, state, at)

    def states(self, device_id: str, limit: int = 50) -> list[StateRow]:
        rows = self.conn.execute(
            "SELECT * FROM home_state WHERE device_id = ? ORDER BY observed_at DESC LIMIT ?",
            (device_id, max(1, min(limit, STATE_HISTORY_KEPT))),
        ).fetchall()
        return [
            StateRow(
                r["device_id"],
                r["source"],
                DeviceState.model_validate(json.loads(r["state"])),
                r["observed_at"],
            )
            for r in rows
        ]

    def latest_state(self, device_id: str) -> StateRow | None:
        found = self.states(device_id, 1)
        return found[0] if found else None

    # ---- commands --------------------------------------------------------------------------

    def add_command(
        self,
        *,
        device_id: str,
        execution_id: str,
        actor: str,
        command: dict[str, Any],
        outcome: str,
        detail: dict[str, Any],
        simulated: bool,
        automation_id: str | None,
    ) -> CommandRow:
        row = CommandRow(
            str(uuid.uuid4()),
            device_id,
            execution_id,
            actor,
            command,
            outcome,
            detail,
            simulated,
            automation_id,
            _now(),
        )
        self.conn.execute(
            "INSERT INTO home_command (id, device_id, execution_id, actor, command, outcome,"
            " detail, simulated, automation_id, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                row.id,
                device_id,
                execution_id,
                actor,
                _dumps(command),
                outcome,
                _dumps(detail),
                int(simulated),
                automation_id,
                row.created_at,
            ),
        )
        return row

    def commands(self, device_id: str | None = None, limit: int = 50) -> list[CommandRow]:
        limit = max(1, min(limit, 500))
        if device_id is None:
            rows = self.conn.execute(
                "SELECT * FROM home_command ORDER BY created_at DESC LIMIT ?", (limit,)
            ).fetchall()
        else:
            rows = self.conn.execute(
                "SELECT * FROM home_command WHERE device_id = ? ORDER BY created_at DESC LIMIT ?",
                (device_id, limit),
            ).fetchall()
        return [
            CommandRow(
                r["id"],
                r["device_id"],
                r["execution_id"],
                r["actor"],
                json.loads(r["command"]),
                r["outcome"],
                json.loads(r["detail"]),
                bool(r["simulated"]),
                r["automation_id"],
                r["created_at"],
            )
            for r in rows
        ]

    # ---- automations -----------------------------------------------------------------------

    def put_automation(self, automation: Automation) -> None:
        now = _now()
        self.conn.execute(
            "INSERT INTO home_automation (id, name, rule, created_at, updated_at)"
            " VALUES (?, ?, ?, ?, ?) ON CONFLICT (id) DO UPDATE SET name = excluded.name,"
            " rule = excluded.rule, updated_at = excluded.updated_at",
            (automation.id, automation.name, _dumps(automation.model_dump(mode="json")), now, now),
        )

    def automation(self, automation_id: str) -> Automation | None:
        r = self.conn.execute(
            "SELECT rule FROM home_automation WHERE id = ?", (automation_id,)
        ).fetchone()
        return None if r is None else Automation.model_validate(json.loads(r["rule"]))

    def automations(self) -> list[Automation]:
        rows = self.conn.execute("SELECT rule FROM home_automation ORDER BY id").fetchall()
        return [Automation.model_validate(json.loads(r["rule"])) for r in rows]

    def delete_automation(self, automation_id: str) -> bool:
        cur = self.conn.execute("DELETE FROM home_automation WHERE id = ?", (automation_id,))
        return cur.rowcount > 0


class HomeStore:
    """Transactions over the shared ``Database``."""

    def __init__(self, db: Database) -> None:
        self.db = db

    @contextmanager
    def write(self) -> Iterator[HomeRepo]:
        with self.db.transaction() as uow:
            yield HomeRepo(uow.conn)

    @contextmanager
    def read(self) -> Iterator[HomeRepo]:
        with self.db.read() as uow:
            yield HomeRepo(uow.conn)
