"""Investigations and sources in the application's database (migration 0026). ``store`` is any
object with ``transaction()`` and ``read()`` whose unit of work has the SQLite ``conn``."""

from __future__ import annotations

import json
import secrets
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from vector.inquiry import benchmarks
from vector.inquiry.record import KINDS, RecordError

MOST_INVESTIGATIONS = 2000
MOST_SOURCES = 5000
MAX_STATE = 4_000_000


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


class LabStore:
    def __init__(self, store: Any) -> None:
        self.store = store

    # ---- investigations ---------------------------------------------------------------------
    def create(self, state: dict[str, Any], actor: str) -> str:
        key, now = "inv_" + secrets.token_hex(6), _now()
        with self.store.transaction() as uow:
            (n,) = uow.conn.execute("SELECT count(*) FROM lab_investigation").fetchone()
            if n >= MOST_INVESTIGATIONS:
                raise RecordError(f"at most {MOST_INVESTIGATIONS} investigations are kept")
            uow.conn.execute(
                "INSERT INTO lab_investigation (id, title, status, stage, actor, state, "
                "created_at, updated_at, version) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 1)",
                (
                    key,
                    state["title"],
                    state["status"],
                    state["stage"],
                    actor,
                    _text(state),
                    now,
                    now,
                ),
            )
        return key

    def get(self, key: str) -> dict[str, Any]:
        with self.store.read() as uow:
            row = uow.conn.execute(
                "SELECT state FROM lab_investigation WHERE id = ?", (key,)
            ).fetchone()
        if row is None:
            raise RecordError("there is no such investigation")
        state: dict[str, Any] = json.loads(row[0])
        return state

    def change(self, key: str, work: Callable[[dict[str, Any]], Any]) -> tuple[dict[str, Any], Any]:
        """Read, change and write in one transaction. Nothing is kept when ``work`` refuses."""
        with self.store.transaction() as uow:
            row = uow.conn.execute(
                "SELECT state FROM lab_investigation WHERE id = ?", (key,)
            ).fetchone()
            if row is None:
                raise RecordError("there is no such investigation")
            state = json.loads(row[0])
            out = work(state)
            uow.conn.execute(
                "UPDATE lab_investigation SET title = ?, status = ?, stage = ?, state = ?, "
                "updated_at = ?, version = version + 1 WHERE id = ?",
                (state["title"], state["status"], state["stage"], _text(state), _now(), key),
            )
        return state, out

    def all(self, limit: int = 100) -> list[dict[str, Any]]:
        with self.store.read() as uow:
            rows = uow.conn.execute(
                "SELECT id, title, status, stage, updated_at FROM lab_investigation "
                "ORDER BY updated_at DESC, id LIMIT ?",
                (max(1, min(limit, 500)),),
            ).fetchall()
        keys = ("id", "title", "status", "stage", "updated_at")
        return [dict(zip(keys, r, strict=True)) for r in rows]

    def delete(self, key: str) -> bool:
        with self.store.transaction() as uow:
            done = uow.conn.execute("DELETE FROM lab_investigation WHERE id = ?", (key,))
            return bool(done.rowcount)

    # ---- sources ----------------------------------------------------------------------------
    def add_source(self, kind: str, title: str, ref: str, actor: str, *, read: bool = False,
                   note: str = "") -> dict[str, Any]:  # fmt: skip
        if kind not in KINDS:
            raise RecordError(f"no kind {kind[:30]!r}; use one of {', '.join(KINDS)}")
        title, ref = " ".join(title.split())[:400], " ".join(ref.split())[:500]
        if not title or not ref:
            raise RecordError("a source needs a title and where to find it (DOI, page, address)")
        with self.store.transaction() as uow:
            held = uow.conn.execute(
                "SELECT id FROM lab_source WHERE title = ? AND ref = ?", (title, ref)
            ).fetchone()
            if held is None:
                (n,) = uow.conn.execute("SELECT count(*) FROM lab_source").fetchone()
                if n >= MOST_SOURCES:
                    raise RecordError(f"at most {MOST_SOURCES} sources are kept")
                key = "src_" + secrets.token_hex(6)
                uow.conn.execute(
                    "INSERT INTO lab_source (id, kind, title, ref, actor, read, note, created_at) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                    (key, kind, title, ref, actor, int(read), note.strip()[:1000], _now()),
                )
            else:
                key = held[0]
        return self.source(key)

    def source(self, key: str) -> dict[str, Any]:
        for s in builtin():
            if s["key"] == key:
                return s
        with self.store.read() as uow:
            row = uow.conn.execute(
                "SELECT id, kind, title, ref, actor, read, note FROM lab_source WHERE id = ?",
                (key,),
            ).fetchone()
        if row is None:
            raise RecordError("there is no such source")
        return _source(row)

    def sources(self, text: str = "", kind: str = "") -> list[dict[str, Any]]:
        with self.store.read() as uow:
            rows = uow.conn.execute(
                "SELECT id, kind, title, ref, actor, read, note FROM lab_source "
                "ORDER BY created_at DESC, id LIMIT 2000"
            ).fetchall()
        words = text.casefold().split()
        out = []
        for s in [*map(_source, rows), *builtin()]:
            held = f"{s['title']} {s['ref']} {s['note']}".casefold()
            if (not kind or s["kind"] == kind) and all(w in held for w in words):
                out.append(s)
        return out[:300]


def _source(r: Any) -> dict[str, Any]:
    keys = ("key", "kind", "title", "ref", "by", "read", "note")
    return {**dict(zip(keys, r, strict=True)), "read": bool(r[5])}


def builtin() -> list[dict[str, Any]]:
    """The sources behind the benchmarks."""
    out: dict[str, dict[str, Any]] = {}
    for c in benchmarks.CASES:
        out.setdefault(c.source, {
            "key": f"vector:{c.id}", "kind": c.kind, "title": c.source, "by": "vector",
            "ref": f"reference of the benchmark {c.id}", "read": False, "note": c.field,
        })  # fmt: skip
    return list(out.values())


def _text(state: dict[str, Any]) -> str:
    text = json.dumps(state, ensure_ascii=False, allow_nan=False)
    if len(text) > MAX_STATE:
        raise RecordError("the investigation is too long: start a new one")
    return text
