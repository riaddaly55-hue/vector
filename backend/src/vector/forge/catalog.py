"""The fixed catalogue of forge operations. Only these run in the worker.

An operation validates its own arguments (pydantic models in the ops modules), imports heavy
libraries only inside ``run`` (after the worker's limits are in force), writes files only into
``JobContext.job_dir`` and declares each file it wants kept in ``JobContext.outputs``.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any


class OperationError(Exception):
    def __init__(self, code: str, message: str, **detail: Any) -> None:
        super().__init__(message)
        self.code = code
        self.detail = detail


# the only way the renderer (the Blender venv's Python) is started; the worker refuses others
BLENDER_ARGV = ("-I", "cycles_scene.py", "render_job.json")


@dataclass
class JobContext:
    job_dir: str
    solver_timeout_s: float
    run_solver: Callable[..., str]
    outputs: list[str] = field(default_factory=list)
    engines: dict[str, str] = field(default_factory=dict)

    def keep(self, name: str) -> str:
        """Declare a file (relative to the job directory) to keep as an artifact."""
        if "/" in name or name.startswith(".") or not name:
            raise OperationError("invalid_output", f"bad output name {name!r}")
        if name not in self.outputs:
            self.outputs.append(name)
        return name


@dataclass(frozen=True)
class Operation:
    name: str
    run: Callable[[dict[str, Any], JobContext], Any]
    preload: tuple[str, ...] = ()
    summary: str = ""


def _load() -> dict[str, Operation]:
    from vector.forge.ops import REGISTRY

    return {op.name: op for op in REGISTRY}


OPERATIONS: dict[str, Operation] = _load()
