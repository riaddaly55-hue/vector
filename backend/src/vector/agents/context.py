"""Scoped context for agents: project-scoped memories, task-relevant retrieval, recent
conversation turns. Read-only: agents receive copies as labelled data, never a handle that
could change memory. Other projects' memories are never visible (MemoryQuery scope rules),
and memories more private than the run are withheld and logged as such."""

from __future__ import annotations

from typing import Any

from vector.agents.definitions import AgentDefinition
from vector.agents.protocol import ContextPackage, MemoryItem
from vector.memory import MemoryQuery, MemoryService, Retrieved
from vector.persistence.ports import Store

PRIVACY = {"public": 0, "personal": 1, "confidential": 2}


class ContextProvider:
    def __init__(self, store: Store, memory: MemoryService | None, *, turns: int = 6) -> None:
        self.store = store
        self.memory = memory
        self.turns = turns

    def build(
        self,
        d: AgentDefinition,
        *,
        objective: str,
        project_id: str | None,
        conversation_id: str | None,
        privacy: str,
        upstream: tuple[str, ...] = (),
    ) -> tuple[ContextPackage, list[tuple[Retrieved, bool, str]]]:
        log: list[tuple[Retrieved, bool, str]] = []
        items: list[MemoryItem] = []
        scope = d.memory_scope
        if self.memory is not None and "memory.read" in d.permissions and scope.limit > 0:
            cats = list(scope.categories) + (["short_term"] if conversation_id else [])
            found = self.memory.search(
                MemoryQuery(
                    text=objective,
                    mode="keyword",
                    categories=cats,
                    project_id=project_id if scope.project_scoped else None,
                    conversation_id=conversation_id,
                    limit=scope.limit,
                )
            )
            for m in found:
                if PRIVACY.get(m.privacy, 2) > PRIVACY.get(privacy, 1):
                    log.append((m, False, f"withheld: privacy {m.privacy} above run {privacy}"))
                    continue
                log.append((m, True, f"given to {d.id} as data"))
                items.append(
                    MemoryItem(
                        id=m.id,
                        category=m.category,
                        kind=m.kind,
                        content=m.content,
                        epistemic=m.epistemic,
                        privacy=m.privacy,
                        conflicted=m.conflicted,
                    )
                )
        excerpt: list[str] = []
        if conversation_id and scope.conversation:
            with self.store.read() as uow:
                msgs = list(uow.messages.list(conversation_id, after_seq=0, limit=1000))
            for msg in msgs[-self.turns :]:
                if msg.role in ("user", "assistant") and msg.metadata.get("status") in (
                    None,
                    "completed",
                ):
                    excerpt.append(f"{msg.role}: {msg.content[:500]}")
        return (
            ContextPackage(
                project_id=project_id,
                conversation_id=conversation_id,
                conversation_excerpt=tuple(excerpt),
                memories=tuple(items),
                upstream=upstream,
            ),
            log,
        )


def describe_log(log: list[tuple[Retrieved, bool, str]]) -> list[dict[str, Any]]:
    return [{"memory_id": m.id, "included": inc, "reason": why} for m, inc, why in log]
