"""Vector-search abstraction for future embedding models.

No embedding model is configured in V0, so semantic vector search is **not available**.
``NoEmbeddings`` says so explicitly; retrieval never pretends otherwise. A real index (for
example a local embedding model plus an on-disk index) can implement ``VectorIndex`` later
without changing callers: ``Retriever`` asks the index only when ``available`` is true.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Protocol


class VectorIndex(Protocol):
    @property
    def available(self) -> bool: ...
    @property
    def status(self) -> str: ...
    def upsert(self, memory_id: str, text: str) -> None: ...
    def remove(self, memory_id: str) -> None: ...
    def search(self, text: str, k: int) -> Sequence[tuple[str, float]]: ...


class NoEmbeddings:
    available = False
    status = "unavailable: no embedding model is configured"

    def upsert(self, memory_id: str, text: str) -> None:
        return None

    def remove(self, memory_id: str) -> None:
        return None

    def search(self, text: str, k: int) -> Sequence[tuple[str, float]]:
        raise RuntimeError(self.status)
