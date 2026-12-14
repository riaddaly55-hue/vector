"""Vector-search abstraction for memory retrieval.

``VectorIndex`` is the port. Two implementations exist:

* ``NoEmbeddings``: no embedding model is configured. Semantic search reports itself
  **unavailable** and retrieval stays lexical; no score ever claims semantic similarity.
* ``SqliteVectorIndex``: a local embedding model (``vector.memory.embeddings``) and a SQLite file
  of float32 vectors, scored by exact cosine similarity. This suits a personal store of a few
  thousand memories; a pgvector or Qdrant adapter can implement the same port later without
  changing callers.

Vectors are a cache of memory content, keyed by the memory's content digest: an edited memory is
re-embedded on its next query, and a deleted, rejected or cleared memory's vector is removed (the
service calls ``remove``, and ``prune`` drops any vector whose memory is no longer retrievable).
A vector can reveal what a memory said, so it is never kept longer than the memory itself.
"""

from __future__ import annotations

import sqlite3
import struct
import threading
from collections.abc import Iterable, Sequence
from pathlib import Path
from typing import Protocol

from vector.memory.embeddings import E5Embedder
from vector.memory.text import digest


class VectorIndex(Protocol):
    @property
    def available(self) -> bool: ...
    @property
    def status(self) -> str: ...
    def upsert(self, memory_id: str, text: str) -> None: ...
    def remove(self, memory_id: str) -> None: ...
    def search(self, text: str, k: int) -> Sequence[tuple[str, float]]: ...
    def similarities(
        self, text: str, items: Sequence[tuple[str, str, str]]
    ) -> dict[str, float]: ...
    def prune(self, keep: Iterable[str]) -> int: ...
    def ensure(self, items: Sequence[tuple[str, str, str]]) -> int: ...


class NoEmbeddings:
    available = False

    def __init__(self, status: str = "unavailable: no embedding model is configured") -> None:
        self.status = status

    def upsert(self, memory_id: str, text: str) -> None:
        return None

    def remove(self, memory_id: str) -> None:
        return None

    def search(self, text: str, k: int) -> Sequence[tuple[str, float]]:
        raise RuntimeError(self.status)

    def similarities(self, text: str, items: Sequence[tuple[str, str, str]]) -> dict[str, float]:
        raise RuntimeError(self.status)

    def prune(self, keep: Iterable[str]) -> int:
        return 0

    def ensure(self, items: Sequence[tuple[str, str, str]]) -> int:
        return 0


class Embedder(Protocol):
    model: str
    dimensions: int

    def embed(self, texts: Sequence[str], kind: str) -> list[list[float]]: ...


def _pack(vec: Sequence[float]) -> bytes:
    return struct.pack(f"<{len(vec)}f", *vec)


def _unpack(blob: bytes) -> tuple[float, ...]:
    return struct.unpack(f"<{len(blob) // 4}f", blob)


def _dot(a: Sequence[float], b: Sequence[float]) -> float:
    return float(sum(x * y for x, y in zip(a, b, strict=True)))


class SqliteVectorIndex:
    """Exact cosine search over vectors stored in one SQLite file (vectors are unit length)."""

    available = True
    MAX_EMBED_PER_QUERY = 256  # older rows are embedded on later queries or by ``backfill``

    def __init__(self, path: Path, embedder: Embedder | E5Embedder) -> None:
        self.path = path
        self.embedder = embedder
        self.status = f"available: local {embedder.model}, {embedder.dimensions} dimensions"
        self._lock = threading.Lock()
        path.parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(str(path), check_same_thread=False)
        self._db.execute(
            "CREATE TABLE IF NOT EXISTS memory_vectors ("
            " memory_id TEXT PRIMARY KEY, digest TEXT NOT NULL, model TEXT NOT NULL,"
            " vector BLOB NOT NULL)"
        )
        # vectors from another model are not comparable: drop them, they are rebuilt on demand
        self._db.execute("DELETE FROM memory_vectors WHERE model != ?", (embedder.model,))
        self._db.commit()

    # ---- writes ----------------------------------------------------------------------------
    def upsert(self, memory_id: str, text: str) -> None:
        if not text:
            self.remove(memory_id)
            return
        [vec] = self.embedder.embed([text], "passage")
        self._store([(memory_id, digest(text), vec)])

    def remove(self, memory_id: str) -> None:
        with self._lock:
            self._db.execute("DELETE FROM memory_vectors WHERE memory_id = ?", (memory_id,))
            self._db.commit()

    def prune(self, keep: Iterable[str]) -> int:
        """Remove every vector whose memory id is not in ``keep``; returns how many."""
        wanted = set(keep)
        with self._lock:
            ids = [r[0] for r in self._db.execute("SELECT memory_id FROM memory_vectors")]
            gone = [i for i in ids if i not in wanted]
            self._db.executemany(
                "DELETE FROM memory_vectors WHERE memory_id = ?", [(i,) for i in gone]
            )
            self._db.commit()
        return len(gone)

    def _store(self, rows: Sequence[tuple[str, str, Sequence[float]]]) -> None:
        with self._lock:
            self._db.executemany(
                "INSERT OR REPLACE INTO memory_vectors (memory_id, digest, model, vector)"
                " VALUES (?, ?, ?, ?)",
                [(mid, dg, self.embedder.model, _pack(v)) for mid, dg, v in rows],
            )
            self._db.commit()

    # ---- reads -----------------------------------------------------------------------------
    def count(self) -> int:
        with self._lock:
            return int(self._db.execute("SELECT COUNT(*) FROM memory_vectors").fetchone()[0])

    def _vectors(self, ids: Sequence[str] | None) -> dict[str, tuple[str, tuple[float, ...]]]:
        with self._lock:
            if ids is None:
                rows = self._db.execute("SELECT memory_id, digest, vector FROM memory_vectors")
                return {m: (d, _unpack(v)) for m, d, v in rows}
            out: dict[str, tuple[str, tuple[float, ...]]] = {}
            for start in range(0, len(ids), 500):
                chunk = list(ids[start : start + 500])
                marks = ",".join("?" * len(chunk))
                rows = self._db.execute(
                    "SELECT memory_id, digest, vector FROM memory_vectors"  # noqa: S608
                    f" WHERE memory_id IN ({marks})",
                    chunk,
                )
                out.update({m: (d, _unpack(v)) for m, d, v in rows})
            return out

    def search(self, text: str, k: int) -> Sequence[tuple[str, float]]:
        [q] = self.embedder.embed([text], "query")
        scored = [(mid, _dot(q, v)) for mid, (_, v) in self._vectors(None).items()]
        scored.sort(key=lambda x: -x[1])
        return scored[:k]

    def _ensure(
        self, items: Sequence[tuple[str, str, str]]
    ) -> tuple[dict[str, tuple[str, tuple[float, ...]]], int]:
        have = self._vectors([mid for mid, _, _ in items])
        stale = [(m, d, c) for m, d, c in items if c and have.get(m, ("",))[0] != d]
        stale = stale[: self.MAX_EMBED_PER_QUERY]
        if stale:
            vecs = self.embedder.embed([c for _, _, c in stale], "passage")
            fresh = [(m, d, v) for (m, d, _), v in zip(stale, vecs, strict=True)]
            self._store(fresh)
            for m, d, v in fresh:
                have[m] = (d, tuple(v))
        return have, len(stale)

    def ensure(self, items: Sequence[tuple[str, str, str]]) -> int:
        """Embed every ``(memory_id, digest, content)`` whose vector is missing or stale (at most
        ``MAX_EMBED_PER_QUERY`` per call); returns how many were embedded."""
        return self._ensure(items)[1] if items else 0

    def similarities(self, text: str, items: Sequence[tuple[str, str, str]]) -> dict[str, float]:
        """Cosine similarity of ``text`` to each ``(memory_id, digest, content)``. Missing or
        stale vectors (content changed) are embedded first, at most ``MAX_EMBED_PER_QUERY``."""
        if not items:
            return {}
        have, _ = self._ensure(items)
        [q] = self.embedder.embed([text], "query")
        return {m: _dot(q, have[m][1]) for m, d, _ in items if m in have and have[m][0] == d}

    def close(self) -> None:
        with self._lock:
            self._db.close()
