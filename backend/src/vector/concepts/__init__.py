"""Concept-to-Reality Engine V0: a pure library that turns an ambitious idea into a
structured scientific and engineering investigation.

Modules: ``spec`` (schema), ``intake`` (EN/AR language -> draft spec), ``units``,
``catalogue`` (textbook principles and technology classes, no figures), ``parameters``
(dependency graph and checks), ``assess`` (principles, technologies, claims, gaps,
classification), ``architectures``, ``investigate`` (plan and interpretation of nested tool
calls), ``evaluate`` (separate feasibility levels), ``prototype``, ``lifecycle``, ``project``
(versions and corrections) and ``report``.

The library has no I/O: tools, Guardian, persistence and other engines are used only by
``vector.tools.concepts``. It never invents a value: unknowns stay unknown.
"""

from __future__ import annotations

from vector.concepts.spec import SCHEMA, ConceptSpec

TOOL_IDS = (
    "concepts.create",
    "concepts.decompose",
    "concepts.assess",
    "concepts.generate_architectures",
    "concepts.evaluate",
    "concepts.plan_prototype",
    "concepts.inspect",
    "concepts.report",
)

__all__ = ["SCHEMA", "TOOL_IDS", "ConceptSpec"]
