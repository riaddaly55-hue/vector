"""Mission Engine v0: objectives compiled into bound steps, executed through Guardian-checked
tools by specialist agents, verified step by step and across engines, and reported.

A pure library: it reaches tools, agents and storage only through the ports in
:mod:`vector.missions.engine`; the API layer wires them.
"""

from vector.missions.engine import AgentDirectory, Execution, MissionEngine, ToolPort, validate
from vector.missions.schema import SCHEMA, Mission, MissionError, Step
from vector.missions.templates import TEMPLATES, compile_objective

__all__ = [
    "SCHEMA",
    "TEMPLATES",
    "AgentDirectory",
    "Execution",
    "Mission",
    "MissionEngine",
    "MissionError",
    "Step",
    "ToolPort",
    "compile_objective",
    "validate",
]
