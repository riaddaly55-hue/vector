"""Knowledge graph v0 (ADR-0032): a derived projection of research records.

Checks that every node stands for a stored record or a shared identity, that every edge joins
existing nodes and names its research and rule, that a sync is idempotent and follows the
records, that researches are linked through shared works and concepts only within a project,
and the REST API.
"""

from __future__ import annotations

import asyncio
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from tests import test_research
from tests.test_research import QUESTION, Rig, add_project, make
from vector.knowledge import KnowledgeGraph
from vector.knowledge.projection import node_id, work_key
from vector.persistence.models import KnowledgeEdgeRow, KnowledgeNodeRow, ResearchSourceRow

server = test_research.server  # the local HTTP fixture server, shared

NOW = datetime(2026, 12, 15, tzinfo=UTC)


@pytest.fixture
def kgrig(tmp_path: Path, server: int) -> Iterator[tuple[Rig, KnowledgeGraph]]:
    r = make(tmp_path, server)
    g = KnowledgeGraph(r.db)
    r.engine.knowledge = g
    yield r, g
    r.db.close()


def complete(r: Rig, question: str = QUESTION, **kw: object) -> str:
    out = r.create(question, **kw)
    rid = str(out["run"]["research_id"])
    for _ in range(3):
        if not r.approve_all(rid):
            break
        r.cont(rid)
    return rid


def test_a_finished_research_is_projected_with_provenance(
    kgrig: tuple[Rig, KnowledgeGraph],
) -> None:
    r, g = kgrig
    rid = complete(r)
    graph = g.research_graph(rid)
    kinds = {n["kind"] for n in graph["nodes"]}
    assert {"research", "source", "work", "concept", "evidence", "claim"} <= kinds
    ids = {n["id"] for n in graph["nodes"]}
    # every edge joins nodes that exist, and says which research states it and by which rule
    assert graph["edges"]
    for e in graph["edges"]:
        assert e["src"] in ids and e["dst"] in ids
        assert e["origin"] == rid and e["basis"]
    # every per-record node points at a stored record of this research
    with r.db.read() as uow:
        runs = list(uow.research.research_runs(rid))
        evidence = {e.id: e for e in uow.research.evidence(runs[-1].id)}
        sources = {s.id: s for s in uow.research.sources([rid])}
    for n in graph["nodes"]:
        if n["shared"]:
            assert n["record_ref"] is None and n["origin"] is None
            continue
        table, _, rec = n["record_ref"].partition(":")
        if table == "research_evidence":
            assert rec in evidence
        elif table == "research_source":
            assert rec in sources
    # evidence -> source edges are exactly the stored evidence-source links
    by_ref = {n["id"]: n["record_ref"].split(":")[1] for n in graph["nodes"] if n["record_ref"]}
    stated = {
        (by_ref[e["src"]], by_ref[e["dst"]]) for e in graph["edges"] if e["kind"] == "from_source"
    }
    assert stated == {(e.id, e.source_id) for e in evidence.values()}
    # concepts come from the specification; excerpts naming them are linked
    concepts = {n["label"] for n in graph["nodes"] if n["kind"] == "concept"}
    assert "graphene anodes" in concepts
    assert any(e["kind"] == "mentions" for e in graph["edges"])


def test_sync_is_idempotent_and_follows_user_decisions(
    kgrig: tuple[Rig, KnowledgeGraph],
) -> None:
    r, g = kgrig
    rid = complete(r)
    first = g.research_graph(rid)
    g.sync_research(rid)
    again = g.research_graph(rid)
    assert sorted(n["id"] for n in first["nodes"]) == sorted(n["id"] for n in again["nodes"])
    assert sorted(e["id"] for e in first["edges"]) == sorted(e["id"] for e in again["edges"])
    ev = next(n for n in again["nodes"] if n["kind"] == "evidence")
    eid = ev["record_ref"].split(":")[1]
    r.engine.set_evidence_status(eid, "rejected", actor="user:owner")  # re-projects
    after = g.neighbours(ev["id"])["node"]
    assert after["props"]["verification"] == "rejected"


def test_researches_are_linked_through_shared_works_within_a_project_only(
    kgrig: tuple[Rig, KnowledgeGraph],
) -> None:
    r, g = kgrig
    add_project(r.db, "p1")
    add_project(r.db, "p2")
    a = complete(r, project_id="p1")
    b = complete(r, project_id="p1")
    c = complete(r, project_id="p2")
    ga = g.research_graph(a)
    assert b in ga["linked_research"] and c not in ga["linked_research"]
    origins = {n["origin"] for n in ga["nodes"] if not n["shared"]}
    assert origins == {a, b}  # nothing from the other project
    # the other research is reachable: its research node is joined to its record
    rb = node_id("research", b)
    assert any(e["src"] == rb for e in ga["edges"])
    assert g.research_graph(a, connected=False)["linked_research"] == []


def test_shared_nodes_without_edges_are_removed(tmp_path: Path) -> None:
    from vector.persistence import Database

    db = Database.open(tmp_path / "k.db")
    shared = KnowledgeNodeRow(
        id="kn_w", kind="work", key="doi:10.1/x", label="X", created_at=NOW, updated_at=NOW
    )
    own = KnowledgeNodeRow(
        id="kn_s", kind="source", key="s1", label="S", origin="r1", created_at=NOW, updated_at=NOW
    )
    edge = KnowledgeEdgeRow(
        id="ke_1", src="kn_s", dst="kn_w", kind="copy_of", origin="r1", basis="t", created_at=NOW
    )
    with db.transaction() as uow:
        uow.knowledge.replace_origin("r1", [own], [shared], [edge])
    with db.read() as uow:
        assert uow.knowledge.get_node("kn_w") is not None
    with db.transaction() as uow:
        uow.knowledge.replace_origin("r1", [], [], [])
    with db.read() as uow:
        assert uow.knowledge.get_node("kn_w") is None and uow.knowledge.get_node("kn_s") is None
        assert uow.knowledge.counts() == {}
    db.close()


def _src(ref: str, kind: str = "scholarly", **meta: str) -> ResearchSourceRow:
    return ResearchSourceRow(
        id="s",
        research_id="r",
        kind=kind,
        ref=ref,
        title="t",
        provider="openalex",
        status="acquired",
        trust="untrusted",
        body={"provider_metadata": meta},
        created_at=NOW,
        updated_at=NOW,
    )


def test_work_identity() -> None:
    assert work_key(_src("https://x.org/a", doi="https://doi.org/10.1109/TC.2022.3208206")) == (
        "doi:10.1109/tc.2022.3208206",
        "doi",
    )
    assert work_key(_src("https://arxiv.org/pdf/2110.11299v2")) == ("arxiv:2110.11299", "arxiv id")
    # arXiv's DataCite DOI and the arXiv URL name the same work
    assert work_key(_src("https://x.org/b", doi="https://doi.org/10.48550/arXiv.2110.11299"))[
        0
    ] == ("arxiv:2110.11299")
    assert work_key(_src("https://www.Example.org/paper/")) == (
        "url:example.org/paper",
        "normalised URL",
    )
    assert work_key(_src("upload:abc:notes.md", kind="upload")) is None


def test_knowledge_api(client: TestClient, auth: dict[str, str], ctx: object) -> None:
    r = client.post(
        "/api/v1/research", json={"question": QUESTION, "options": {"agents": False}}, headers=auth
    )
    rid = r.json()["run"]["research_id"]
    got = client.get(f"/api/v1/knowledge/research/{rid}", headers=auth)
    assert got.status_code == 200, got.text
    nodes = got.json()["nodes"]
    assert any(n["kind"] == "research" for n in nodes)
    node = next(n for n in nodes if n["kind"] == "concept")
    nb = client.get(f"/api/v1/knowledge/nodes/{node['id']}", headers=auth).json()
    assert nb["node"]["id"] == node["id"] and nb["neighbours"]
    found = client.get("/api/v1/knowledge/search?q=graphene&kind=concept", headers=auth).json()
    assert [n["kind"] for n in found["items"]] == ["concept"]
    assert client.get("/api/v1/knowledge/search?q=x&kind=bogus", headers=auth).status_code == 422
    assert (
        client.get("/api/v1/knowledge/stats", headers=auth).json()["counts"]["nodes.research"] == 1
    )
    rb = client.post("/api/v1/knowledge/rebuild", headers=auth)
    assert rb.status_code == 200 and rb.json() == {"researches": 1}
    audit = ctx.guardian.audit.recent(20)  # type: ignore[attr-defined]
    assert any(a.action == "knowledge.rebuild" for a in audit)
    assert client.get("/api/v1/knowledge/research/missing", headers=auth).status_code == 404
    assert client.get("/api/v1/knowledge/stats").status_code == 401


def test_a_sync_failure_never_fails_the_research(
    kgrig: tuple[Rig, KnowledgeGraph], monkeypatch: pytest.MonkeyPatch
) -> None:
    r, g = kgrig

    def boom(*a: object, **k: object) -> None:
        raise RuntimeError("graph down")

    monkeypatch.setattr(g, "sync_research", boom)
    out = asyncio.run(r.engine.create(QUESTION, actor="user:owner"))
    assert out["run"]["status"] in ("awaiting_approval", "completed", "completed_with_gaps")
