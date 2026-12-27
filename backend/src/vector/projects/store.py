"""Plans in the application's database (migration 0027), one for a project of the core table, so
that conversations and memory of the same project belong to it."""

from __future__ import annotations

import json
import uuid
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from vector.projects.plan import PlanError

MOST = 200
MAX_STATE = 3_000_000


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def _text(state: dict[str, Any]) -> str:
    text = json.dumps(state, ensure_ascii=False, allow_nan=False)
    if len(text) > MAX_STATE:
        raise PlanError("the project is too long: shorten notes, or start a second one")
    return text


class PlanStore:
    """``store`` is any object with ``transaction()`` and ``read()`` whose unit of work has the
    SQLite ``conn``."""

    def __init__(self, store: Any) -> None:
        self.store = store

    def create(self, name: str, state: dict[str, Any], actor: str) -> str:
        """A project and its plan. The name is free among the active projects."""
        name = " ".join(name.split())[:200]
        if not name:
            raise PlanError("a project needs a name")
        key, now = str(uuid.uuid4()), datetime.now(UTC).isoformat()
        with self.store.transaction() as uow:
            (n,) = uow.conn.execute("SELECT count(*) FROM project_plan").fetchone()
            if n >= MOST:
                raise PlanError(f"at most {MOST} projects have a plan")
            for (held,) in uow.conn.execute("SELECT name FROM project WHERE status = 'active'"):
                if held.casefold() == name.casefold():
                    raise PlanError("there is a project of this name")
            uow.conn.execute(
                "INSERT INTO project (id, name, description, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?)",
                (key, name, state["goal"], now, now),
            )
            uow.changes.append(entity="project", entity_id=key, op="insert", payload={"name": name})
            uow.conn.execute(
                "INSERT INTO project_plan (project_id, actor, state, updated_at, version) "
                "VALUES (?, ?, ?, ?, 1)",
                (key, actor, _text(state), _now()),
            )
        return key

    def get(self, project: str) -> tuple[str, dict[str, Any]]:
        with self.store.read() as uow:
            row = uow.conn.execute(
                "SELECT p.name, q.state FROM project_plan q JOIN project p ON p.id = q.project_id "
                "WHERE q.project_id = ?",
                (project,),
            ).fetchone()
        if row is None:
            raise PlanError("there is no such project")
        return str(row[0]), json.loads(row[1])

    def find(self, name: str) -> str:
        """The id for an id or a name; the only one when nothing is named."""
        rows = self.all()
        want = " ".join(name.split()).casefold()
        if not want:
            if len(rows) == 1:
                return str(rows[0]["id"])
            raise PlanError("there is no project yet" if not rows else
                            "which project? " + "; ".join(r["name"] for r in rows[:8]))  # fmt: skip
        for test in (
            lambda r: r["id"] == name.strip(),
            lambda r: r["name"].casefold() == want,
            lambda r: want in r["name"].casefold(),
        ):
            got = [r["id"] for r in rows if test(r)]
            if len(got) == 1:
                return str(got[0])
            if got:
                raise PlanError(f"{len(got)} projects are called like this: say more of the name")
        raise PlanError(f"there is no project {name[:60]!r}")

    def change(self, project: str, work: Callable[[dict[str, Any]], Any]
               ) -> tuple[str, dict[str, Any], Any]:  # fmt: skip
        """Read, change and write in one transaction. Nothing is kept when ``work`` refuses."""
        with self.store.transaction() as uow:
            row = uow.conn.execute(
                "SELECT p.name, q.state FROM project_plan q JOIN project p ON p.id = q.project_id "
                "WHERE q.project_id = ?",
                (project,),
            ).fetchone()
            if row is None:
                raise PlanError("there is no such project")
            state = json.loads(row[1])
            out = work(state)
            uow.conn.execute(
                "UPDATE project_plan SET state = ?, updated_at = ?, version = version + 1 "
                "WHERE project_id = ?",
                (_text(state), _now(), project),
            )
        return str(row[0]), state, out

    def delete(self, project: str) -> bool:
        """The project with its plan; conversations and memories of it stay."""
        with self.store.transaction() as uow:
            row = uow.conn.execute(
                "SELECT 1 FROM project_plan WHERE project_id = ?", (project,)
            ).fetchone()
            if row is None:
                return False
            uow.projects.delete(project)
            uow.changes.append(entity="project", entity_id=project, op="delete", payload={})
        return True

    def all(self) -> list[dict[str, Any]]:
        with self.store.read() as uow:
            rows = uow.conn.execute(
                "SELECT p.id, p.name, q.updated_at, "
                "(SELECT count(*) FROM json_each(q.state, '$.tasks') t "
                " WHERE json_extract(t.value, '$.status') != 'dropped'), "
                "(SELECT count(*) FROM json_each(q.state, '$.tasks') t "
                " WHERE json_extract(t.value, '$.status') = 'done') "
                "FROM project_plan q JOIN project p ON p.id = q.project_id "
                "WHERE p.status = 'active' ORDER BY q.updated_at DESC, p.id",
            ).fetchall()
        keys = ("id", "name", "updated_at", "tasks", "done")
        return [dict(zip(keys, r, strict=True)) for r in rows]
