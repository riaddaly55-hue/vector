"""Reasoning Engine v0: structured problem analysis.

Stages 1-5 (understanding, classification, decomposition, dependencies, constraints) are
deterministic rules. Stages 6-11 (hypotheses, approach evaluation, uncertainty, selection,
conclusion, verification criteria) come from a model reached only through the Model Router,
and are accepted only after schema, reference and rule checks. Nothing is executed.
"""

from vector.reasoning.engine import (
    AnalysisDone,
    InvalidModelOutput,
    Prepared,
    ReasoningEngine,
)
from vector.reasoning.render import render
from vector.reasoning.schemas import SCHEMA, ProblemRepresentation, ReasoningResult, StageRecord
from vector.reasoning.strategies import REGISTRY, catalogue
from vector.reasoning.structure import ANALYTIC_CLASSES, ProblemInput, structure

__all__ = [
    "ANALYTIC_CLASSES",
    "REGISTRY",
    "SCHEMA",
    "AnalysisDone",
    "InvalidModelOutput",
    "Prepared",
    "ProblemInput",
    "ProblemRepresentation",
    "ReasoningEngine",
    "ReasoningResult",
    "StageRecord",
    "catalogue",
    "render",
    "structure",
]
