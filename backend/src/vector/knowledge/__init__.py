"""Knowledge graph v0 (ADR-0032).

A derived, rebuildable projection of stored records into typed nodes and edges. Every node
stands for a record (``record_ref``) or for an identity shared by several records (a scholarly
*work* by DOI / arXiv id / normalised URL, or a *concept* term); every edge names the research
whose records state it and the rule that produced it (``basis``). Nothing is inferred beyond
what the records say: the graph links, it does not conclude.
"""

from vector.knowledge.projection import Projection, project_research
from vector.knowledge.service import KnowledgeError, KnowledgeGraph

__all__ = ["KnowledgeError", "KnowledgeGraph", "Projection", "project_research"]
