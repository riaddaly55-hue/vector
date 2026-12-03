"""Duplicate detection and similar-information grouping.

* **Duplicate**: same canonical content (SHA-256 of the normalised text) in the same scope
  (category + project; + conversation for short-term). A duplicate is not stored again: the
  existing memory gains a source row and its ``seen_count`` grows, so repetition is visible
  without multiplying records.
* **Similar**: Jaccard similarity of matching terms >= ``SIMILAR`` within the same scope.
  Similar memories are *grouped* (shared ``group_id`` and a ``similar_to`` link), never
  merged: merging could silently drop a detail that differs.
* **Tombstones**: a digest whose memory the user deleted or rejected is not re-created
  automatically from conversation text.
"""

from __future__ import annotations

from collections.abc import Sequence

from vector.memory.text import jaccard
from vector.persistence.models import MemoryRecord
from vector.persistence.ports import MemoryRepository

SIMILAR = 0.8
LIVE = ("active", "candidate", "archived")
TOMBSTONE = ("deleted", "rejected")


def scope_projects(project_id: str | None) -> list[str | None]:
    return [project_id]


def same_scope(
    repo: MemoryRepository,
    *,
    category: str,
    project_id: str | None,
    conversation_id: str | None,
    statuses: Sequence[str],
    digest: str | None = None,
    subject: str | None = None,
) -> list[MemoryRecord]:
    rows = repo.find(
        statuses=statuses,
        categories=[category],
        projects=scope_projects(project_id),
        digest=digest,
        subject=subject,
        conversation_id=conversation_id if category == "short_term" else None,
        limit=2000,
    )
    return list(rows)


def duplicate_of(
    repo: MemoryRepository,
    *,
    digest: str,
    category: str,
    project_id: str | None,
    conversation_id: str | None,
) -> MemoryRecord | None:
    rows = same_scope(
        repo,
        category=category,
        project_id=project_id,
        conversation_id=conversation_id,
        statuses=LIVE,
        digest=digest,
    )
    return rows[0] if rows else None


def tombstoned(
    repo: MemoryRepository, *, digest: str, category: str, project_id: str | None
) -> MemoryRecord | None:
    rows = same_scope(
        repo,
        category=category,
        project_id=project_id,
        conversation_id=None,
        statuses=TOMBSTONE,
        digest=digest,
    )
    return rows[0] if rows else None


def similar_to(
    repo: MemoryRepository,
    *,
    term_set: set[str],
    category: str,
    project_id: str | None,
    conversation_id: str | None,
) -> MemoryRecord | None:
    if len(term_set) < 3:
        return None
    best: tuple[float, MemoryRecord] | None = None
    for row in same_scope(
        repo,
        category=category,
        project_id=project_id,
        conversation_id=conversation_id,
        statuses=("active", "candidate"),
    ):
        score = jaccard(term_set, set(row.terms.split()))
        if score >= SIMILAR and (best is None or score > best[0]):
            best = (score, row)
    return best[1] if best else None
