"""Error budget of any reading (GUM): independent errors, root sum of squares, and the 95 % range
from their real shapes by simulation instead of a fixed factor of two."""

from __future__ import annotations

import math
from typing import Any

import numpy as np

from vector.kernel.budget import check

#: from the stated size to one standard deviation
SD = {"limits": 1 / math.sqrt(3), "sd": 1.0, "two_sd": 0.5, "step": 1 / math.sqrt(12)}


def combine_errors(
    size: list[float], shape: list[str], averages: list[bool], samples: int, draws: int = 200_000
) -> dict[str, Any]:
    rng = np.random.default_rng(0)
    base = np.zeros(draws)  # stays when averaging
    noise = 0.0  # variance of one reading that averages out
    sd = []
    for s, k, av in zip(size, shape, averages, strict=True):
        check()
        one = s * SD[k]
        sd.append(one / math.sqrt(samples) if av else one)
        if av:
            noise += one * one
        elif k in ("limits", "step"):
            half = s if k == "limits" else s / 2
            base += rng.uniform(-half, half, draws)
        else:
            base += rng.normal(0, one, draws)
    normal = rng.normal(0, 1, draws)

    def wide(n: float) -> float:
        return float(np.quantile(np.abs(base + normal * math.sqrt(noise / n)), 0.95))

    total = sum(v * v for v in sd)
    counts = [1, 2, 4, 8, 16, 32, 64, 128, 256, 512, 1024]
    # the largest each error can be: three standard deviations for those without limits
    worst = sum(
        s if k == "limits" else s / 2 if k == "step" else 3 * d
        for s, k, d in zip(size, shape, sd, strict=True)
    )
    return {
        "sd": sd,
        "share": [v * v / total if total else 0.0 for v in sd],
        "combined": math.sqrt(total),
        "expanded": wide(samples),
        "worst": worst,
        "n": counts,
        "by_n": [wide(n) for n in counts],
        "floor": float(np.quantile(np.abs(base), 0.95)),
    }
