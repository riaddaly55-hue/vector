"""SQLite adapter: connection management, repositories, integrity checks, backup/restore.

One connection per process guarded by a lock (the gateway runs a single worker), WAL mode,
explicit ``BEGIN IMMEDIATE`` transactions. Live databases belong on internal storage
(ADR-0007); backups may go anywhere.
"""

from __future__ import annotations

import contextlib
import json
import os
import re
import secrets
import shutil
import sqlite3
import threading
import uuid
from collections.abc import Iterator, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, TypeVar

from pydantic import BaseModel

from vector.kernel.storage import connect
from vector.persistence.errors import DatabaseCorruptError, PersistenceError
from vector.persistence.hlc import HybridClock
from vector.persistence.migrator import MigrationStatus, Migrator
from vector.persistence.models import (
    AgentAssignmentRecord,
    AgentDefinitionRow,
    AgentDependencyRow,
    AgentEventRow,
    AgentMemoryAccessRow,
    AgentMessageRow,
    AgentResultRow,
    AgentRunRecord,
    AgentSettingRow,
    BudgetReservation,
    Change,
    ComputationRow,
    ConceptProjectRow,
    ConceptTransitionRow,
    ContentTaintRow,
    Conversation,
    CoreTaskEvent,
    CoreTaskRecord,
    DesignProjectRow,
    DesignVersionRow,
    DiscoveryProjectRow,
    DiscoveryTransitionRow,
    EngineeringAnalysisRow,
    GeometryProjectRow,
    GeometryVersionRow,
    JobRow,
    KnowledgeEdgeRow,
    KnowledgeNodeRow,
    MemoryAccessRow,
    MemoryConflictRecord,
    MemoryLinkRow,
    MemoryRecord,
    MemorySourceRow,
    MemoryVersionRow,
    Message,
    MissionEventRow,
    MissionRow,
    PlanApprovalRecord,
    PlanEdgeRow,
    PlanEventRow,
    PlanRecord,
    PlanTaskRow,
    PlanVersionRecord,
    ProgrammingRecordRow,
    Project,
    RealitySceneRow,
    RealityVersionRow,
    ReasoningRecord,
    ReasoningStageRow,
    ResearchCitationRow,
    ResearchDocumentRow,
    ResearchEvidenceRow,
    ResearchItemRow,
    ResearchProjectRow,
    ResearchReportRow,
    ResearchRunRow,
    ResearchSourceRow,
    ResearchStageRow,
    RoutingDecisionRecord,
    ToolDefinitionRow,
    ToolEventRow,
    ToolExecutionRecord,
    ToolSettingRow,
    ToolTaintRow,
    UsageRecord,
)

AUTO_BACKUPS_KEPT = 5
_CORRUPT_MARKERS = ("malformed", "not a database", "file is encrypted", "disk image")


def utcnow() -> str:
    return datetime.now(UTC).isoformat(timespec="microseconds")


def new_id() -> str:
    return str(uuid.uuid4())


def _dumps(value: dict[str, Any] | list[Any]) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _translate(exc: sqlite3.DatabaseError, path: Path) -> PersistenceError:
    text = str(exc).lower()
    if any(marker in text for marker in _CORRUPT_MARKERS):
        return DatabaseCorruptError(f"{path.name} is damaged ({exc}); run `vector db restore`")
    return PersistenceError(f"database error: {exc}")


# ---- repositories ------------------------------------------------------------------------


class _Repo:
    def __init__(self, conn: sqlite3.Connection) -> None:
        self.c = conn


class SqliteProjects(_Repo):
    _COLS = "id, name, description, status, metadata, created_at, updated_at, version"

    @staticmethod
    def _row(r: sqlite3.Row) -> Project:
        return Project(**{**dict(r), "metadata": json.loads(r["metadata"])})

    def insert(self, p: Project) -> None:
        self.c.execute(
            f"INSERT INTO project ({self._COLS}) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",  # noqa: S608
            (
                p.id,
                p.name,
                p.description,
                p.status,
                _dumps(p.metadata),
                p.created_at.isoformat(),
                p.updated_at.isoformat(),
                p.version,
            ),
        )

    def get(self, project_id: str) -> Project | None:
        r = self.c.execute(
            f"SELECT {self._COLS} FROM project WHERE id = ?",  # noqa: S608
            (project_id,),
        ).fetchone()
        return self._row(r) if r else None

    def list(self, *, status: str | None, limit: int, offset: int) -> Sequence[Project]:
        rows = self.c.execute(
            f"SELECT {self._COLS} FROM project WHERE (? IS NULL OR status = ?)"  # noqa: S608
            " ORDER BY updated_at DESC, id LIMIT ? OFFSET ?",
            (status, status, limit, offset),
        ).fetchall()
        return [self._row(r) for r in rows]

    def update(self, p: Project, expected_version: int) -> bool:
        cur = self.c.execute(
            "UPDATE project SET name = ?, description = ?, status = ?, metadata = ?,"
            " updated_at = ?, version = ? WHERE id = ? AND version = ?",
            (
                p.name,
                p.description,
                p.status,
                _dumps(p.metadata),
                p.updated_at.isoformat(),
                p.version,
                p.id,
                expected_version,
            ),
        )
        return cur.rowcount == 1

    def delete(self, project_id: str) -> bool:
        return self.c.execute("DELETE FROM project WHERE id = ?", (project_id,)).rowcount == 1


class SqliteConversations(_Repo):
    _SELECT = (
        "SELECT c.id, c.project_id, c.title, c.status, c.metadata, c.created_at,"
        " c.updated_at, c.version,"
        " (SELECT count(*) FROM message m WHERE m.conversation_id = c.id) AS message_count"
        " FROM conversation c"
    )

    @staticmethod
    def _row(r: sqlite3.Row) -> Conversation:
        return Conversation(**{**dict(r), "metadata": json.loads(r["metadata"])})

    def insert(self, c: Conversation) -> None:
        self.c.execute(
            "INSERT INTO conversation (id, project_id, title, status, metadata, created_at,"
            " updated_at, version) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (
                c.id,
                c.project_id,
                c.title,
                c.status,
                _dumps(c.metadata),
                c.created_at.isoformat(),
                c.updated_at.isoformat(),
                c.version,
            ),
        )

    def get(self, conversation_id: str) -> Conversation | None:
        r = self.c.execute(f"{self._SELECT} WHERE c.id = ?", (conversation_id,)).fetchone()
        return self._row(r) if r else None

    def list(
        self, *, project_id: str | None, status: str | None, limit: int, offset: int
    ) -> Sequence[Conversation]:
        rows = self.c.execute(
            f"{self._SELECT} WHERE (? IS NULL OR c.project_id = ?) AND (? IS NULL OR c.status = ?)"
            " ORDER BY c.updated_at DESC, c.id LIMIT ? OFFSET ?",
            (project_id, project_id, status, status, limit, offset),
        ).fetchall()
        return [self._row(r) for r in rows]

    def update(self, c: Conversation, expected_version: int) -> bool:
        cur = self.c.execute(
            "UPDATE conversation SET project_id = ?, title = ?, status = ?, metadata = ?,"
            " updated_at = ?, version = ? WHERE id = ? AND version = ?",
            (
                c.project_id,
                c.title,
                c.status,
                _dumps(c.metadata),
                c.updated_at.isoformat(),
                c.version,
                c.id,
                expected_version,
            ),
        )
        return cur.rowcount == 1

    def touch(self, conversation_id: str, updated_at: str) -> None:
        self.c.execute(
            "UPDATE conversation SET updated_at = ? WHERE id = ?", (updated_at, conversation_id)
        )

    def delete(self, conversation_id: str) -> bool:
        cur = self.c.execute("DELETE FROM conversation WHERE id = ?", (conversation_id,))
        return cur.rowcount == 1


class SqliteMessages(_Repo):
    _COLS = "id, conversation_id, seq, role, content, metadata, created_at"

    def next_seq(self, conversation_id: str) -> int:
        r = self.c.execute(
            "SELECT coalesce(max(seq), 0) + 1 FROM message WHERE conversation_id = ?",
            (conversation_id,),
        ).fetchone()
        return int(r[0])

    def insert(self, m: Message) -> None:
        self.c.execute(
            f"INSERT INTO message ({self._COLS}) VALUES (?, ?, ?, ?, ?, ?, ?)",  # noqa: S608
            (
                m.id,
                m.conversation_id,
                m.seq,
                m.role,
                m.content,
                _dumps(m.metadata),
                m.created_at.isoformat(),
            ),
        )

    def list(self, conversation_id: str, *, after_seq: int, limit: int) -> Sequence[Message]:
        rows = self.c.execute(
            f"SELECT {self._COLS} FROM message WHERE conversation_id = ? AND seq > ?"  # noqa: S608
            " ORDER BY seq LIMIT ?",
            (conversation_id, after_seq, limit),
        ).fetchall()
        return [Message(**{**dict(r), "metadata": json.loads(r["metadata"])}) for r in rows]


class SqliteChangeLog(_Repo):
    def __init__(self, conn: sqlite3.Connection, clock: HybridClock) -> None:
        super().__init__(conn)
        self._clock = clock

    def append(self, *, entity: str, entity_id: str, op: str, payload: dict[str, Any]) -> Change:
        # Several connections (the gateway, the CLI, another process) may write to the same
        # file with the same device id. Appends run inside the write transaction, so merging
        # the newest stored stamp first keeps HLCs unique and ordered across all of them.
        latest = self.c.execute("SELECT max(hlc) FROM change_log").fetchone()[0]
        if latest:
            self._clock.observe(str(latest))
        change = Change(
            id=new_id(),
            hlc=self._clock.now(),
            device_id=self._clock.device_id,
            entity=entity,
            entity_id=entity_id,
            op=op,
            payload=payload,
            created_at=datetime.now(UTC),
        )
        self.c.execute(
            "INSERT INTO change_log (id, hlc, device_id, entity, entity_id, op, payload,"
            " created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (
                change.id,
                change.hlc,
                change.device_id,
                entity,
                entity_id,
                op,
                _dumps(payload),
                change.created_at.isoformat(),
            ),
        )
        return change

    def since(self, hlc: str, limit: int) -> Sequence[Change]:
        rows = self.c.execute(
            "SELECT id, hlc, device_id, entity, entity_id, op, payload, created_at"
            " FROM change_log WHERE hlc > ? ORDER BY hlc LIMIT ?",
            (hlc, limit),
        ).fetchall()
        return [Change(**{**dict(r), "payload": json.loads(r["payload"])}) for r in rows]


class SqliteUsage(_Repo):
    _COLS = (
        "id, provider, model, operation, status, error_kind, input_tokens, output_tokens,"
        " usage_source, duration_ms, cost_status, cost_estimate_usd, pricing_source,"
        " provider_request_id, conversation_id, routing_decision_id, created_at"
    )

    def insert(self, r: UsageRecord) -> None:
        self.c.execute(
            f"INSERT INTO usage_record ({self._COLS}) VALUES"  # noqa: S608
            " (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                r.id,
                r.provider,
                r.model,
                r.operation,
                r.status,
                r.error_kind,
                r.input_tokens,
                r.output_tokens,
                r.usage_source,
                r.duration_ms,
                r.cost_status,
                r.cost_estimate_usd,
                r.pricing_source,
                r.provider_request_id,
                r.conversation_id,
                r.routing_decision_id,
                r.created_at.isoformat(),
            ),
        )

    def by_decision(self, decision_id: str) -> Sequence[UsageRecord]:
        rows = self.c.execute(
            f"SELECT {self._COLS} FROM usage_record WHERE routing_decision_id = ?"  # noqa: S608
            " ORDER BY created_at, id",
            (decision_id,),
        ).fetchall()
        return [UsageRecord(**dict(r)) for r in rows]

    def list(self, *, provider: str | None, limit: int, offset: int) -> Sequence[UsageRecord]:
        rows = self.c.execute(
            f"SELECT {self._COLS} FROM usage_record WHERE (? IS NULL OR provider = ?)"  # noqa: S608
            " ORDER BY created_at DESC, id LIMIT ? OFFSET ?",
            (provider, provider, limit, offset),
        ).fetchall()
        return [UsageRecord(**dict(r)) for r in rows]

    def summary(self, *, since: str | None) -> Sequence[dict[str, Any]]:
        # Token sums only count requests where the provider reported usage; requests without
        # reported usage are counted separately so totals are never silently understated.
        rows = self.c.execute(
            "SELECT provider, model, count(*) AS requests,"
            " sum(CASE WHEN status = 'ok' THEN 1 ELSE 0 END) AS ok,"
            " sum(CASE WHEN status = 'error' THEN 1 ELSE 0 END) AS errors,"
            " sum(CASE WHEN status = 'cancelled' THEN 1 ELSE 0 END) AS cancelled,"
            " coalesce(sum(input_tokens), 0) AS input_tokens,"
            " coalesce(sum(output_tokens), 0) AS output_tokens,"
            " sum(CASE WHEN usage_source = 'none' THEN 1 ELSE 0 END) AS without_usage,"
            " sum(CASE WHEN cost_status = 'unknown' THEN 1 ELSE 0 END) AS cost_unknown"
            " FROM usage_record WHERE (? IS NULL OR created_at >= ?)"
            " GROUP BY provider, model ORDER BY provider, model",
            (since, since),
        ).fetchall()
        return [dict(r) for r in rows]


class SqliteBudget(_Repo):
    _COLS = (
        "id, decision_id, provider, model, kind, amount_micros, status, settled_micros,"
        " overage_micros, settle_basis, period_day, period_month, created_at, updated_at"
    )

    def insert(self, r: BudgetReservation) -> None:
        self.c.execute(
            f"INSERT INTO budget_reservation ({self._COLS}) VALUES"  # noqa: S608
            " (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                r.id,
                r.decision_id,
                r.provider,
                r.model,
                r.kind,
                r.amount_micros,
                r.status,
                r.settled_micros,
                r.overage_micros,
                r.settle_basis,
                r.period_day,
                r.period_month,
                r.created_at.isoformat(),
                r.updated_at.isoformat(),
            ),
        )

    def get(self, reservation_id: str) -> BudgetReservation | None:
        row = self.c.execute(
            f"SELECT {self._COLS} FROM budget_reservation WHERE id = ?",  # noqa: S608
            (reservation_id,),
        ).fetchone()
        return BudgetReservation(**dict(row)) if row else None

    def totals(self, *, day: str, month: str) -> dict[str, int]:
        # A held reservation counts at its full amount; a settled one at what it really cost
        # (which may exceed the hold); a released one not at all.
        charged = (
            "coalesce(sum(CASE WHEN status = 'held' THEN coalesce(amount_micros, 0)"
            " WHEN status = 'settled' THEN coalesce(settled_micros, 0) ELSE 0 END), 0)"
        )
        unknown = (
            "coalesce(sum(CASE WHEN kind = 'unknown_price' AND status <> 'released'"
            " THEN 1 ELSE 0 END), 0)"
        )
        held = "coalesce(sum(CASE WHEN status = 'held' THEN 1 ELSE 0 END), 0)"
        day_row = self.c.execute(
            f"SELECT {charged}, {unknown}, {held} FROM budget_reservation"  # noqa: S608
            " WHERE period_day = ?",
            (day,),
        ).fetchone()
        month_row = self.c.execute(
            f"SELECT {charged}, {unknown}, {held} FROM budget_reservation"  # noqa: S608
            " WHERE period_month = ?",
            (month,),
        ).fetchone()
        return {
            "day_micros": int(day_row[0]),
            "day_unknown_price_requests": int(day_row[1]),
            "day_held": int(day_row[2]),
            "month_micros": int(month_row[0]),
            "month_unknown_price_requests": int(month_row[1]),
            "month_held": int(month_row[2]),
        }

    def settle(
        self,
        reservation_id: str,
        *,
        status: str,
        settled_micros: int | None,
        overage_micros: int,
        basis: str,
        updated_at: str,
    ) -> bool:
        cur = self.c.execute(
            "UPDATE budget_reservation SET status = ?, settled_micros = ?, overage_micros = ?,"
            " settle_basis = ?, updated_at = ? WHERE id = ? AND status = 'held'",
            (status, settled_micros, overage_micros, basis, updated_at, reservation_id),
        )
        return cur.rowcount == 1

    def held_for_decision(self, decision_id: str) -> Sequence[BudgetReservation]:
        rows = self.c.execute(
            f"SELECT {self._COLS} FROM budget_reservation"  # noqa: S608
            " WHERE decision_id = ? AND status = 'held'",
            (decision_id,),
        ).fetchall()
        return [BudgetReservation(**dict(r)) for r in rows]

    def list(self, *, limit: int, offset: int) -> Sequence[BudgetReservation]:
        rows = self.c.execute(
            f"SELECT {self._COLS} FROM budget_reservation"  # noqa: S608
            " ORDER BY created_at DESC, id LIMIT ? OFFSET ?",
            (limit, offset),
        ).fetchall()
        return [BudgetReservation(**dict(r)) for r in rows]


class SqliteTasks(_Repo):
    _COLS = (
        "id, conversation_id, request_id, state, user_message_id, result_message_id,"
        " routing_decision_id, provider, model, understanding, context_manifest, verification,"
        " error, created_at, updated_at"
    )
    _JSON = ("understanding", "context_manifest", "verification", "error")

    def _row(self, r: sqlite3.Row) -> CoreTaskRecord:
        data = dict(r)
        for key in self._JSON:
            data[key] = json.loads(data[key])
        return CoreTaskRecord(**data)

    def _values(self, t: CoreTaskRecord) -> tuple[Any, ...]:
        return (
            t.conversation_id,
            t.request_id,
            t.state,
            t.user_message_id,
            t.result_message_id,
            t.routing_decision_id,
            t.provider,
            t.model,
            _dumps(t.understanding),
            _dumps(t.context_manifest),
            _dumps(t.verification),
            _dumps(t.error),
            t.created_at.isoformat(),
            t.updated_at.isoformat(),
        )

    def insert(self, t: CoreTaskRecord) -> None:
        self.c.execute(
            f"INSERT INTO core_task ({self._COLS}) VALUES"  # noqa: S608
            " (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (t.id, *self._values(t)),
        )

    def get(self, task_id: str) -> CoreTaskRecord | None:
        row = self.c.execute(
            f"SELECT {self._COLS} FROM core_task WHERE id = ?",  # noqa: S608
            (task_id,),
        ).fetchone()
        return self._row(row) if row else None

    def by_request(self, request_id: str) -> CoreTaskRecord | None:
        row = self.c.execute(
            f"SELECT {self._COLS} FROM core_task"  # noqa: S608
            " WHERE request_id = ?",
            (request_id,),
        ).fetchone()
        return self._row(row) if row else None

    def update(self, t: CoreTaskRecord) -> None:
        self.c.execute(
            "UPDATE core_task SET conversation_id = ?, request_id = ?, state = ?,"
            " user_message_id = ?, result_message_id = ?, routing_decision_id = ?, provider = ?,"
            " model = ?, understanding = ?, context_manifest = ?, verification = ?, error = ?,"
            " created_at = ?, updated_at = ? WHERE id = ?",
            (*self._values(t), t.id),
        )

    def list(
        self, *, conversation_id: str | None, limit: int, offset: int
    ) -> Sequence[CoreTaskRecord]:
        rows = self.c.execute(
            f"SELECT {self._COLS} FROM core_task"  # noqa: S608
            " WHERE (? IS NULL OR conversation_id = ?)"
            " ORDER BY created_at DESC, id LIMIT ? OFFSET ?",
            (conversation_id, conversation_id, limit, offset),
        ).fetchall()
        return [self._row(r) for r in rows]

    def unfinished(self, states: Sequence[str]) -> Sequence[CoreTaskRecord]:
        marks = ", ".join("?" for _ in states)
        rows = self.c.execute(
            f"SELECT {self._COLS} FROM core_task WHERE state IN ({marks})",  # noqa: S608
            tuple(states),
        ).fetchall()
        return [self._row(r) for r in rows]

    def next_event_seq(self, task_id: str) -> int:
        row = self.c.execute(
            "SELECT coalesce(max(seq), 0) + 1 FROM core_task_event WHERE task_id = ?", (task_id,)
        ).fetchone()
        return int(row[0])

    def add_event(self, e: CoreTaskEvent) -> None:
        self.c.execute(
            "INSERT INTO core_task_event (task_id, seq, state, detail, created_at)"
            " VALUES (?, ?, ?, ?, ?)",
            (e.task_id, e.seq, e.state, _dumps(e.detail), e.created_at.isoformat()),
        )

    def events(self, task_id: str) -> Sequence[CoreTaskEvent]:
        rows = self.c.execute(
            "SELECT task_id, seq, state, detail, created_at FROM core_task_event"
            " WHERE task_id = ? ORDER BY seq",
            (task_id,),
        ).fetchall()
        return [CoreTaskEvent(**{**dict(r), "detail": json.loads(r["detail"])}) for r in rows]


class SqliteRouting(_Repo):
    _COLS = (
        "id, created_at, dry_run, task_category, status, selected_provider, selected_model,"
        " reason, outcome, detail"
    )

    @staticmethod
    def _row(r: sqlite3.Row) -> RoutingDecisionRecord:
        return RoutingDecisionRecord(
            **{**dict(r), "dry_run": bool(r["dry_run"]), "detail": json.loads(r["detail"])}
        )

    def insert(self, d: RoutingDecisionRecord) -> None:
        self.c.execute(
            f"INSERT INTO routing_decision ({self._COLS}) VALUES"  # noqa: S608
            " (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                d.id,
                d.created_at.isoformat(),
                1 if d.dry_run else 0,
                d.task_category,
                d.status,
                d.selected_provider,
                d.selected_model,
                d.reason,
                d.outcome,
                _dumps(d.detail),
            ),
        )

    def get(self, decision_id: str) -> RoutingDecisionRecord | None:
        row = self.c.execute(
            f"SELECT {self._COLS} FROM routing_decision WHERE id = ?",  # noqa: S608
            (decision_id,),
        ).fetchone()
        return self._row(row) if row else None

    def update(self, d: RoutingDecisionRecord) -> None:
        self.c.execute(
            "UPDATE routing_decision SET status = ?, selected_provider = ?, selected_model = ?,"
            " reason = ?, outcome = ?, detail = ? WHERE id = ?",
            (
                d.status,
                d.selected_provider,
                d.selected_model,
                d.reason,
                d.outcome,
                _dumps(d.detail),
                d.id,
            ),
        )

    def list(self, *, limit: int, offset: int) -> Sequence[RoutingDecisionRecord]:
        rows = self.c.execute(
            f"SELECT {self._COLS} FROM routing_decision"  # noqa: S608
            " ORDER BY created_at DESC, id LIMIT ? OFFSET ?",
            (limit, offset),
        ).fetchall()
        return [self._row(r) for r in rows]


class SqliteReasoning(_Repo):
    _COLS = (
        "id, task_id, conversation_id, status, problem_class, strategy, selected_approach,"
        " confidence, provider, model, routing_decision_id, problem, result, verification,"
        " error, created_at, updated_at"
    )
    _JSON = ("problem", "result", "verification", "error")

    def _row(self, r: sqlite3.Row) -> ReasoningRecord:
        data = dict(r)
        for key in self._JSON:
            data[key] = json.loads(data[key])
        return ReasoningRecord(**data)

    def _values(self, t: ReasoningRecord) -> tuple[Any, ...]:
        return (
            t.task_id,
            t.conversation_id,
            t.status,
            t.problem_class,
            t.strategy,
            t.selected_approach,
            t.confidence,
            t.provider,
            t.model,
            t.routing_decision_id,
            _dumps(t.problem),
            _dumps(t.result),
            _dumps(t.verification),
            _dumps(t.error),
            t.created_at.isoformat(),
            t.updated_at.isoformat(),
        )

    def insert(self, t: ReasoningRecord) -> None:
        self.c.execute(
            f"INSERT INTO reasoning_task ({self._COLS}) VALUES"  # noqa: S608
            " (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (t.id, *self._values(t)),
        )

    def update(self, t: ReasoningRecord) -> None:
        self.c.execute(
            "UPDATE reasoning_task SET task_id = ?, conversation_id = ?, status = ?,"
            " problem_class = ?, strategy = ?, selected_approach = ?, confidence = ?,"
            " provider = ?, model = ?, routing_decision_id = ?, problem = ?, result = ?,"
            " verification = ?, error = ?, created_at = ?, updated_at = ? WHERE id = ?",
            (*self._values(t), t.id),
        )

    def get(self, reasoning_id: str) -> ReasoningRecord | None:
        row = self.c.execute(
            f"SELECT {self._COLS} FROM reasoning_task WHERE id = ?",  # noqa: S608
            (reasoning_id,),
        ).fetchone()
        return self._row(row) if row else None

    def by_task(self, task_id: str) -> ReasoningRecord | None:
        row = self.c.execute(
            f"SELECT {self._COLS} FROM reasoning_task WHERE task_id = ?",  # noqa: S608
            (task_id,),
        ).fetchone()
        return self._row(row) if row else None

    def list(
        self, *, conversation_id: str | None, limit: int, offset: int
    ) -> Sequence[ReasoningRecord]:
        rows = self.c.execute(
            f"SELECT {self._COLS} FROM reasoning_task"  # noqa: S608
            " WHERE (? IS NULL OR conversation_id = ?)"
            " ORDER BY created_at DESC, id LIMIT ? OFFSET ?",
            (conversation_id, conversation_id, limit, offset),
        ).fetchall()
        return [self._row(r) for r in rows]

    def with_status(self, statuses: Sequence[str]) -> Sequence[ReasoningRecord]:
        marks = ", ".join("?" for _ in statuses)
        rows = self.c.execute(
            f"SELECT {self._COLS} FROM reasoning_task WHERE status IN ({marks})",  # noqa: S608
            tuple(statuses),
        ).fetchall()
        return [self._row(r) for r in rows]

    def add_stage(self, st: ReasoningStageRow) -> None:
        self.c.execute(
            "INSERT INTO reasoning_stage"
            " (reasoning_id, idx, name, status, method, summary, output, created_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (
                st.reasoning_id,
                st.idx,
                st.name,
                st.status,
                st.method,
                st.summary,
                _dumps(st.output),
                st.created_at.isoformat(),
            ),
        )

    def stages(self, reasoning_id: str) -> Sequence[ReasoningStageRow]:
        rows = self.c.execute(
            "SELECT reasoning_id, idx, name, status, method, summary, output, created_at"
            " FROM reasoning_stage WHERE reasoning_id = ? ORDER BY idx",
            (reasoning_id,),
        ).fetchall()
        return [ReasoningStageRow(**{**dict(r), "output": json.loads(r["output"])}) for r in rows]


def _ts(v: str | None) -> datetime | None:
    return datetime.fromisoformat(v) if v else None


class SqlitePlans(_Repo):
    _COLS = (
        "id, project_id, conversation_id, task_id, reasoning_id, status, current_version,"
        " objective, strategy, revision, created_at, updated_at"
    )
    _VCOLS = (
        "plan_id, version, digest, schema_version, status, origin, summary, actor, content,"
        " validation, edits, created_at"
    )
    _ACOLS = (
        "id, plan_id, version, digest, decision, actor, note, created_at, invalidated_at,"
        " invalidated_by_version"
    )

    def insert(self, p: PlanRecord) -> None:
        self.c.execute(
            f"INSERT INTO plan ({self._COLS}) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",  # noqa: S608
            (
                p.id,
                p.project_id,
                p.conversation_id,
                p.task_id,
                p.reasoning_id,
                p.status,
                p.current_version,
                p.objective,
                p.strategy,
                p.revision,
                p.created_at.isoformat(),
                p.updated_at.isoformat(),
            ),
        )

    def update(self, p: PlanRecord, *, expected_revision: int) -> bool:
        cur = self.c.execute(
            "UPDATE plan SET status = ?, current_version = ?, strategy = ?, revision = ?,"
            " updated_at = ? WHERE id = ? AND revision = ?",
            (
                p.status,
                p.current_version,
                p.strategy,
                p.revision,
                p.updated_at.isoformat(),
                p.id,
                expected_revision,
            ),
        )
        return cur.rowcount == 1

    def get(self, plan_id: str) -> PlanRecord | None:
        r = self.c.execute(
            f"SELECT {self._COLS} FROM plan WHERE id = ?",  # noqa: S608
            (plan_id,),
        ).fetchone()
        return PlanRecord(**dict(r)) if r else None

    def by_task(self, task_id: str) -> PlanRecord | None:
        r = self.c.execute(
            f"SELECT {self._COLS} FROM plan WHERE task_id = ?",  # noqa: S608
            (task_id,),
        ).fetchone()
        return PlanRecord(**dict(r)) if r else None

    def list(
        self,
        *,
        conversation_id: str | None,
        project_id: str | None,
        status: str | None,
        limit: int,
        offset: int,
    ) -> Sequence[PlanRecord]:
        rows = self.c.execute(
            f"SELECT {self._COLS} FROM plan"  # noqa: S608
            " WHERE (? IS NULL OR conversation_id = ?) AND (? IS NULL OR project_id = ?)"
            " AND (? IS NULL OR status = ?)"
            " ORDER BY created_at DESC, id LIMIT ? OFFSET ?",
            (
                conversation_id,
                conversation_id,
                project_id,
                project_id,
                status,
                status,
                limit,
                offset,
            ),
        ).fetchall()
        return [PlanRecord(**dict(r)) for r in rows]

    def add_version(self, v: PlanVersionRecord) -> None:
        self.c.execute(
            f"INSERT INTO plan_version ({self._VCOLS})"  # noqa: S608
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                v.plan_id,
                v.version,
                v.digest,
                v.schema_version,
                v.status,
                v.origin,
                v.summary,
                v.actor,
                _dumps(v.content),
                _dumps(v.validation),
                _dumps(v.edits),
                v.created_at.isoformat(),
            ),
        )

    @staticmethod
    def _version(r: sqlite3.Row) -> PlanVersionRecord:
        data = dict(r)
        for key in ("content", "validation", "edits"):
            data[key] = json.loads(data[key])
        return PlanVersionRecord(**data)

    def version(self, plan_id: str, version: int) -> PlanVersionRecord | None:
        r = self.c.execute(
            f"SELECT {self._VCOLS} FROM plan_version WHERE plan_id = ? AND version = ?",  # noqa: S608
            (plan_id, version),
        ).fetchone()
        return self._version(r) if r else None

    def versions(self, plan_id: str) -> Sequence[PlanVersionRecord]:
        rows = self.c.execute(
            f"SELECT {self._VCOLS} FROM plan_version WHERE plan_id = ? ORDER BY version",  # noqa: S608
            (plan_id,),
        ).fetchall()
        return [self._version(r) for r in rows]

    def add_task(self, t: PlanTaskRow) -> None:
        self.c.execute(
            "INSERT INTO plan_task (plan_id, version, task_id, idx, title, status,"
            " permission_level, risk, content) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                t.plan_id,
                t.version,
                t.task_id,
                t.idx,
                t.title,
                t.status,
                t.permission_level,
                t.risk,
                _dumps(t.content),
            ),
        )

    def tasks(self, plan_id: str, version: int) -> Sequence[PlanTaskRow]:
        rows = self.c.execute(
            "SELECT plan_id, version, task_id, idx, title, status, permission_level, risk,"
            " content FROM plan_task WHERE plan_id = ? AND version = ? ORDER BY idx",
            (plan_id, version),
        ).fetchall()
        return [PlanTaskRow(**{**dict(r), "content": json.loads(r["content"])}) for r in rows]

    def add_edge(self, e: PlanEdgeRow) -> None:
        self.c.execute(
            "INSERT INTO plan_edge (plan_id, version, from_task, to_task) VALUES (?, ?, ?, ?)",
            (e.plan_id, e.version, e.from_task, e.to_task),
        )

    def edges(self, plan_id: str, version: int) -> Sequence[PlanEdgeRow]:
        rows = self.c.execute(
            "SELECT plan_id, version, from_task, to_task FROM plan_edge"
            " WHERE plan_id = ? AND version = ? ORDER BY from_task, to_task",
            (plan_id, version),
        ).fetchall()
        return [PlanEdgeRow(**dict(r)) for r in rows]

    @staticmethod
    def _approval(r: sqlite3.Row) -> PlanApprovalRecord:
        data = dict(r)
        data["invalidated_at"] = _ts(data["invalidated_at"])
        return PlanApprovalRecord(**data)

    def add_approval(self, a: PlanApprovalRecord) -> None:
        self.c.execute(
            f"INSERT INTO plan_approval ({self._ACOLS}) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",  # noqa: S608
            (
                a.id,
                a.plan_id,
                a.version,
                a.digest,
                a.decision,
                a.actor,
                a.note,
                a.created_at.isoformat(),
                a.invalidated_at.isoformat() if a.invalidated_at else None,
                a.invalidated_by_version,
            ),
        )

    def update_approval(self, a: PlanApprovalRecord) -> None:
        self.c.execute(
            "UPDATE plan_approval SET invalidated_at = ?, invalidated_by_version = ? WHERE id = ?",
            (
                a.invalidated_at.isoformat() if a.invalidated_at else None,
                a.invalidated_by_version,
                a.id,
            ),
        )

    def approvals(self, plan_id: str) -> Sequence[PlanApprovalRecord]:
        rows = self.c.execute(
            f"SELECT {self._ACOLS} FROM plan_approval WHERE plan_id = ?"  # noqa: S608
            " ORDER BY created_at, id",
            (plan_id,),
        ).fetchall()
        return [self._approval(r) for r in rows]

    def add_event(self, e: PlanEventRow) -> None:
        self.c.execute(
            "INSERT INTO plan_event (plan_id, seq, kind, version, actor, detail, created_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?)",
            (
                e.plan_id,
                e.seq,
                e.kind,
                e.version,
                e.actor,
                _dumps(e.detail),
                e.created_at.isoformat(),
            ),
        )

    def events(self, plan_id: str) -> Sequence[PlanEventRow]:
        rows = self.c.execute(
            "SELECT plan_id, seq, kind, version, actor, detail, created_at FROM plan_event"
            " WHERE plan_id = ? ORDER BY seq",
            (plan_id,),
        ).fetchall()
        return [PlanEventRow(**{**dict(r), "detail": json.loads(r["detail"])}) for r in rows]

    def next_event_seq(self, plan_id: str) -> int:
        r = self.c.execute(
            "SELECT COALESCE(MAX(seq), 0) + 1 FROM plan_event WHERE plan_id = ?", (plan_id,)
        ).fetchone()
        return int(r[0])


class SqliteMemory(_Repo):
    _COLS = (
        "id, category, kind, content, terms, digest, subject, value, epistemic, confidence,"
        " status, importance, privacy, project_id, conversation_id, source_message_id,"
        " source_task_id, source_kind, provenance, expiration, expires_at, group_id,"
        " superseded_by, seen_count, version, created_at, updated_at, last_seen_at"
    )
    _N = 28

    @staticmethod
    def _row(r: sqlite3.Row) -> MemoryRecord:
        data = dict(r)
        data["provenance"] = json.loads(data["provenance"])
        data["expires_at"] = _ts(data["expires_at"])
        return MemoryRecord(**data)

    @staticmethod
    def _values(m: MemoryRecord) -> tuple[Any, ...]:
        return (
            m.category,
            m.kind,
            m.content,
            m.terms,
            m.digest,
            m.subject,
            m.value,
            m.epistemic,
            m.confidence,
            m.status,
            m.importance,
            m.privacy,
            m.project_id,
            m.conversation_id,
            m.source_message_id,
            m.source_task_id,
            m.source_kind,
            _dumps(m.provenance),
            m.expiration,
            m.expires_at.isoformat() if m.expires_at else None,
            m.group_id,
            m.superseded_by,
            m.seen_count,
            m.version,
            m.created_at.isoformat(),
            m.updated_at.isoformat(),
            m.last_seen_at.isoformat(),
        )

    def insert(self, m: MemoryRecord) -> None:
        marks = ", ".join("?" for _ in range(self._N))
        self.c.execute(
            f"INSERT INTO memory ({self._COLS}) VALUES ({marks})",  # noqa: S608
            (m.id, *self._values(m)),
        )

    def update(self, m: MemoryRecord, *, expected_version: int) -> bool:
        cols = [c.strip() for c in self._COLS.split(",")][1:]
        sets = ", ".join(f"{c} = ?" for c in cols)
        cur = self.c.execute(
            f"UPDATE memory SET {sets} WHERE id = ? AND version = ?",  # noqa: S608
            (*self._values(m), m.id, expected_version),
        )
        return cur.rowcount == 1

    def get(self, memory_id: str) -> MemoryRecord | None:
        r = self.c.execute(
            f"SELECT {self._COLS} FROM memory WHERE id = ?",  # noqa: S608
            (memory_id,),
        ).fetchone()
        return self._row(r) if r else None

    def find(
        self,
        *,
        statuses: Sequence[str] | None = None,
        categories: Sequence[str] | None = None,
        kinds: Sequence[str] | None = None,
        epistemic: Sequence[str] | None = None,
        projects: Sequence[str | None] | None = None,
        conversation_id: str | None = None,
        subject: str | None = None,
        digest: str | None = None,
        source_kind: str | None = None,
        source_message_id: str | None = None,
        terms_any: Sequence[str] | None = None,
        expires_before: str | None = None,
        limit: int = 500,
        offset: int = 0,
    ) -> Sequence[MemoryRecord]:
        where: list[str] = []
        args: list[Any] = []

        def among(col: str, values: Sequence[str] | None) -> None:
            if values is not None:
                if not values:
                    where.append("1 = 0")
                    return
                where.append(f"{col} IN ({', '.join('?' for _ in values)})")
                args.extend(values)

        among("status", statuses)
        among("category", categories)
        among("kind", kinds)
        among("epistemic", epistemic)
        if projects is not None:
            named = [p for p in projects if p is not None]
            parts = []
            if named:
                parts.append(f"project_id IN ({', '.join('?' for _ in named)})")
                args.extend(named)
            if any(p is None for p in projects):
                parts.append("project_id IS NULL")
            where.append("(" + (" OR ".join(parts) or "1 = 0") + ")")
        for col, val in (
            ("conversation_id", conversation_id),
            ("subject", subject),
            ("digest", digest),
            ("source_kind", source_kind),
            ("source_message_id", source_message_id),
        ):
            if val is not None:
                where.append(f"{col} = ?")
                args.append(val)
        if terms_any:
            where.append("(" + " OR ".join("terms LIKE ?" for _ in terms_any) + ")")
            args.extend(f"% {t} %" for t in terms_any)
        if expires_before is not None:
            where.append("expires_at IS NOT NULL AND expires_at < ?")
            args.append(expires_before)
        sql = f"SELECT {self._COLS} FROM memory"  # noqa: S608
        if where:
            sql += " WHERE " + " AND ".join(where)
        sql += " ORDER BY updated_at DESC, id LIMIT ? OFFSET ?"
        rows = self.c.execute(sql, (*args, limit, offset)).fetchall()
        return [self._row(r) for r in rows]

    def hard_delete(self, memory_id: str) -> None:
        self.c.execute("DELETE FROM memory WHERE id = ?", (memory_id,))

    def add_version(self, v: MemoryVersionRow) -> None:
        self.c.execute(
            "INSERT INTO memory_version (memory_id, version, change, actor, reason, snapshot,"
            " created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (
                v.memory_id,
                v.version,
                v.change,
                v.actor,
                v.reason,
                _dumps(v.snapshot),
                v.created_at.isoformat(),
            ),
        )

    def versions(self, memory_id: str) -> Sequence[MemoryVersionRow]:
        rows = self.c.execute(
            "SELECT memory_id, version, change, actor, reason, snapshot, created_at"
            " FROM memory_version WHERE memory_id = ? ORDER BY version",
            (memory_id,),
        ).fetchall()
        return [
            MemoryVersionRow(**{**dict(r), "snapshot": json.loads(r["snapshot"])}) for r in rows
        ]

    def redact_versions(self, memory_id: str) -> None:
        self.c.execute(
            "UPDATE memory_version SET snapshot = ? WHERE memory_id = ?",
            (_dumps({"redacted": "memory deleted"}), memory_id),
        )

    def add_source(self, s: MemorySourceRow) -> None:
        self.c.execute(
            "INSERT INTO memory_source (memory_id, seq, source_kind, conversation_id, message_id,"
            " task_id, quote, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (
                s.memory_id,
                s.seq,
                s.source_kind,
                s.conversation_id,
                s.message_id,
                s.task_id,
                s.quote,
                s.created_at.isoformat(),
            ),
        )

    def sources(self, memory_id: str) -> Sequence[MemorySourceRow]:
        rows = self.c.execute(
            "SELECT memory_id, seq, source_kind, conversation_id, message_id, task_id, quote,"
            " created_at FROM memory_source WHERE memory_id = ? ORDER BY seq",
            (memory_id,),
        ).fetchall()
        return [MemorySourceRow(**dict(r)) for r in rows]

    def redact_sources(self, memory_id: str) -> None:
        self.c.execute("UPDATE memory_source SET quote = '' WHERE memory_id = ?", (memory_id,))

    def add_link(self, link: MemoryLinkRow) -> None:
        exists = self.c.execute(
            "SELECT 1 FROM memory_link WHERE from_id = ? AND to_id = ? AND relation = ?",
            (link.from_id, link.to_id, link.relation),
        ).fetchone()
        if exists is None:
            self.c.execute(
                "INSERT INTO memory_link (from_id, to_id, relation, created_at)"
                " VALUES (?, ?, ?, ?)",
                (link.from_id, link.to_id, link.relation, link.created_at.isoformat()),
            )

    def links(self, memory_id: str) -> Sequence[MemoryLinkRow]:
        rows = self.c.execute(
            "SELECT from_id, to_id, relation, created_at FROM memory_link"
            " WHERE from_id = ? OR to_id = ? ORDER BY created_at",
            (memory_id, memory_id),
        ).fetchall()
        return [MemoryLinkRow(**dict(r)) for r in rows]

    _CCOLS = (
        "id, memory_a, memory_b, subject, status, resolution, note, created_at, resolved_at,"
        " resolved_by"
    )

    @staticmethod
    def _conflict(r: sqlite3.Row) -> MemoryConflictRecord:
        data = dict(r)
        data["resolved_at"] = _ts(data["resolved_at"])
        return MemoryConflictRecord(**data)

    def add_conflict(self, c: MemoryConflictRecord) -> None:
        self.c.execute(
            f"INSERT INTO memory_conflict ({self._CCOLS}) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",  # noqa: S608
            (
                c.id,
                c.memory_a,
                c.memory_b,
                c.subject,
                c.status,
                c.resolution,
                c.note,
                c.created_at.isoformat(),
                c.resolved_at.isoformat() if c.resolved_at else None,
                c.resolved_by,
            ),
        )

    def update_conflict(self, c: MemoryConflictRecord) -> None:
        self.c.execute(
            "UPDATE memory_conflict SET status = ?, resolution = ?, note = ?, resolved_at = ?,"
            " resolved_by = ? WHERE id = ?",
            (
                c.status,
                c.resolution,
                c.note,
                c.resolved_at.isoformat() if c.resolved_at else None,
                c.resolved_by,
                c.id,
            ),
        )

    def get_conflict(self, conflict_id: str) -> MemoryConflictRecord | None:
        r = self.c.execute(
            f"SELECT {self._CCOLS} FROM memory_conflict WHERE id = ?",  # noqa: S608
            (conflict_id,),
        ).fetchone()
        return self._conflict(r) if r else None

    def conflicts(
        self, *, status: str | None = None, memory_id: str | None = None
    ) -> Sequence[MemoryConflictRecord]:
        rows = self.c.execute(
            f"SELECT {self._CCOLS} FROM memory_conflict"  # noqa: S608
            " WHERE (? IS NULL OR status = ?) AND (? IS NULL OR memory_a = ? OR memory_b = ?)"
            " ORDER BY created_at, id",
            (status, status, memory_id, memory_id, memory_id),
        ).fetchall()
        return [self._conflict(r) for r in rows]

    def add_access(self, a: MemoryAccessRow) -> None:
        self.c.execute(
            "INSERT INTO memory_access (task_id, memory_id, rank, score, included, reasons,"
            " created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (
                a.task_id,
                a.memory_id,
                a.rank,
                a.score,
                1 if a.included else 0,
                _dumps(a.reasons),
                a.created_at.isoformat(),
            ),
        )

    def accesses(self, task_id: str) -> Sequence[MemoryAccessRow]:
        rows = self.c.execute(
            "SELECT task_id, memory_id, rank, score, included, reasons, created_at"
            " FROM memory_access WHERE task_id = ? ORDER BY rank",
            (task_id,),
        ).fetchall()
        return [
            MemoryAccessRow(
                **{**dict(r), "included": bool(r["included"]), "reasons": json.loads(r["reasons"])}
            )
            for r in rows
        ]


def _encode(value: Any) -> Any:
    if isinstance(value, dict | list):
        return _dumps(value)
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, bool):
        return 1 if value else 0
    return value


R = TypeVar("R", bound=BaseModel)


class SqliteAgents(_Repo):
    """Agent network records. Rows are pydantic records stored column by column; dict/list
    fields as JSON, datetimes as ISO text, booleans as INTEGER (portable SQL)."""

    _JSON = frozenset(
        {
            "definition",
            "config",
            "categories",
            "selection",
            "report",
            "error",
            "body",
            "detail",
            "reasons",
        }
    )
    _BOOL = frozenset({"enabled", "included"})

    def _insert(self, table: str, rec: BaseModel) -> None:
        data = rec.model_dump()
        cols = ", ".join(data)
        marks = ", ".join("?" for _ in data)
        self.c.execute(
            f"INSERT INTO {table} ({cols}) VALUES ({marks})",  # noqa: S608
            tuple(_encode(v) for v in data.values()),
        )

    def _load(self, cls: type[R], row: sqlite3.Row) -> R:
        data: dict[str, Any] = {}
        for key in row.keys():  # noqa: SIM118 - sqlite3.Row is not a mapping
            v = row[key]
            if key in self._JSON and isinstance(v, str):
                v = json.loads(v)
            elif key in self._BOOL:
                v = bool(v)
            data[key] = v
        return cls(**data)

    def _all(self, cls: type[R], sql: str, args: tuple[Any, ...]) -> list[R]:
        return [self._load(cls, r) for r in self.c.execute(sql, args).fetchall()]

    # definitions and settings
    def put_definition(self, row: AgentDefinitionRow) -> bool:
        exists = self.c.execute(
            "SELECT digest FROM agent_definition WHERE agent_id = ? AND version = ?",
            (row.agent_id, row.version),
        ).fetchone()
        if exists is not None:
            return False
        self._insert("agent_definition", row)
        return True

    def definition(self, agent_id: str, version: str) -> AgentDefinitionRow | None:
        rows = self._all(
            AgentDefinitionRow,
            "SELECT * FROM agent_definition WHERE agent_id = ? AND version = ?",
            (agent_id, version),
        )
        return rows[0] if rows else None

    def definitions(self, agent_id: str | None = None) -> Sequence[AgentDefinitionRow]:
        return self._all(
            AgentDefinitionRow,
            "SELECT * FROM agent_definition WHERE (? IS NULL OR agent_id = ?)"
            " ORDER BY agent_id, created_at",
            (agent_id, agent_id),
        )

    def setting(self, agent_id: str) -> AgentSettingRow | None:
        rows = self._all(
            AgentSettingRow, "SELECT * FROM agent_setting WHERE agent_id = ?", (agent_id,)
        )
        return rows[0] if rows else None

    def put_setting(self, row: AgentSettingRow) -> None:
        self.c.execute("DELETE FROM agent_setting WHERE agent_id = ?", (row.agent_id,))
        self._insert("agent_setting", row)

    # runs
    def insert_run(self, run: AgentRunRecord) -> None:
        self._insert("agent_run", run)

    def update_run(self, run: AgentRunRecord) -> None:
        data = run.model_dump()
        sets = ", ".join(f"{k} = ?" for k in data if k != "id")
        self.c.execute(
            f"UPDATE agent_run SET {sets} WHERE id = ?",  # noqa: S608
            (*(_encode(v) for k, v in data.items() if k != "id"), run.id),
        )

    def get_run(self, run_id: str) -> AgentRunRecord | None:
        rows = self._all(AgentRunRecord, "SELECT * FROM agent_run WHERE id = ?", (run_id,))
        return rows[0] if rows else None

    def runs(
        self, *, statuses: Sequence[str] | None = None, limit: int = 50, offset: int = 0
    ) -> Sequence[AgentRunRecord]:
        if statuses is not None:
            marks = ", ".join("?" for _ in statuses) or "NULL"
            return self._all(
                AgentRunRecord,
                f"SELECT * FROM agent_run WHERE status IN ({marks})"  # noqa: S608
                " ORDER BY created_at DESC LIMIT ? OFFSET ?",
                (*statuses, limit, offset),
            )
        return self._all(
            AgentRunRecord,
            "SELECT * FROM agent_run ORDER BY created_at DESC LIMIT ? OFFSET ?",
            (limit, offset),
        )

    # assignments and dependencies
    def insert_assignment(self, a: AgentAssignmentRecord) -> None:
        self._insert("agent_assignment", a)

    def update_assignment(self, a: AgentAssignmentRecord) -> None:
        self.c.execute(
            "UPDATE agent_assignment SET status = ?, attempt = ?, error = ?, updated_at = ?,"
            " started_at = ?, finished_at = ? WHERE id = ?",
            (
                a.status,
                a.attempt,
                _dumps(a.error),
                a.updated_at.isoformat(),
                _encode(a.started_at),
                _encode(a.finished_at),
                a.id,
            ),
        )

    def assignments(self, run_id: str) -> Sequence[AgentAssignmentRecord]:
        return self._all(
            AgentAssignmentRecord,
            "SELECT * FROM agent_assignment WHERE run_id = ? ORDER BY seq",
            (run_id,),
        )

    def add_dependency(self, d: AgentDependencyRow) -> None:
        self._insert("agent_dependency", d)

    def dependencies(self, run_id: str) -> Sequence[AgentDependencyRow]:
        return self._all(
            AgentDependencyRow,
            "SELECT * FROM agent_dependency WHERE run_id = ? ORDER BY assignment_id, depends_on",
            (run_id,),
        )

    # messages, results, events, memory access
    def _next(self, table: str, run_id: str) -> int:
        row = self.c.execute(
            f"SELECT MAX(seq) FROM {table} WHERE run_id = ?",  # noqa: S608
            (run_id,),
        ).fetchone()
        return int(row[0] or 0) + 1

    def add_message(self, m: AgentMessageRow) -> AgentMessageRow:
        m = m.model_copy(update={"seq": self._next("agent_message", m.run_id)})
        self._insert("agent_message", m)
        return m

    def messages(self, run_id: str) -> Sequence[AgentMessageRow]:
        return self._all(
            AgentMessageRow, "SELECT * FROM agent_message WHERE run_id = ? ORDER BY seq", (run_id,)
        )

    def insert_result(self, r: AgentResultRow) -> None:
        """Insert-only: a second result for the same assignment is an integrity error."""
        self._insert("agent_result", r)

    def results(self, run_id: str) -> Sequence[AgentResultRow]:
        return self._all(
            AgentResultRow,
            "SELECT * FROM agent_result WHERE run_id = ? ORDER BY created_at, assignment_id",
            (run_id,),
        )

    def add_event(self, e: AgentEventRow) -> AgentEventRow:
        e = e.model_copy(update={"seq": self._next("agent_event", e.run_id)})
        self._insert("agent_event", e)
        return e

    def events(self, run_id: str) -> Sequence[AgentEventRow]:
        return self._all(
            AgentEventRow, "SELECT * FROM agent_event WHERE run_id = ? ORDER BY seq", (run_id,)
        )

    def add_memory_access(self, a: AgentMemoryAccessRow) -> None:
        self._insert("agent_memory_access", a)

    def memory_accesses(self, run_id: str) -> Sequence[AgentMemoryAccessRow]:
        return self._all(
            AgentMemoryAccessRow,
            "SELECT * FROM agent_memory_access WHERE run_id = ? ORDER BY assignment_id, rank",
            (run_id,),
        )


class SqliteTools(SqliteAgents):
    """Tool definitions, settings, executions, events and taint scopes (Day 11)."""

    _JSON = frozenset(
        {
            "definition",
            "arguments",
            "capabilities",
            "taint_sources",
            "origin",
            "decision",
            "result",
            "provenance",
            "error",
            "metrics",
            "detail",
        }
    )
    _BOOL = frozenset({"enabled", "tainted"})

    def put_tool_definition(self, row: ToolDefinitionRow) -> bool:
        exists = self.c.execute(
            "SELECT 1 FROM tool_definition WHERE tool_id = ? AND version = ?",
            (row.tool_id, row.version),
        ).fetchone()
        if exists is not None:
            return False
        self._insert("tool_definition", row)
        return True

    def tool_definition(self, tool_id: str, version: str) -> ToolDefinitionRow | None:
        rows = self._all(
            ToolDefinitionRow,
            "SELECT * FROM tool_definition WHERE tool_id = ? AND version = ?",
            (tool_id, version),
        )
        return rows[0] if rows else None

    def tool_definitions(self, tool_id: str) -> Sequence[ToolDefinitionRow]:
        return self._all(
            ToolDefinitionRow,
            "SELECT * FROM tool_definition WHERE tool_id = ? ORDER BY created_at, version",
            (tool_id,),
        )

    def tool_setting(self, tool_id: str) -> ToolSettingRow | None:
        rows = self._all(ToolSettingRow, "SELECT * FROM tool_setting WHERE tool_id = ?", (tool_id,))
        return rows[0] if rows else None

    def put_tool_setting(self, row: ToolSettingRow) -> None:
        self.c.execute("DELETE FROM tool_setting WHERE tool_id = ?", (row.tool_id,))
        self._insert("tool_setting", row)

    def insert_execution(self, rec: ToolExecutionRecord) -> None:
        self._insert("tool_execution", rec)

    def update_execution(self, rec: ToolExecutionRecord) -> None:
        data = rec.model_dump()
        data.pop("id")
        sets = ", ".join(f"{k} = ?" for k in data)
        self.c.execute(
            f"UPDATE tool_execution SET {sets} WHERE id = ?",  # noqa: S608
            (*(_encode(v) for v in data.values()), rec.id),
        )

    def get_execution(self, execution_id: str) -> ToolExecutionRecord | None:
        rows = self._all(
            ToolExecutionRecord, "SELECT * FROM tool_execution WHERE id = ?", (execution_id,)
        )
        return rows[0] if rows else None

    def find_idempotent(self, actor: str, tool_id: str, key: str) -> ToolExecutionRecord | None:
        rows = self._all(
            ToolExecutionRecord,
            "SELECT * FROM tool_execution WHERE actor = ? AND tool_id = ? AND idempotency_key = ?",
            (actor, tool_id, key),
        )
        return rows[0] if rows else None

    def executions(
        self,
        *,
        statuses: Sequence[str] | None = None,
        tool_id: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> Sequence[ToolExecutionRecord]:
        where: list[str] = []
        args: list[Any] = []
        if statuses:
            where.append(f"status IN ({', '.join('?' for _ in statuses)})")
            args.extend(statuses)
        if tool_id:
            where.append("tool_id = ?")
            args.append(tool_id)
        sql = "SELECT * FROM tool_execution"
        if where:
            sql += " WHERE " + " AND ".join(where)
        sql += " ORDER BY created_at DESC, id LIMIT ? OFFSET ?"
        return self._all(ToolExecutionRecord, sql, (*args, limit, offset))

    def add_tool_event(self, e: ToolEventRow) -> ToolEventRow:
        row = self.c.execute(
            "SELECT MAX(seq) FROM tool_event WHERE execution_id = ?", (e.execution_id,)
        ).fetchone()
        e = e.model_copy(update={"seq": int(row[0] or 0) + 1})
        self._insert("tool_event", e)
        return e

    def tool_events(self, execution_id: str) -> Sequence[ToolEventRow]:
        return self._all(
            ToolEventRow,
            "SELECT * FROM tool_event WHERE execution_id = ? ORDER BY seq",
            (execution_id,),
        )

    def add_taint(self, row: ToolTaintRow) -> None:
        self.c.execute(
            "INSERT OR IGNORE INTO tool_taint (scope, execution_id, created_at) VALUES (?, ?, ?)",
            (row.scope, row.execution_id, row.created_at.isoformat()),
        )

    def taints(self, scopes: Sequence[str]) -> Sequence[ToolTaintRow]:
        if not scopes:
            return []
        marks = ", ".join("?" for _ in scopes)
        return self._all(
            ToolTaintRow,
            f"SELECT * FROM tool_taint WHERE scope IN ({marks}) ORDER BY created_at",  # noqa: S608
            tuple(scopes),
        )


class SqliteResearch(SqliteTools):
    """Content taint and research records (Day 12)."""

    _JSON = frozenset({"spec", "summary", "error", "output", "body"})
    _BOOL = frozenset()
    ITEM_TABLES = frozenset({"research_claim", "research_contradiction", "research_hypothesis"})

    # content taint
    def add_content_taint(self, row: ContentTaintRow) -> None:
        self.c.execute(
            "INSERT OR IGNORE INTO content_taint (scope, ref, kind, created_at)"
            " VALUES (?, ?, ?, ?)",
            (row.scope, row.ref, row.kind, row.created_at.isoformat()),
        )

    def content_taints(self, scopes: Sequence[str]) -> Sequence[ContentTaintRow]:
        if not scopes:
            return []
        marks = ", ".join("?" for _ in scopes)
        return self._all(
            ContentTaintRow,
            f"SELECT * FROM content_taint WHERE scope IN ({marks}) ORDER BY created_at",  # noqa: S608
            tuple(scopes),
        )

    # generic helpers
    def _update(self, table: str, key: str, rec: BaseModel) -> None:
        data = rec.model_dump()
        ident = data.pop(key)
        sets = ", ".join(f"{k} = ?" for k in data)
        self.c.execute(
            f"UPDATE {table} SET {sets} WHERE {key} = ?",  # noqa: S608
            (*(_encode(v) for v in data.values()), ident),
        )

    # projects and runs
    def insert_research(self, row: ResearchProjectRow) -> None:
        self._insert("research_project", row)

    def update_research(self, row: ResearchProjectRow) -> None:
        self._update("research_project", "id", row)

    def get_research(self, research_id: str) -> ResearchProjectRow | None:
        rows = self._all(
            ResearchProjectRow, "SELECT * FROM research_project WHERE id = ?", (research_id,)
        )
        return rows[0] if rows else None

    def list_research(
        self, *, project_id: str | None = None, limit: int = 50, offset: int = 0
    ) -> Sequence[ResearchProjectRow]:
        if project_id is None:
            return self._all(
                ResearchProjectRow,
                "SELECT * FROM research_project ORDER BY created_at DESC, id LIMIT ? OFFSET ?",
                (limit, offset),
            )
        return self._all(
            ResearchProjectRow,
            "SELECT * FROM research_project WHERE project_id = ?"
            " ORDER BY created_at DESC, id LIMIT ? OFFSET ?",
            (project_id, limit, offset),
        )

    def insert_research_run(self, row: ResearchRunRow) -> None:
        self._insert("research_run", row)

    def update_research_run(self, row: ResearchRunRow) -> None:
        self._update("research_run", "id", row)

    def get_research_run(self, run_id: str) -> ResearchRunRow | None:
        rows = self._all(ResearchRunRow, "SELECT * FROM research_run WHERE id = ?", (run_id,))
        return rows[0] if rows else None

    def research_runs(
        self, research_id: str | None = None, *, statuses: Sequence[str] | None = None
    ) -> Sequence[ResearchRunRow]:
        where, args = [], []
        if research_id is not None:
            where.append("research_id = ?")
            args.append(research_id)
        if statuses:
            where.append(f"status IN ({', '.join('?' for _ in statuses)})")
            args.extend(statuses)
        sql = "SELECT * FROM research_run"
        if where:
            sql += " WHERE " + " AND ".join(where)
        return self._all(ResearchRunRow, sql + " ORDER BY created_at, seq", tuple(args))

    def put_stage(self, row: ResearchStageRow) -> None:
        self.c.execute(
            "DELETE FROM research_stage WHERE run_id = ? AND stage = ?", (row.run_id, row.stage)
        )
        self._insert("research_stage", row)

    def stages(self, run_id: str) -> Sequence[ResearchStageRow]:
        return self._all(
            ResearchStageRow,
            "SELECT * FROM research_stage WHERE run_id = ? ORDER BY seq",
            (run_id,),
        )

    # sources and documents
    def insert_source(self, row: ResearchSourceRow) -> None:
        self._insert("research_source", row)

    def update_source(self, row: ResearchSourceRow) -> None:
        self._update("research_source", "id", row)

    def get_source(self, source_id: str) -> ResearchSourceRow | None:
        rows = self._all(
            ResearchSourceRow, "SELECT * FROM research_source WHERE id = ?", (source_id,)
        )
        return rows[0] if rows else None

    def find_source(self, research_id: str, kind: str, ref: str) -> ResearchSourceRow | None:
        rows = self._all(
            ResearchSourceRow,
            "SELECT * FROM research_source WHERE research_id = ? AND kind = ? AND ref = ?",
            (research_id, kind, ref),
        )
        return rows[0] if rows else None

    def sources(self, research_ids: Sequence[str]) -> Sequence[ResearchSourceRow]:
        if not research_ids:
            return []
        marks = ", ".join("?" for _ in research_ids)
        return self._all(
            ResearchSourceRow,
            f"SELECT * FROM research_source WHERE research_id IN ({marks})"  # noqa: S608
            " ORDER BY created_at, id",
            tuple(research_ids),
        )

    def put_document(self, row: ResearchDocumentRow) -> None:
        self.c.execute("DELETE FROM research_document WHERE source_id = ?", (row.source_id,))
        self._insert("research_document", row)

    def get_document(self, source_id: str) -> ResearchDocumentRow | None:
        rows = self._all(
            ResearchDocumentRow, "SELECT * FROM research_document WHERE source_id = ?", (source_id,)
        )
        return rows[0] if rows else None

    # evidence, claims, contradictions, hypotheses
    def insert_evidence(self, row: ResearchEvidenceRow) -> None:
        self._insert("research_evidence", row)

    def update_evidence(self, row: ResearchEvidenceRow) -> None:
        self._update("research_evidence", "id", row)

    def get_evidence(self, evidence_id: str) -> ResearchEvidenceRow | None:
        rows = self._all(
            ResearchEvidenceRow, "SELECT * FROM research_evidence WHERE id = ?", (evidence_id,)
        )
        return rows[0] if rows else None

    def evidence(self, run_id: str) -> Sequence[ResearchEvidenceRow]:
        return self._all(
            ResearchEvidenceRow,
            "SELECT * FROM research_evidence WHERE run_id = ? ORDER BY created_at, id",
            (run_id,),
        )

    def insert_item(self, table: str, row: ResearchItemRow) -> None:
        if table not in self.ITEM_TABLES:
            raise ValueError(table)
        self._insert(table, row)

    def items(self, table: str, run_id: str) -> Sequence[ResearchItemRow]:
        if table not in self.ITEM_TABLES:
            raise ValueError(table)
        return self._all(
            ResearchItemRow,
            f"SELECT * FROM {table} WHERE run_id = ? ORDER BY created_at, id",  # noqa: S608
            (run_id,),
        )

    # citations and reports
    def put_citation(self, row: ResearchCitationRow) -> ResearchCitationRow:
        rows = self._all(
            ResearchCitationRow,
            "SELECT * FROM research_citation WHERE research_id = ? AND source_id = ?",
            (row.research_id, row.source_id),
        )
        if rows:
            return rows[0]
        self._insert("research_citation", row)
        return row

    def citations(self, research_id: str) -> Sequence[ResearchCitationRow]:
        return self._all(
            ResearchCitationRow,
            "SELECT * FROM research_citation WHERE research_id = ? ORDER BY created_at, label",
            (research_id,),
        )

    def put_report(self, row: ResearchReportRow) -> None:
        self.c.execute("DELETE FROM research_report WHERE run_id = ?", (row.run_id,))
        self._insert("research_report", row)

    def get_report(self, run_id: str) -> ResearchReportRow | None:
        rows = self._all(
            ResearchReportRow, "SELECT * FROM research_report WHERE run_id = ?", (run_id,)
        )
        return rows[0] if rows else None


class SqliteScientific(SqliteResearch):
    """Computation records (Day 13)."""

    _JSON = frozenset({"record", "context"})
    _BOOL = frozenset()

    def insert_computation(self, row: ComputationRow) -> None:
        self._insert("scientific_computation", row)

    def update_computation_context(
        self, computation_id: str, *, research_id: str | None, context: dict[str, Any]
    ) -> None:
        self.c.execute(
            "UPDATE scientific_computation SET research_id = ?, context = ? WHERE id = ?",
            (research_id, _dumps(context), computation_id),
        )

    def get_computation(self, computation_id: str) -> ComputationRow | None:
        rows = self._all(
            ComputationRow, "SELECT * FROM scientific_computation WHERE id = ?", (computation_id,)
        )
        return rows[0] if rows else None

    def computations(
        self,
        *,
        execution_id: str | None = None,
        research_id: str | None = None,
        operation: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> Sequence[ComputationRow]:
        where, args = [], []
        for col, val in (
            ("execution_id", execution_id),
            ("research_id", research_id),
            ("operation", operation),
        ):
            if val is not None:
                where.append(f"{col} = ?")
                args.append(val)
        clause = f"WHERE {' AND '.join(where)}" if where else ""
        return self._all(
            ComputationRow,
            f"SELECT * FROM scientific_computation {clause} "  # noqa: S608
            "ORDER BY created_at DESC, id LIMIT ? OFFSET ?",
            (*args, limit, offset),
        )


class SqliteEngineering(SqliteResearch):
    """Engineering analyses (Day 15)."""

    _JSON = frozenset({"record"})
    _BOOL = frozenset()

    def insert_analysis(self, row: EngineeringAnalysisRow) -> None:
        self._insert("engineering_analysis", row)

    def get_analysis(self, analysis_id: str) -> EngineeringAnalysisRow | None:
        rows = self._all(
            EngineeringAnalysisRow,
            "SELECT * FROM engineering_analysis WHERE id = ?",
            (analysis_id,),
        )
        return rows[0] if rows else None

    def analyses(
        self,
        *,
        research_id: str | None = None,
        status: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> Sequence[EngineeringAnalysisRow]:
        where, args = [], []
        for col, val in (("research_id", research_id), ("status", status)):
            if val is not None:
                where.append(f"{col} = ?")
                args.append(val)
        clause = f"WHERE {' AND '.join(where)}" if where else ""
        return self._all(
            EngineeringAnalysisRow,
            f"SELECT * FROM engineering_analysis {clause} "  # noqa: S608
            "ORDER BY created_at DESC, id LIMIT ? OFFSET ?",
            (*args, limit, offset),
        )


class SqliteProgramming(SqliteResearch):
    """Programming records (Day 16)."""

    _JSON = frozenset({"record"})
    _BOOL = frozenset()

    def insert_record(self, row: ProgrammingRecordRow) -> None:
        self._insert("programming_record", row)

    def update_record(self, row: ProgrammingRecordRow) -> None:
        self._update("programming_record", "id", row)

    def get_record(self, record_id: str) -> ProgrammingRecordRow | None:
        rows = self._all(
            ProgrammingRecordRow, "SELECT * FROM programming_record WHERE id = ?", (record_id,)
        )
        return rows[0] if rows else None

    def records(
        self,
        *,
        kind: str | None = None,
        research_id: str | None = None,
        status: str | None = None,
        parent_id: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> Sequence[ProgrammingRecordRow]:
        where, args = [], []
        for col, val in (
            ("kind", kind),
            ("research_id", research_id),
            ("status", status),
            ("parent_id", parent_id),
        ):
            if val is not None:
                where.append(f"{col} = ?")
                args.append(val)
        clause = f"WHERE {' AND '.join(where)}" if where else ""
        return self._all(
            ProgrammingRecordRow,
            f"SELECT * FROM programming_record {clause} "  # noqa: S608
            "ORDER BY created_at DESC, id LIMIT ? OFFSET ?",
            (*args, limit, offset),
        )


class SqliteDiscovery(SqliteResearch):
    """Discovery projects and their append-only transition log (Day 17)."""

    _JSON = frozenset({"state", "record"})
    _BOOL = frozenset()

    def insert_project(self, row: DiscoveryProjectRow) -> None:
        self._insert("discovery_project", row)

    def update_project(self, row: DiscoveryProjectRow, *, expected_version: int) -> bool:
        data = row.model_dump()
        ident = data.pop("id")
        sets = ", ".join(f"{k} = ?" for k in data)
        cur = self.c.execute(
            f"UPDATE discovery_project SET {sets} WHERE id = ? AND version = ?",  # noqa: S608
            (*(_encode(v) for v in data.values()), ident, expected_version),
        )
        return cur.rowcount == 1

    def get_project(self, discovery_id: str) -> DiscoveryProjectRow | None:
        rows = self._all(
            DiscoveryProjectRow, "SELECT * FROM discovery_project WHERE id = ?", (discovery_id,)
        )
        return rows[0] if rows else None

    def projects(
        self, *, research_id: str | None = None, limit: int = 50, offset: int = 0
    ) -> Sequence[DiscoveryProjectRow]:
        if research_id is not None:
            return self._all(
                DiscoveryProjectRow,
                "SELECT * FROM discovery_project WHERE research_id = ? "
                "ORDER BY updated_at DESC, id LIMIT ? OFFSET ?",
                (research_id, limit, offset),
            )
        return self._all(
            DiscoveryProjectRow,
            "SELECT * FROM discovery_project ORDER BY updated_at DESC, id LIMIT ? OFFSET ?",
            (limit, offset),
        )

    def delete_project(self, discovery_id: str) -> bool:
        cur = self.c.execute("DELETE FROM discovery_project WHERE id = ?", (discovery_id,))
        return cur.rowcount == 1

    def insert_transition(self, row: DiscoveryTransitionRow) -> None:
        self._insert("discovery_transition", row)

    def transitions(self, discovery_id: str) -> Sequence[DiscoveryTransitionRow]:
        return self._all(
            DiscoveryTransitionRow,
            "SELECT * FROM discovery_transition WHERE discovery_id = ? ORDER BY created_at, id",
            (discovery_id,),
        )


class SqliteConcepts(SqliteResearch):
    """Concept projects and their append-only lifecycle log (Day 19)."""

    _JSON = frozenset({"state", "record"})
    _BOOL = frozenset()

    def insert_project(self, row: ConceptProjectRow) -> None:
        self._insert("concept_project", row)

    def update_project(self, row: ConceptProjectRow, *, expected_version: int) -> bool:
        data = row.model_dump()
        ident = data.pop("id")
        sets = ", ".join(f"{k} = ?" for k in data)
        cur = self.c.execute(
            f"UPDATE concept_project SET {sets} WHERE id = ? AND version = ?",  # noqa: S608
            (*(_encode(v) for v in data.values()), ident, expected_version),
        )
        return cur.rowcount == 1

    def get_project(self, concept_id: str) -> ConceptProjectRow | None:
        rows = self._all(
            ConceptProjectRow, "SELECT * FROM concept_project WHERE id = ?", (concept_id,)
        )
        return rows[0] if rows else None

    def projects(self, *, limit: int = 50, offset: int = 0) -> Sequence[ConceptProjectRow]:
        return self._all(
            ConceptProjectRow,
            "SELECT * FROM concept_project ORDER BY updated_at DESC, id LIMIT ? OFFSET ?",
            (limit, offset),
        )

    def delete_project(self, concept_id: str) -> bool:
        cur = self.c.execute("DELETE FROM concept_project WHERE id = ?", (concept_id,))
        return cur.rowcount == 1

    def insert_transition(self, row: ConceptTransitionRow) -> None:
        self._insert("concept_transition", row)

    def transitions(self, concept_id: str) -> Sequence[ConceptTransitionRow]:
        return self._all(
            ConceptTransitionRow,
            "SELECT * FROM concept_transition WHERE concept_id = ? ORDER BY created_at, id",
            (concept_id,),
        )


class SqliteDesign(SqliteResearch):
    """Parametric designs and their append-only specification versions (Day 20)."""

    _JSON = frozenset({"state", "spec"})
    _BOOL = frozenset()

    def insert_project(self, row: DesignProjectRow) -> None:
        self._insert("design_project", row)

    def update_project(self, row: DesignProjectRow, *, expected_version: int) -> bool:
        data = row.model_dump()
        ident = data.pop("id")
        sets = ", ".join(f"{k} = ?" for k in data)
        cur = self.c.execute(
            f"UPDATE design_project SET {sets} WHERE id = ? AND version = ?",  # noqa: S608
            (*(_encode(v) for v in data.values()), ident, expected_version),
        )
        return cur.rowcount == 1

    def get_project(self, design_id: str) -> DesignProjectRow | None:
        rows = self._all(
            DesignProjectRow, "SELECT * FROM design_project WHERE id = ?", (design_id,)
        )
        return rows[0] if rows else None

    def projects(
        self, *, concept_id: str | None = None, limit: int = 50, offset: int = 0
    ) -> Sequence[DesignProjectRow]:
        if concept_id is not None:
            return self._all(
                DesignProjectRow,
                "SELECT * FROM design_project WHERE concept_id = ? "
                "ORDER BY updated_at DESC, id LIMIT ? OFFSET ?",
                (concept_id, limit, offset),
            )
        return self._all(
            DesignProjectRow,
            "SELECT * FROM design_project ORDER BY updated_at DESC, id LIMIT ? OFFSET ?",
            (limit, offset),
        )

    def delete_project(self, design_id: str) -> bool:
        cur = self.c.execute("DELETE FROM design_project WHERE id = ?", (design_id,))
        return cur.rowcount == 1

    def insert_version(self, row: DesignVersionRow) -> None:
        self._insert("design_version", row)

    def versions(self, design_id: str) -> Sequence[DesignVersionRow]:
        return self._all(
            DesignVersionRow,
            "SELECT * FROM design_version WHERE design_id = ? ORDER BY spec_version",
            (design_id,),
        )


class SqliteGeometry(SqliteResearch):
    """Geometry models and their append-only specification versions (Day 21)."""

    _JSON = frozenset({"state", "spec"})
    _BOOL = frozenset()

    def insert_project(self, row: GeometryProjectRow) -> None:
        self._insert("geometry_project", row)

    def update_project(self, row: GeometryProjectRow, *, expected_version: int) -> bool:
        data = row.model_dump()
        ident = data.pop("id")
        sets = ", ".join(f"{k} = ?" for k in data)
        cur = self.c.execute(
            f"UPDATE geometry_project SET {sets} WHERE id = ? AND version = ?",  # noqa: S608
            (*(_encode(v) for v in data.values()), ident, expected_version),
        )
        return cur.rowcount == 1

    def get_project(self, geometry_id: str) -> GeometryProjectRow | None:
        rows = self._all(
            GeometryProjectRow, "SELECT * FROM geometry_project WHERE id = ?", (geometry_id,)
        )
        return rows[0] if rows else None

    def projects(
        self, *, design_id: str | None = None, limit: int = 50, offset: int = 0
    ) -> Sequence[GeometryProjectRow]:
        if design_id is not None:
            return self._all(
                GeometryProjectRow,
                "SELECT * FROM geometry_project WHERE design_id = ? "
                "ORDER BY updated_at DESC, id LIMIT ? OFFSET ?",
                (design_id, limit, offset),
            )
        return self._all(
            GeometryProjectRow,
            "SELECT * FROM geometry_project ORDER BY updated_at DESC, id LIMIT ? OFFSET ?",
            (limit, offset),
        )

    def delete_project(self, geometry_id: str) -> bool:
        cur = self.c.execute("DELETE FROM geometry_project WHERE id = ?", (geometry_id,))
        return cur.rowcount == 1

    def insert_version(self, row: GeometryVersionRow) -> None:
        self._insert("geometry_version", row)

    def versions(self, geometry_id: str) -> Sequence[GeometryVersionRow]:
        return self._all(
            GeometryVersionRow,
            "SELECT * FROM geometry_version WHERE geometry_id = ? ORDER BY spec_version",
            (geometry_id,),
        )


class SqliteReality(SqliteResearch):
    """Reality Engine scenes and their append-only document versions (Day 4, Phase C)."""

    _JSON = frozenset({"document", "state", "changes"})
    _BOOL = frozenset()

    def insert_scene(self, row: RealitySceneRow) -> None:
        self._insert("reality_scene", row)

    def update_scene(self, row: RealitySceneRow, *, expected_version: int) -> bool:
        data = row.model_dump()
        ident = data.pop("id")
        sets = ", ".join(f"{k} = ?" for k in data)
        cur = self.c.execute(
            f"UPDATE reality_scene SET {sets} WHERE id = ? AND version = ?",  # noqa: S608
            (*(_encode(v) for v in data.values()), ident, expected_version),
        )
        return cur.rowcount == 1

    def get_scene(self, scene_id: str) -> RealitySceneRow | None:
        rows = self._all(RealitySceneRow, "SELECT * FROM reality_scene WHERE id = ?", (scene_id,))
        return rows[0] if rows else None

    def scenes(self, *, limit: int = 50, offset: int = 0) -> Sequence[RealitySceneRow]:
        return self._all(
            RealitySceneRow,
            "SELECT * FROM reality_scene ORDER BY updated_at DESC, id LIMIT ? OFFSET ?",
            (limit, offset),
        )

    def delete_scene(self, scene_id: str) -> bool:
        cur = self.c.execute("DELETE FROM reality_scene WHERE id = ?", (scene_id,))
        return cur.rowcount == 1

    def insert_version(self, row: RealityVersionRow) -> None:
        self._insert("reality_version", row)

    def versions(self, scene_id: str) -> Sequence[RealityVersionRow]:
        return self._all(
            RealityVersionRow,
            "SELECT * FROM reality_version WHERE scene_id = ? ORDER BY scene_version",
            (scene_id,),
        )


class SqliteMissions(SqliteResearch):
    """Missions and their append-only event log (Mission Engine v0)."""

    _JSON = frozenset({"document", "detail"})
    _BOOL = frozenset()

    def insert_mission(self, row: MissionRow) -> None:
        self._insert("mission", row)

    def update_mission(self, row: MissionRow, *, expected_version: int) -> bool:
        data = row.model_dump()
        ident = data.pop("id")
        sets = ", ".join(f"{k} = ?" for k in data)
        cur = self.c.execute(
            f"UPDATE mission SET {sets} WHERE id = ? AND version = ?",  # noqa: S608
            (*(_encode(v) for v in data.values()), ident, expected_version),
        )
        return cur.rowcount == 1

    def get_mission(self, mission_id: str) -> MissionRow | None:
        rows = self._all(MissionRow, "SELECT * FROM mission WHERE id = ?", (mission_id,))
        return rows[0] if rows else None

    def missions(self, *, limit: int = 50, offset: int = 0) -> Sequence[MissionRow]:
        return self._all(
            MissionRow,
            "SELECT * FROM mission ORDER BY updated_at DESC, id LIMIT ? OFFSET ?",
            (limit, offset),
        )

    def add_mission_event(self, row: MissionEventRow) -> None:
        self._insert("mission_event", row)

    def mission_events(self, mission_id: str, *, after: int = 0) -> Sequence[MissionEventRow]:
        return self._all(
            MissionEventRow,
            "SELECT * FROM mission_event WHERE mission_id = ? AND seq > ? ORDER BY seq",
            (mission_id, after),
        )

    def last_seq(self, mission_id: str) -> int:
        row = self.c.execute(
            "SELECT COALESCE(MAX(seq), 0) FROM mission_event WHERE mission_id = ?", (mission_id,)
        ).fetchone()
        return int(row[0])


class SqliteJobs(SqliteResearch):
    """Durable job queue rows (``vector.jobs``). Claiming happens inside the caller's IMMEDIATE
    transaction, so a job is handed to exactly one worker. Times are compared in Python (ISO
    strings with and without microseconds do not order correctly as text)."""

    _JSON = frozenset({"payload", "result", "error"})
    _BOOL = frozenset()

    def insert_job(self, row: JobRow) -> bool:
        """False when an active job with the same dedup key exists (nothing is inserted)."""
        if row.dedup_key is not None and self.active_job(row.dedup_key) is not None:
            return False
        self._insert("job", row)
        return True

    def get_job(self, job_id: str) -> JobRow | None:
        rows = self._all(JobRow, "SELECT * FROM job WHERE id = ?", (job_id,))
        return rows[0] if rows else None

    def update_job(self, row: JobRow) -> None:
        data = row.model_dump()
        ident = data.pop("id")
        sets = ", ".join(f"{k} = ?" for k in data)
        self.c.execute(
            f"UPDATE job SET {sets} WHERE id = ?",  # noqa: S608
            (*(_encode(v) for v in data.values()), ident),
        )

    def claim_job(
        self, *, kinds: Sequence[str], owner: str, now: datetime, lease_until: datetime
    ) -> JobRow | None:
        if not kinds:
            return None
        marks = ",".join("?" * len(kinds))
        candidates = self._all(
            JobRow,
            f"SELECT * FROM job WHERE status = 'queued' AND kind IN ({marks})"  # noqa: S608
            " ORDER BY priority DESC, created_at LIMIT 200",
            tuple(kinds),
        )
        for job in candidates:
            if job.run_after <= now:
                claimed = job.model_copy(
                    update={
                        "status": "running",
                        "attempts": job.attempts + 1,
                        "lease_owner": owner,
                        "lease_until": lease_until,
                        "started_at": now,
                        "updated_at": now,
                    }
                )
                self.update_job(claimed)
                return claimed
        return None

    def jobs(
        self,
        *,
        statuses: Sequence[str] | None = None,
        kinds: Sequence[str] | None = None,
        limit: int = 100,
        offset: int = 0,
    ) -> Sequence[JobRow]:
        where: list[str] = []
        args: list[Any] = []
        if statuses:
            where.append(f"status IN ({','.join('?' * len(statuses))})")
            args.extend(statuses)
        if kinds:
            where.append(f"kind IN ({','.join('?' * len(kinds))})")
            args.extend(kinds)
        sql = "SELECT * FROM job" + (" WHERE " + " AND ".join(where) if where else "")  # noqa: S608
        return self._all(
            JobRow,
            sql + " ORDER BY created_at DESC, id LIMIT ? OFFSET ?",
            (*args, limit, offset),
        )

    def active_job(self, dedup_key: str) -> JobRow | None:
        rows = self._all(
            JobRow,
            "SELECT * FROM job WHERE dedup_key = ? AND status IN ('queued', 'running')",
            (dedup_key,),
        )
        return rows[0] if rows else None


class SqliteKnowledge(SqliteResearch):
    """Knowledge-graph projection rows (ADR-0032). ``replace_origin`` swaps everything one
    research states in one go: its own nodes and edges are deleted and written again, shared
    nodes are upserted, and shared nodes no edge refers to any more are removed."""

    _JSON = frozenset({"props"})
    _BOOL = frozenset()

    def replace_origin(
        self,
        origin: str,
        nodes: Sequence[KnowledgeNodeRow],
        shared: Sequence[KnowledgeNodeRow],
        edges: Sequence[KnowledgeEdgeRow],
    ) -> None:
        self.c.execute("DELETE FROM knowledge_edge WHERE origin = ?", (origin,))
        self.c.execute(
            "DELETE FROM knowledge_edge"
            " WHERE src IN (SELECT id FROM knowledge_node WHERE origin = ?)"
            " OR dst IN (SELECT id FROM knowledge_node WHERE origin = ?)",
            (origin, origin),
        )
        self.c.execute("DELETE FROM knowledge_node WHERE origin = ?", (origin,))
        for n in nodes:
            self._insert("knowledge_node", n)
        for n in shared:
            self.c.execute(
                "INSERT INTO knowledge_node (id, kind, key, label, origin, project_id, record_ref,"
                " props, created_at, updated_at) VALUES (?, ?, ?, ?, NULL, ?, ?, ?, ?, ?)"
                " ON CONFLICT(id) DO UPDATE SET label = excluded.label, props = excluded.props,"
                " updated_at = excluded.updated_at",
                (
                    n.id,
                    n.kind,
                    n.key,
                    n.label,
                    n.project_id,
                    n.record_ref,
                    _encode(n.props),
                    n.created_at.isoformat(),
                    n.updated_at.isoformat(),
                ),
            )
        for e in edges:
            self.c.execute(
                "INSERT OR IGNORE INTO knowledge_edge"
                " (id, src, dst, kind, origin, basis, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (e.id, e.src, e.dst, e.kind, e.origin, e.basis, e.created_at.isoformat()),
            )
        self.c.execute(
            "DELETE FROM knowledge_node WHERE origin IS NULL AND NOT EXISTS ("
            "SELECT 1 FROM knowledge_edge e WHERE e.src = knowledge_node.id"
            " OR e.dst = knowledge_node.id)"
        )

    def get_node(self, node_id: str) -> KnowledgeNodeRow | None:
        rows = self._all(KnowledgeNodeRow, "SELECT * FROM knowledge_node WHERE id = ?", (node_id,))
        return rows[0] if rows else None

    def nodes(self, node_ids: Sequence[str]) -> Sequence[KnowledgeNodeRow]:
        out: list[KnowledgeNodeRow] = []
        ids = list(dict.fromkeys(node_ids))
        for i in range(0, len(ids), 500):
            chunk = ids[i : i + 500]
            out.extend(
                self._all(
                    KnowledgeNodeRow,
                    f"SELECT * FROM knowledge_node WHERE id IN ({','.join('?' * len(chunk))})",  # noqa: S608
                    tuple(chunk),
                )
            )
        return out

    def nodes_of_origin(self, origin: str) -> Sequence[KnowledgeNodeRow]:
        return self._all(
            KnowledgeNodeRow,
            "SELECT * FROM knowledge_node WHERE origin = ? ORDER BY kind, id",
            (origin,),
        )

    def edges_touching(self, node_ids: Sequence[str]) -> Sequence[KnowledgeEdgeRow]:
        out: dict[str, KnowledgeEdgeRow] = {}
        ids = list(dict.fromkeys(node_ids))
        for i in range(0, len(ids), 400):
            chunk = ids[i : i + 400]
            marks = ",".join("?" * len(chunk))
            for e in self._all(
                KnowledgeEdgeRow,
                f"SELECT * FROM knowledge_edge WHERE src IN ({marks}) OR dst IN ({marks})",  # noqa: S608
                (*chunk, *chunk),
            ):
                out[e.id] = e
        return list(out.values())

    def search_nodes(
        self, text: str, *, kinds: Sequence[str] | None = None, limit: int = 50
    ) -> Sequence[KnowledgeNodeRow]:
        pattern = "%" + text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
        sql = "SELECT * FROM knowledge_node WHERE label LIKE ? ESCAPE '\\'"
        args: list[Any] = [pattern]
        if kinds:
            sql += f" AND kind IN ({','.join('?' * len(kinds))})"
            args.extend(kinds)
        return self._all(KnowledgeNodeRow, sql + " ORDER BY kind, label LIMIT ?", (*args, limit))

    def counts(self) -> dict[str, int]:
        out = {
            f"nodes.{k}": n
            for k, n in self.c.execute("SELECT kind, COUNT(*) FROM knowledge_node GROUP BY kind")
        }
        out.update(
            {
                f"edges.{k}": n
                for k, n in self.c.execute(
                    "SELECT kind, COUNT(*) FROM knowledge_edge GROUP BY kind"
                )
            }
        )
        return out


@dataclass
class SqliteUnitOfWork:
    conn: sqlite3.Connection
    clock: HybridClock
    projects: SqliteProjects = field(init=False)
    conversations: SqliteConversations = field(init=False)
    messages: SqliteMessages = field(init=False)
    changes: SqliteChangeLog = field(init=False)
    usage: SqliteUsage = field(init=False)
    budget: SqliteBudget = field(init=False)
    routing: SqliteRouting = field(init=False)
    tasks: SqliteTasks = field(init=False)
    reasoning: SqliteReasoning = field(init=False)
    plans: SqlitePlans = field(init=False)
    memory: SqliteMemory = field(init=False)
    agents: SqliteAgents = field(init=False)
    tools: SqliteTools = field(init=False)
    research: SqliteResearch = field(init=False)
    scientific: SqliteScientific = field(init=False)
    engineering: SqliteEngineering = field(init=False)
    programming: SqliteProgramming = field(init=False)
    discovery: SqliteDiscovery = field(init=False)
    concepts: SqliteConcepts = field(init=False)
    design: SqliteDesign = field(init=False)
    geometry: SqliteGeometry = field(init=False)
    reality: SqliteReality = field(init=False)
    missions: SqliteMissions = field(init=False)
    jobs: SqliteJobs = field(init=False)
    knowledge: SqliteKnowledge = field(init=False)

    def __post_init__(self) -> None:
        self.tasks = SqliteTasks(self.conn)
        self.reasoning = SqliteReasoning(self.conn)
        self.plans = SqlitePlans(self.conn)
        self.memory = SqliteMemory(self.conn)
        self.agents = SqliteAgents(self.conn)
        self.tools = SqliteTools(self.conn)
        self.research = SqliteResearch(self.conn)
        self.scientific = SqliteScientific(self.conn)
        self.engineering = SqliteEngineering(self.conn)
        self.programming = SqliteProgramming(self.conn)
        self.discovery = SqliteDiscovery(self.conn)
        self.concepts = SqliteConcepts(self.conn)
        self.design = SqliteDesign(self.conn)
        self.geometry = SqliteGeometry(self.conn)
        self.reality = SqliteReality(self.conn)
        self.missions = SqliteMissions(self.conn)
        self.jobs = SqliteJobs(self.conn)
        self.knowledge = SqliteKnowledge(self.conn)
        self.usage = SqliteUsage(self.conn)
        self.budget = SqliteBudget(self.conn)
        self.routing = SqliteRouting(self.conn)
        self.projects = SqliteProjects(self.conn)
        self.conversations = SqliteConversations(self.conn)
        self.messages = SqliteMessages(self.conn)
        self.changes = SqliteChangeLog(self.conn, self.clock)


# ---- database ----------------------------------------------------------------------------


@dataclass(frozen=True)
class IntegrityReport:
    ok: bool
    integrity: str
    foreign_key_violations: int
    schema: MigrationStatus | None
    detail: str = ""

    def to_dict(self) -> dict[str, Any]:
        schema = self.schema
        return {
            "ok": self.ok,
            "integrity": self.integrity,
            "foreign_key_violations": self.foreign_key_violations,
            "schema_version": schema.current if schema else None,
            "schema_latest": schema.latest if schema else None,
            "pending_migrations": list(schema.pending) if schema else [],
            "detail": self.detail,
        }


class Database:
    """The relational store for one data directory (``<data_dir>/vector.db``)."""

    def __init__(self, path: Path, *, backup_dir: Path | None = None) -> None:
        self.path = path
        self.backup_dir = backup_dir or path.parent / "backups"
        self._lock = threading.RLock()
        self._conn: sqlite3.Connection | None = None
        self._clock: HybridClock | None = None

    # -- lifecycle ------------------------------------------------------------------------

    @classmethod
    def open(cls, path: Path, *, migrate: bool = True, backup_dir: Path | None = None) -> Database:
        """Open (creating if needed) and, by default, migrate to the latest schema.

        Pending migrations on a database that already holds data are preceded by an
        automatic backup, so a bad upgrade can always be undone with ``restore``.
        """
        db = cls(path, backup_dir=backup_dir)
        db._connect()
        if migrate:
            status = db.migration_status()
            if status.pending:
                if status.current > 0:
                    db.backup(reason=f"pre-migrate-{status.current}-to-{status.latest}")
                db.migrate()
            db._init_device()
        return db

    def _connect(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        if not self.path.exists():
            # Create 0600 *before* SQLite opens it; WAL/SHM files inherit these permissions.
            os.close(os.open(self.path, os.O_CREAT | os.O_WRONLY, 0o600))
        try:
            conn = connect(self.path)
            conn.isolation_level = None  # explicit transactions only
            conn.execute("SELECT count(*) FROM sqlite_master").fetchone()
        except sqlite3.DatabaseError as exc:
            raise _translate(exc, self.path) from exc
        self._conn = conn

    @property
    def conn(self) -> sqlite3.Connection:
        if self._conn is None:
            raise PersistenceError("database is closed")
        return self._conn

    def close(self) -> None:
        with self._lock:
            if self._conn is not None:
                with contextlib.suppress(sqlite3.Error):
                    self._conn.execute("PRAGMA optimize")
                self._conn.close()
                self._conn = None

    def _init_device(self) -> None:
        with self._lock:
            row = self.conn.execute("SELECT value FROM meta WHERE key = 'device_id'").fetchone()
            if row is None:
                device = secrets.token_hex(8)
                self.conn.execute(
                    "INSERT INTO meta (key, value) VALUES ('device_id', ?)", (device,)
                )
            else:
                device = str(row[0])
            self._clock = HybridClock(device)

    @property
    def device_id(self) -> str:
        if self._clock is None:
            raise PersistenceError("database is not migrated")
        return self._clock.device_id

    # -- transactions ---------------------------------------------------------------------

    @contextlib.contextmanager
    def transaction(self) -> Iterator[SqliteUnitOfWork]:
        if self._clock is None:
            raise PersistenceError("database is not migrated")
        with self._lock:
            conn = self.conn
            try:
                conn.execute("BEGIN IMMEDIATE")
            except sqlite3.DatabaseError as exc:
                raise _translate(exc, self.path) from exc
            try:
                yield SqliteUnitOfWork(conn, self._clock)
            except BaseException:
                conn.execute("ROLLBACK")
                raise
            try:
                conn.execute("COMMIT")
            except sqlite3.DatabaseError as exc:
                with contextlib.suppress(sqlite3.Error):
                    conn.execute("ROLLBACK")
                raise _translate(exc, self.path) from exc

    @contextlib.contextmanager
    def read(self) -> Iterator[SqliteUnitOfWork]:
        if self._clock is None:
            raise PersistenceError("database is not migrated")
        with self._lock:
            conn = self.conn
            conn.execute("BEGIN")  # consistent snapshot across several SELECTs
            try:
                yield SqliteUnitOfWork(conn, self._clock)
            except sqlite3.DatabaseError as exc:
                conn.execute("ROLLBACK")
                raise _translate(exc, self.path) from exc
            except BaseException:
                conn.execute("ROLLBACK")
                raise
            conn.execute("COMMIT")

    # -- schema ---------------------------------------------------------------------------

    def migration_status(self) -> MigrationStatus:
        with self._lock:
            return Migrator(self.conn).status()

    def migrate(self, target: int | None = None) -> list[tuple[str, int]]:
        with self._lock:
            steps = Migrator(self.conn).migrate(target)
            if self.migration_status().current == 0:
                self._clock = None
            elif self._clock is None:
                self._init_device()
            return steps

    # -- integrity & recovery -------------------------------------------------------------

    def check(self, *, full: bool = True) -> IntegrityReport:
        """``integrity_check`` (or the faster ``quick_check``) + FK check + schema check."""
        with self._lock:
            try:
                pragma = "integrity_check" if full else "quick_check"
                rows = self.conn.execute(f"PRAGMA {pragma}").fetchall()
                integrity = "; ".join(str(r[0]) for r in rows[:5])
                fk = len(self.conn.execute("PRAGMA foreign_key_check").fetchall())
            except sqlite3.DatabaseError as exc:
                return IntegrityReport(False, str(exc), 0, None, "database unreadable")
            try:
                schema: MigrationStatus | None = self.migration_status()
                detail = ""
            except PersistenceError as exc:
                schema, detail = None, str(exc)
        ok = integrity == "ok" and fk == 0 and schema is not None and schema.up_to_date
        if not detail and schema is not None and not schema.up_to_date:
            detail = f"pending migrations: {list(schema.pending)}"
        return IntegrityReport(ok, integrity, fk, schema, detail)

    def backup(self, dest: Path | None = None, *, reason: str = "manual") -> Path:
        """Online, consistent copy via SQLite's backup API (safe while in use)."""
        if not re.fullmatch(r"[a-z0-9-]{1,48}", reason):
            raise ValueError("reason must be lowercase letters, digits and dashes")
        if dest is None:
            self.backup_dir.mkdir(parents=True, exist_ok=True)
            with contextlib.suppress(OSError):
                self.backup_dir.chmod(0o700)
            stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")
            dest = self.backup_dir / f"vector-{stamp}-{reason}.db"
        if dest.exists():
            raise PersistenceError(f"refusing to overwrite existing file {dest}")
        dest.parent.mkdir(parents=True, exist_ok=True)
        with self._lock:
            target = sqlite3.connect(str(dest))
            try:
                self.conn.backup(target)
            except sqlite3.DatabaseError as exc:
                target.close()
                dest.unlink(missing_ok=True)
                raise _translate(exc, self.path) from exc
            target.close()
        with contextlib.suppress(OSError):
            dest.chmod(0o600)
        if reason.startswith("pre-"):
            self._prune_auto_backups()
        return dest

    def _prune_auto_backups(self) -> None:
        # Only automatic pre-operation backups rotate; manual backups are never deleted.
        auto = sorted(self.backup_dir.glob("vector-*-pre-*.db"))
        for old in auto[:-AUTO_BACKUPS_KEPT]:
            old.unlink(missing_ok=True)

    def list_backups(self) -> list[Path]:
        if not self.backup_dir.is_dir():
            return []
        return sorted(self.backup_dir.glob("vector-*.db"), reverse=True)

    @staticmethod
    def verify_file(path: Path) -> IntegrityReport:
        """Check a database file (e.g. a backup) without modifying it."""
        if not path.is_file():
            return IntegrityReport(False, "missing", 0, None, f"{path} does not exist")
        try:
            conn = connect(path, readonly=True)
        except sqlite3.DatabaseError as exc:
            return IntegrityReport(False, str(exc), 0, None, "not a readable database")
        try:
            rows = conn.execute("PRAGMA integrity_check").fetchall()
            integrity = "; ".join(str(r[0]) for r in rows[:5])
            fk = len(conn.execute("PRAGMA foreign_key_check").fetchall())
            has_ledger = conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='schema_migrations'"
            ).fetchone()
        except sqlite3.DatabaseError as exc:
            return IntegrityReport(False, str(exc), 0, None, "not a readable database")
        finally:
            conn.close()
        ok = integrity == "ok" and fk == 0 and has_ledger is not None
        return IntegrityReport(
            ok, integrity, fk, None, "" if has_ledger else "not a V.E.C.T.O.R. db"
        )

    def restore(self, source: Path) -> Path:
        """Replace the live database with a verified backup.

        Nothing is deleted: the current file (and its WAL/SHM) is moved aside to
        ``<name>.replaced-<timestamp>`` so the operation itself can be undone.
        Returns the path the previous database was moved to.
        """
        report = self.verify_file(source)
        if not report.ok:
            raise PersistenceError(
                f"backup failed verification: {report.integrity} {report.detail}"
            )
        with self._lock:
            if self._conn is not None:
                with contextlib.suppress(sqlite3.Error):
                    self._conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            self.close()
            stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")
            aside = self.path.with_name(f"{self.path.name}.replaced-{stamp}")
            if self.path.exists():
                os.replace(self.path, aside)
            for suffix in ("-wal", "-shm"):
                side = Path(f"{self.path}{suffix}")
                if side.exists():
                    os.replace(side, Path(f"{aside}{suffix}"))
            tmp = self.path.with_name(f"{self.path.name}.restoring")
            shutil.copyfile(source, tmp)
            with contextlib.suppress(OSError):
                tmp.chmod(0o600)
            os.replace(tmp, self.path)
            self._connect()
            self._clock = None
            status = self.migration_status()
            if status.pending:
                self.migrate()
            self._init_device()
        return aside
