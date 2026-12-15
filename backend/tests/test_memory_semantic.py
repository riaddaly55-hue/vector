"""Semantic memory retrieval: the vector index, hybrid scoring, scope, deletion and wiring.

Most tests use a deterministic concept embedder so they need no model. The last test runs the
real pinned model when it is installed and is skipped otherwise (CI does not download it).
"""

from __future__ import annotations

import math
from collections.abc import Iterator, Sequence
from pathlib import Path

import pytest

from vector.kernel.config import Settings
from vector.memory import MemoryQuery, MemoryService
from vector.memory.embeddings import load_embedder, verify_files
from vector.memory.vector_index import NoEmbeddings, SqliteVectorIndex
from vector.persistence import ConversationService, Database
from vector.persistence.models import ProjectCreate

# words that share a concept embed close together; everything else only shares the bias axis
CONCEPTS = {
    "metric": 0, "units": 0, "measurement": 0, "system": 0,
    "car": 1, "vehicle": 1, "hatchback": 1,
    "sister": 2, "sibling": 2, "birthday": 2, "congratulate": 2,
    "gearbox": 3, "transmission": 3, "module": 3,
}  # fmt: skip


class ConceptEmbedder:
    model = "test-concepts@1"
    dimensions = 5

    def __init__(self) -> None:
        self.calls: list[tuple[str, int]] = []

    def embed(self, texts: Sequence[str], kind: str) -> list[list[float]]:
        self.calls.append((kind, len(texts)))
        out = []
        for t in texts:
            v = [0.0] * 4 + [0.35]
            for w in t.lower().replace("?", " ").replace(".", " ").split():
                if w in CONCEPTS:
                    v[CONCEPTS[w]] += 1.0
            n = math.sqrt(sum(x * x for x in v))
            out.append([x / n for x in v])
        return out


@pytest.fixture
def rig(
    tmp_path: Path,
) -> Iterator[tuple[MemoryService, SqliteVectorIndex, ConceptEmbedder, Database]]:
    db = Database.open(tmp_path / "mem.db")
    emb = ConceptEmbedder()
    index = SqliteVectorIndex(tmp_path / "vectors.db", emb)
    yield MemoryService(db, index=index), index, emb, db
    index.close()
    db.close()


def ctx(svc: MemoryService, q: str, project_id: str | None = None) -> list[str]:
    return [r.content for r in svc.for_context(q, project_id=project_id, conversation_id=None)]


def test_a_paraphrase_is_found_only_through_semantics_and_says_so(rig) -> None:  # type: ignore[no-untyped-def]
    svc, index, _, db = rig
    svc.remember("The owner prefers metric units.", actor="user:owner")
    svc.remember("My car is a hatchback.", actor="user:owner")
    lexical = MemoryService(db)  # same store, no embedding model
    assert ctx(lexical, "which measurement system?") == []
    assert lexical.capabilities()["retrieval"]["semantic_vector"].startswith("unavailable")

    hits = svc.search(MemoryQuery(text="which measurement system?", mode="keyword"))
    assert [h.content for h in hits] == ["The owner prefers metric units."]
    assert any(r.startswith("semantic similarity") for r in hits[0].reasons)
    assert not any(r.startswith("matched terms") for r in hits[0].reasons)
    assert svc.capabilities()["retrieval"]["semantic_vector"].startswith("available: local")
    assert index.count() == 2


def test_unrelated_queries_return_nothing_and_lexical_matches_still_rank_first(rig) -> None:  # type: ignore[no-untyped-def]
    svc, *_ = rig
    svc.remember("My car is a hatchback.", actor="user:owner")
    svc.remember("The vehicle inspection is in May.", actor="user:owner")
    assert ctx(svc, "what is the capital of Peru?") == []
    got = ctx(svc, "car")
    assert got[0] == "My car is a hatchback."  # exact term beats the semantic neighbour
    assert "The vehicle inspection is in May." in got


def test_semantic_search_never_crosses_project_scope(rig) -> None:  # type: ignore[no-untyped-def]
    svc, _, _, db = rig
    pid = ConversationService(db).create_project(ProjectCreate(name="p")).id
    svc.remember("The gearbox module is 2 mm.", actor="user:owner", project_id=pid)
    assert ctx(svc, "transmission?") == []  # global scope cannot see the project memory
    assert ctx(svc, "transmission?", project_id=pid) == ["The gearbox module is 2 mm."]


def test_edits_reembed_and_deletes_remove_the_vector(rig) -> None:  # type: ignore[no-untyped-def]
    svc, index, _, _ = rig
    mid = svc.remember("My sister lives abroad.", actor="user:owner").created[0]
    assert ctx(svc, "sibling?") == ["My sister lives abroad."]
    rec = svc.get(mid)
    svc.update(mid, actor="user:owner", expected_version=rec.version, content="I own a hatchback.")
    assert ctx(svc, "sibling?") == []  # the old vector is stale: re-embedded from the new text
    assert ctx(svc, "vehicle?") == ["I own a hatchback."]
    svc.delete(mid, actor="user:owner", reason="test")
    assert index.count() == 0  # a vector can reveal content: it goes with the memory
    assert ctx(svc, "vehicle?") == []


def test_sync_prunes_vectors_of_memories_no_longer_retrievable(rig) -> None:  # type: ignore[no-untyped-def]
    svc, index, _, _ = rig
    keep = svc.remember("My car is a hatchback.", actor="user:owner").created[0]
    index.upsert("ghost-id", "metric units")  # e.g. left behind by a crash
    assert index.count() == 2
    assert svc.sync_index() == {"kept": 1, "pruned": 1, "embedded": 0}
    assert index.count() == 1
    assert [m for m, _ in index.search("vehicle", 5)] == [keep]


def test_vectors_of_another_model_are_dropped(tmp_path: Path) -> None:
    emb = ConceptEmbedder()
    a = SqliteVectorIndex(tmp_path / "v.db", emb)
    a.upsert("m1", "car")
    a.close()
    other = ConceptEmbedder()
    other.model = "test-concepts@2"
    b = SqliteVectorIndex(tmp_path / "v.db", other)
    assert b.count() == 0
    b.close()


def test_an_index_failure_leaves_retrieval_lexical(rig) -> None:  # type: ignore[no-untyped-def]
    svc, _, emb, _ = rig
    svc.remember("My car is a hatchback.", actor="user:owner")

    def boom(texts: Sequence[str], kind: str) -> list[list[float]]:
        raise RuntimeError("onnx failed")

    emb.embed = boom  # type: ignore[method-assign]
    assert ctx(svc, "car") == ["My car is a hatchback."]
    assert ctx(svc, "vehicle?") == []
    assert svc.retriever.last_semantic_error == "RuntimeError: onnx failed"


def test_without_the_model_the_gateway_reports_why_and_stays_lexical(tmp_path: Path) -> None:
    assert verify_files(tmp_path / "nothing").startswith("missing")  # type: ignore[union-attr]
    embedder, why = load_embedder(tmp_path / "models")
    assert embedder is None and why.startswith("unavailable")
    from vector.api.app import build_memory

    db = Database.open(tmp_path / "vector.db")
    s = Settings(data_dir=tmp_path, memory_models_dir=tmp_path / "models")
    mem = build_memory(s, db)
    assert isinstance(mem.retriever.index, NoEmbeddings)
    assert mem.capabilities()["retrieval"]["semantic_vector"] == why
    off = build_memory(Settings(data_dir=tmp_path, memory_semantic=False), db)
    assert "switched off" in off.capabilities()["retrieval"]["semantic_vector"]
    db.close()


REAL = Path.home() / ".local" / "share" / "vector" / "models" / "embeddings"


@pytest.mark.skipif(load_embedder(REAL)[0] is None, reason="pinned embedding model not installed")
def test_real_model_finds_a_cross_lingual_paraphrase(tmp_path: Path) -> None:
    embedder, _ = load_embedder(REAL)
    assert embedder is not None
    db = Database.open(tmp_path / "mem.db")
    index = SqliteVectorIndex(tmp_path / "v.db", embedder)
    svc = MemoryService(db, index=index)
    svc.remember("أسكن في مدينة الدار البيضاء.", actor="user:owner")
    svc.remember("I drink my coffee black.", actor="user:owner")
    assert ctx(svc, "which city do I live in?") == ["أسكن في مدينة الدار البيضاء."]
    assert ctx(svc, "what is the capital of Peru?") == []
    index.close()
    db.close()


def test_the_fetch_lock_pins_exactly_the_files_the_runtime_verifies() -> None:
    import json

    from vector.memory import embeddings

    lock = json.loads(
        (Path(__file__).parents[2] / "scripts/memory/embedding-models.lock.json").read_text("utf-8")
    )
    files = {f["path"]: (f["bytes"], f["sha256"]) for f in lock["files"]}
    assert files == embeddings.FILES
    assert {f["revision"] for f in lock["files"]} == {embeddings.MODEL_REVISION}
    assert {f["repo"] for f in lock["files"]} == {embeddings.MODEL_REPO}


def test_index_sync_runs_as_a_recorded_job(rig) -> None:  # type: ignore[no-untyped-def]
    """The gateway's start-up index sync is a ``memory.index_sync`` job run by the Worker: its
    counts are recorded on the job, and the shared database sees the pruned vector gone."""
    import asyncio

    from vector.api.app import MEMORY_INDEX_SYNC, memory_index_worker
    from vector.jobs import JobQueue

    svc, index, _, _ = rig
    svc.remember("My car is a hatchback.", actor="user:owner")
    index.upsert("ghost-id", "metric units")
    queue = JobQueue(svc.store)
    worker = memory_index_worker(queue, svc)
    job, created = queue.enqueue(MEMORY_INDEX_SYNC, dedup_key=MEMORY_INDEX_SYNC)
    assert created and not queue.enqueue(MEMORY_INDEX_SYNC, dedup_key=MEMORY_INDEX_SYNC)[1]

    async def go() -> None:
        runner = asyncio.create_task(worker.run())
        for _ in range(200):
            await asyncio.sleep(0.02)
            row = queue.get(job.id)
            if row is not None and row.status not in ("queued", "running"):
                break
        worker.stop()
        await runner

    asyncio.run(go())
    done = queue.get(job.id)
    assert done is not None and done.status == "succeeded", done
    assert done.result == {"kept": 1, "pruned": 1, "embedded": 0}
    assert index.count() == 1
