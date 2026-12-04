"""Research Engine v0 (Day 12, Phase 08): question understanding, scope, plan, provider-
independent source discovery, Guardian-mediated acquisition, document analysis, evidence
extraction and classification, source-quality assessment, comparison and contradictions,
gaps, labelled hypotheses, citations, traceable reports. See docs/research.md."""

from vector.research.engine import ResearchEngine, ResearchError
from vector.research.models import STAGES, ResearchSpec
from vector.research.sources import (
    ProjectSources,
    ScholarlySearch,
    SourceCandidate,
    SourceProvider,
    UserDocuments,
    WebSearch,
)

__all__ = [
    "STAGES",
    "ProjectSources",
    "ResearchEngine",
    "ResearchError",
    "ResearchSpec",
    "ScholarlySearch",
    "SourceCandidate",
    "SourceProvider",
    "UserDocuments",
    "WebSearch",
]
