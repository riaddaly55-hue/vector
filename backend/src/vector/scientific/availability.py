"""Which optional scientific packages are installed, discovered without importing them.

The base application never imports SymPy, NumPy, SciPy or Pint: they are loaded only inside
the computation worker process, and only for the operation that needs them.
"""

from __future__ import annotations

import importlib.metadata
import importlib.util

from vector.scientific.errors import ComputeError

PACKAGES = {
    "sympy": "symbolic",
    "mpmath": "symbolic",
    "numpy": "numerical",
    "scipy": "numerical",
    "pint": "units",
}


def installed(name: str) -> bool:
    try:
        return importlib.util.find_spec(name) is not None
    except (ImportError, ValueError):  # pragma: no cover - broken installation
        return False


def version(name: str) -> str | None:
    if not installed(name):
        return None
    try:
        return importlib.metadata.version(name)
    except importlib.metadata.PackageNotFoundError:  # pragma: no cover
        return None


def report() -> dict[str, dict[str, str | bool | None]]:
    return {
        name: {"installed": installed(name), "version": version(name), "extra": extra}
        for name, extra in PACKAGES.items()
    }


def missing(*names: str) -> list[str]:
    return [n for n in names if not installed(n)]


def require(*names: str) -> None:
    absent = missing(*names)
    if absent:
        extras = sorted({PACKAGES.get(n, "scientific") for n in absent})
        raise ComputeError(
            "dependency_unavailable",
            f"optional package(s) {', '.join(absent)} not installed; install the "
            f"{' / '.join(extras)} extra (for example: uv sync --extra {extras[0]})",
            missing=absent,
        )
