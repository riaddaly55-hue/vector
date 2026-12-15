"""Knowledge graph service: sync a research's projection and read subgraphs."""

from __future__ import annotations

import logging
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from vector.knowledge.projection import SHARED_KINDS, project_research
from vector.persistence.models import KnowledgeEdgeRow, KnowledgeNodeRow
from vector.persistence.ports import Store

log = logging.getLogger(__name__)

FINISHED = ("completed", "completed_with_gaps", "partial", "awaiting_approval", "failed")
MAX_NODES = 600


class KnowledgeError(Exception):
    def __init__(self, code: str, message: str, status: int = 400) -> None:
        super().__init__(message)
        self.code, self.message, self.status = code, message, status


def _node(n: KnowledgeNodeRow) -> dict[str, Any]:
    return {
        "id": n.id,
        "kind": n.kind,
        "label": n.label,
        "origin": n.origin,
        "record_ref": n.record_ref,
        "shared": n.kind in SHARED_KINDS,
        "props": n.props,
    }


def _edge(e: KnowledgeEdgeRow) -> dict[str, Any]:
    return {
        "id": e.id,
        "src": e.src,
        "dst": e.dst,
        "kind": e.kind,
        "origin": e.origin,
        "basis": e.basis,
    }


class KnowledgeGraph:
    def __init__(self, store: Store, *, clock: Callable[[], datetime] | None = None) -> None:
        self.store = store
        self._clock = clock or (lambda: datetime.now(UTC))

    # ---- write ---------------------------------------------------------------------------

    def sync_research(self, research_id: str) -> dict[str, int]:
        """Replace everything this research states in the graph with a fresh projection of its
        records (the latest finished run's evidence and analysis; all its sources)."""
        with self.store.transaction() as uow:
            r = uow.research.get_research(research_id)
            if r is None:
                raise KnowledgeError("not_found", "research not found", 404)
            runs = [x for x in uow.research.research_runs(research_id) if x.status in FINISHED]
            run = runs[-1] if runs else None
            sources = list(uow.research.sources([research_id]))
            ev = list(uow.research.evidence(run.id)) if run else []
            items = {
                t: list(uow.research.items(t, run.id)) if run else []
                for t in ("research_claim", "research_contradiction", "research_hypothesis")
            }
            p = project_research(
                r,
                run,
                sources,
                ev,
                items["research_claim"],
                items["research_contradiction"],
                items["research_hypothesis"],
                self._clock(),
            )
            uow.knowledge.replace_origin(research_id, p.nodes, p.shared, p.edges)
        return {"nodes": len(p.nodes) + len(p.shared), "edges": len(p.edges)}

    def try_sync_research(self, research_id: str) -> None:
        """Sync, logging instead of raising: the graph is derived, so a failure here must never
        fail the research operation that triggered it (it is rebuilt on the next sync)."""
        try:
            self.sync_research(research_id)
        except Exception:
            log.exception("knowledge graph sync failed for research %s", research_id)

    def rebuild(self) -> dict[str, int]:
        with self.store.read() as uow:
            ids = [r.id for r in uow.research.list_research(limit=10_000)]
        for rid in ids:
            self.sync_research(rid)
        return {"researches": len(ids)}

    # ---- read ----------------------------------------------------------------------------

    def research_graph(self, research_id: str, *, connected: bool = True) -> dict[str, Any]:
        """The research's own nodes, the shared works and concepts they link to and, with
        ``connected``, the nodes of other researches **in the same project** that share them
        (cross-research links). Other projects' records are never included."""
        with self.store.read() as uow:
            r = uow.research.get_research(research_id)
            if r is None:
                raise KnowledgeError("not_found", "research not found", 404)
            own = list(uow.knowledge.nodes_of_origin(research_id))
            ids = {n.id for n in own}
            edges = {e.id: e for e in uow.knowledge.edges_touching(list(ids))}
            shared_ids = {x for e in edges.values() for x in (e.src, e.dst)} - ids
            nodes = {n.id: n for n in own}
            for n in uow.knowledge.nodes(list(shared_ids)):
                nodes[n.id] = n
            linked: list[str] = []
            if connected and shared_ids:
                far: set[str] = set()
                for e in uow.knowledge.edges_touching(list(shared_ids)):
                    if e.origin == research_id:
                        continue
                    other = uow.research.get_research(e.origin)
                    if other is None or other.project_id != r.project_id:
                        continue  # project isolation: never another project's records
                    edges[e.id] = e
                    linked.append(e.origin)
                    far.add(e.src if e.dst in shared_ids else e.dst)
                # the other research's own node, through the edge that ties it to that record
                for e in uow.knowledge.edges_touching(list(far)):
                    if e.origin in linked and e.kind in ("has_source", "states"):
                        edges[e.id] = e
                        far.update((e.src, e.dst))
                for n in uow.knowledge.nodes([x for x in far if x not in nodes]):
                    nodes[n.id] = n
        kept = list(nodes.values())[:MAX_NODES]
        keep = {n.id for n in kept}
        return {
            "research_id": research_id,
            "nodes": [_node(n) for n in kept],
            "edges": [_edge(e) for e in edges.values() if e.src in keep and e.dst in keep],
            "linked_research": list(dict.fromkeys(linked)),
            "truncated": len(nodes) > MAX_NODES,
        }

    def neighbours(self, node_id: str) -> dict[str, Any]:
        with self.store.read() as uow:
            n = uow.knowledge.get_node(node_id)
            if n is None:
                raise KnowledgeError("not_found", "node not found", 404)
            edges = list(uow.knowledge.edges_touching([node_id]))
            others = uow.knowledge.nodes([e.dst if e.src == node_id else e.src for e in edges])
        return {
            "node": _node(n),
            "edges": [_edge(e) for e in edges],
            "neighbours": [_node(x) for x in others],
        }

    def search(
        self, text: str, *, kinds: list[str] | None = None, limit: int = 50
    ) -> list[dict[str, Any]]:
        with self.store.read() as uow:
            return [_node(n) for n in uow.knowledge.search_nodes(text, kinds=kinds, limit=limit)]

    def stats(self) -> dict[str, int]:
        with self.store.read() as uow:
            return uow.knowledge.counts()
