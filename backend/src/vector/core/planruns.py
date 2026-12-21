"""Durable plan runs: a model-planned engine mission as a row that survives a restart.

The Core saves the plan report after every step (``core_plan_run``, migration 0024). A run that
paused for the owner's approval resumes from that step once Guardian's approval is granted and
the held call has run; completed steps keep their outputs and are never re-run. A run that was
executing when the process stopped is marked ``interrupted`` at start-up and can be resumed the
same way (from its first step without an output).
"""

from __future__ import annotations

import json
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from vector.core.toolplanner import ModelCall, PlanReport, StepRun

OPEN = frozenset({"running", "awaiting_approval", "interrupted"})


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="microseconds")


def report_data(report: PlanReport) -> dict[str, Any]:
    d = report.to_dict(with_outputs=True)
    d["replies"] = report.replies[-3:]
    return d


def report_from(data: dict[str, Any]) -> PlanReport:
    """Rebuild a plan report saved by :func:`report_data`."""
    r = PlanReport(mission=str(data.get("mission") or ""), language=data.get("language") or "en")
    r.status = str(data.get("status") or "planned")
    r.plan = data.get("plan")
    r.valid = bool(data.get("valid"))
    r.validation_errors = list(data.get("validation_errors") or [])
    r.rounds = list(data.get("rounds") or [])
    r.replies = list(data.get("replies") or [])
    r.model_calls = [ModelCall(**c) for c in data.get("model_calls") or []]
    r.steps = [StepRun(**s) for s in data.get("steps") or []]
    r.retried = [StepRun(**s) for s in data.get("retried") or []]
    r.checks = list(data.get("checks") or [])
    r.path_fixes = list(data.get("path_fixes") or [])
    r.context = list(data.get("context") or [])
    r.memory_inputs = list(data.get("memory_inputs") or [])
    r.review = data.get("review")
    r.outputs_seen = bool(data.get("outputs_seen"))
    r.verified = bool(data.get("verified"))
    r.answer = str(data.get("answer") or "")
    r.plan_latency_s = float(data.get("plan_latency_s") or 0.0)
    r.execute_latency_s = float(data.get("execute_latency_s") or 0.0)
    r.outputs = dict(data.get("outputs") or {})
    return r


@dataclass
class PlanRun:
    id: str
    conversation_id: str
    task_id: str
    request_id: str
    objective: str
    status: str
    paused_execution_id: str | None = None
    data: dict[str, Any] = field(default_factory=dict)
    created_at: str = field(default_factory=_now)
    updated_at: str = field(default_factory=_now)

    @staticmethod
    def new(conversation_id: str, task_id: str, request_id: str, objective: str) -> PlanRun:
        return PlanRun(
            id=f"plan-{uuid.uuid4().hex[:16]}",
            conversation_id=conversation_id,
            task_id=task_id,
            request_id=request_id,
            objective=objective[:2000],
            status="running",
        )

    def public(self) -> dict[str, Any]:
        """What the HUD shows: everything but the raw step outputs (which can be large)."""
        d = {k: v for k, v in self.data.items() if k not in ("outputs", "replies")}
        steps = d.get("steps") or []
        planned = (d.get("plan") or {}).get("steps") or []
        return {
            "id": self.id,
            "conversation_id": self.conversation_id,
            "task_id": self.task_id,
            "request_id": self.request_id,
            "objective": self.objective,
            "status": self.status,
            "paused_execution_id": self.paused_execution_id,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "progress": {
                "done": sum(1 for s in steps if s.get("status") == "completed"),
                "total": len(planned),
            },
            "report": d,
        }


_SELECT = (
    "SELECT id, conversation_id, task_id, request_id, objective, status, paused_execution_id,"
    " data, created_at, updated_at FROM core_plan_run"
)
_Q_GET = _SELECT + " WHERE id = ?"
_Q_BY_EXECUTION = _SELECT + " WHERE paused_execution_id = ? ORDER BY updated_at DESC LIMIT 1"
_Q_BY_CONVERSATION = _SELECT + " WHERE conversation_id = ? ORDER BY created_at DESC LIMIT ?"
_Q_RECENT = _SELECT + " ORDER BY created_at DESC LIMIT ?"


class PlanRuns:
    """``core_plan_run`` rows over the shared store's transactions (parameterised SQL)."""

    def __init__(self, store: Any) -> None:
        self.store = store

    def save(self, run: PlanRun) -> PlanRun:
        run.updated_at = _now()
        with self.store.transaction() as uow:
            uow.conn.execute(
                "INSERT INTO core_plan_run (id, conversation_id, task_id, request_id, objective,"
                " status, paused_execution_id, data, created_at, updated_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)"
                " ON CONFLICT (id) DO UPDATE SET status = excluded.status,"
                " paused_execution_id = excluded.paused_execution_id, data = excluded.data,"
                " updated_at = excluded.updated_at",
                (
                    run.id,
                    run.conversation_id,
                    run.task_id,
                    run.request_id,
                    run.objective,
                    run.status,
                    run.paused_execution_id,
                    json.dumps(run.data, ensure_ascii=False, default=str),
                    run.created_at,
                    run.updated_at,
                ),
            )
        return run

    @staticmethod
    def _row(r: Any) -> PlanRun:
        return PlanRun(
            id=r[0],
            conversation_id=r[1],
            task_id=r[2],
            request_id=r[3],
            objective=r[4],
            status=r[5],
            paused_execution_id=r[6],
            data=json.loads(r[7] or "{}"),
            created_at=r[8],
            updated_at=r[9],
        )

    def get(self, run_id: str) -> PlanRun | None:
        with self.store.read() as uow:
            row = uow.conn.execute(_Q_GET, (run_id,)).fetchone()
        return self._row(row) if row else None

    def by_execution(self, execution_id: str) -> PlanRun | None:
        with self.store.read() as uow:
            row = uow.conn.execute(
                _Q_BY_EXECUTION,
                (execution_id,),
            ).fetchone()
        return self._row(row) if row else None

    def list(self, *, limit: int = 50, conversation_id: str | None = None) -> list[PlanRun]:
        limit = max(1, min(int(limit), 200))
        with self.store.read() as uow:
            if conversation_id:
                rows = uow.conn.execute(
                    _Q_BY_CONVERSATION,
                    (conversation_id, limit),
                ).fetchall()
            else:
                rows = uow.conn.execute(
                    _Q_RECENT,
                    (limit,),
                ).fetchall()
        return [self._row(r) for r in rows]

    def interrupt_running(self) -> int:
        """At start-up: a run still marked running was cut off by a stop or crash."""
        with self.store.transaction() as uow:
            cur = uow.conn.execute(
                "UPDATE core_plan_run SET status = 'interrupted', updated_at = ?"
                " WHERE status = 'running'",
                (_now(),),
            )
            return int(cur.rowcount or 0)
