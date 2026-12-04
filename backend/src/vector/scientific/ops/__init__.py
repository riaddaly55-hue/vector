"""Operation implementations. They run only inside the computation worker process
(``vector.scientific.worker``); the application process never imports them, so the optional
libraries they load (SymPy, NumPy, SciPy, Pint) never enter the main process."""

from __future__ import annotations

import importlib
from dataclasses import dataclass, field
from typing import Any

from vector.scientific.availability import require
from vector.scientific.verify import Check

SEED = 20261204  # fixed seed for sampled verification points (reproducibility)


@dataclass
class OpResult:
    output: Any
    method: str
    checks: list[Check] = field(default_factory=list)
    normalized: dict[str, Any] = field(default_factory=dict)
    assumptions: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    limitations: list[str] = field(default_factory=list)
    precision: str = ""
    convergence: str = "not_applicable"
    input_units: dict[str, str] = field(default_factory=dict)
    output_units: str | None = None


def load(name: str) -> Any:
    """Import an optional package, or fail with ``dependency_unavailable``. Typed as Any so
    the code type-checks identically with and without the optional packages installed."""
    require(name)
    return importlib.import_module(name)
