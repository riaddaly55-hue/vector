"""Memory & Knowledge Engine v0 (Day 9): five memory categories with provenance, rule-based
extraction, conservative classification, lexical/metadata retrieval, deduplication,
explicit conflict handling and user-controlled management. See docs/memory.md.

The package stores through the persistence ports only; it never calls a model, Guardian or
the web layer. The Core decides what reaches a model (privacy) and the API authorises.
"""

from vector.memory.models import (
    CATEGORIES,
    Candidate,
    Classification,
    MemoryQuery,
    Retrieved,
    SourceRef,
)
from vector.memory.service import MemoryService, MemoryServiceError, ObserveReport, require_user

__all__ = [
    "CATEGORIES",
    "Candidate",
    "Classification",
    "MemoryQuery",
    "MemoryService",
    "MemoryServiceError",
    "ObserveReport",
    "Retrieved",
    "SourceRef",
    "require_user",
]
