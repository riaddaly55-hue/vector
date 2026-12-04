"""Engineering Intelligence Engine v0 (Day 15).

Structured engineering problems (``engineering.problem.v0``) are analysed in twelve recorded
stages: understanding, requirements, known and unknown information, constraints, models,
candidates, calculations, simulations, comparison, verification, uncertainty and assessment.
Every number in an analysis is supplied by the user or computed by a ``math.*``/``science.*``
tool call that goes through the tool service and Guardian; the package itself never runs a
computation and never executes code. See docs/engineering.md.

A numerically correct calculation or simulation does not establish that a real-world design
is safe or feasible: every analysis says so.
"""

from vector.engineering.spec import SCHEMA, EngineeringProblem

ANALYZE = "engineering.analyze"
COMPARE = "engineering.compare"
INSPECT = "engineering.inspect"
VERIFY = "engineering.verify"
FEASIBILITY = (
    "Engineering feasibility not established: the analysis checks the stated model against the "
    "stated criteria. It does not establish that a real design is safe, buildable or feasible; "
    "that needs validated models, real data, applicable codes and standards, testing and review "
    "by a qualified engineer."
)

__all__ = [
    "ANALYZE",
    "COMPARE",
    "FEASIBILITY",
    "INSPECT",
    "SCHEMA",
    "VERIFY",
    "EngineeringProblem",
]
