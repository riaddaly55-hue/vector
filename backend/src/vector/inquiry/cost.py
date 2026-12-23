"""What a study costs, and how it is made to fit the time given to it."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

#: runs a study needs at least and gains from at most, for k factors
NEED: dict[str, Callable[[int], tuple[int, int]]] = {
    "sweep": lambda k: (5, 200), "map": lambda k: (25, 900),
    "sensitivity": lambda k: (4 * (k + 1), 2048 * (k + 2)), "scatter": lambda k: (30, 5000),
    "best": lambda k: (10 * k + 10, 20_000), "limits": lambda k: (12 * k + 1, 400 * k + 1),
    "reduced": lambda k: (10 * k + 10, 400),
}  # fmt: skip
WISH = {"sweep": 41, "map": 225, "sensitivity": 8192, "scatter": 4000, "best": 0, "limits": 0,
        "reduced": 100}  # fmt: skip


def plan(kind: str, k: int, asked: int | None, per_run: float, budget: float,
         most: int | None = None) -> dict[str, Any]:  # fmt: skip
    """Number of runs that fits ``budget`` seconds at ``per_run`` seconds each. ``most`` is a
    limit of the model itself. Raises when not even the least useful number fits."""
    least, top = NEED[kind](k)
    want = asked or WISH[kind] or top
    if not asked:  # nobody asked for many: a part of the time is enough
        share = 2 if kind == "sensitivity" else 8
        want = min(want, max(int(budget / share / max(per_run, 1e-6)), least))
    want = min(max(want, least), top)
    fits = int(budget / max(per_run, 1e-6))
    if most is not None:
        fits = min(fits, most)
    if fits < least:
        raise ValueError(
            f"a {kind} study needs at least {least} runs, {_time(least * per_run)} at "
            f"{_time(per_run)} each; {fits} fit. Use fewer factors or a coarser model"
            + (", or run it in the background" if budget < 900 and most is None else "")
        )
    n = min(want, fits)
    note = ""
    if n < want:
        note = f"{n} runs instead of {want}: one takes {_time(per_run)}, " + (
            f"{_time(budget)} are allowed"
            if most is None or fits < most
            else "the model allows no more"
        )
    return {"runs": n, "asked": want, "per_run_s": per_run, "estimate_s": n * per_run, "note": note}


def _time(s: float) -> str:
    if s < 0.1:
        return f"{1000 * s:.2g} ms"
    if s < 100:
        return f"{s:.2g} s"
    return f"{s / 60:.0f} min"


def priority(estimate_s: float) -> int:
    """Short studies first in the background queue (a higher number is claimed earlier)."""
    return 3 if estimate_s < 30 else 2 if estimate_s < 180 else 1
