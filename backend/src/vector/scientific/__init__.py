"""Scientific Computing Engine v0 (Day 13). See docs/scientific.md.

Structured, declarative computations - symbolic mathematics (SymPy), numerical methods
(NumPy/SciPy), statistics (standard library, SciPy for inference) and physical units (Pint) -
executed in a separate resource-limited worker process, verified where a verification
procedure exists, and recorded with enough metadata to reproduce them.

* Expressions are data: they are parsed by ``vector.scientific.expr`` into a whitelisted tree.
  No ``eval``, ``exec``, ``sympify``-on-text or ``lambdify``, anywhere.
* Arbitrary code execution is not offered: the worker runs only the fixed operation catalogue.
* The optional libraries are never imported by the application process.
* This package does not authorise anything: tools built on it run through the Tool Registry
  and Guardian (``vector.tools.science``).
"""

from vector.scientific.catalog import OPERATIONS, Operation
from vector.scientific.engine import ComputeEngine
from vector.scientific.errors import ComputeError
from vector.scientific.executor import WorkerExecutor
from vector.scientific.limits import LOW_MEMORY, STANDARD, ComputeLimits, profile
from vector.scientific.records import ComputationRecord
from vector.scientific.understand import Interpretation, interpret
from vector.scientific.verify import Check, Verification

__all__ = [
    "LOW_MEMORY",
    "OPERATIONS",
    "STANDARD",
    "Check",
    "ComputationRecord",
    "ComputeEngine",
    "ComputeError",
    "ComputeLimits",
    "Interpretation",
    "Operation",
    "Verification",
    "WorkerExecutor",
    "interpret",
    "profile",
]
