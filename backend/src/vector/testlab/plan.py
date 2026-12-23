"""Experiment plans: which runs, how many repeats, in which order, and what to write down."""

from __future__ import annotations

import itertools
import math
from typing import Any

import numpy as np
from numpy.typing import NDArray

type Arr = NDArray[np.float64]
LETTERS = "ABCDEFG"
#: generators of the half and smaller fractions (Montgomery, table of 2^(k-p) designs)
FRACTIONS: dict[int, dict[str, str]] = {
    3: {"C": "AB"}, 4: {"D": "ABC"}, 5: {"E": "ABCD"}, 6: {"E": "ABC", "F": "BCD"},
    7: {"E": "ABC", "F": "BCD", "G": "ACD"},
}  # fmt: skip


def _times(a: str, b: str) -> str:
    return "".join(sorted(set(a) ^ set(b)))


def aliases(k: int) -> tuple[int, dict[str, list[str]]]:
    """Resolution of the fraction, and what each main effect and pair cannot be told from."""
    words = [_times(g, out) for g, out in ((v, c) for c, v in FRACTIONS[k].items())]
    group = {""}
    for w in words:
        group |= {_times(g, w) for g in group}
    group.discard("")
    names = list(LETTERS[:k]) + ["".join(p) for p in itertools.combinations(LETTERS[:k], 2)]
    out = {n: sorted(x for x in (_times(n, g) for g in group) if 0 < len(x) <= 2 and x != n)
           for n in names}  # fmt: skip
    return min(len(g) for g in group), {n: v for n, v in out.items() if v}


def points(kind: str, k: int, seed: int, runs: int) -> Arr:
    """Settings from −1 to 1, one row for each run."""
    if kind == "full":
        return np.array(list(itertools.product((-1.0, 1.0), repeat=k)))
    if kind == "three":
        return np.array(list(itertools.product((-1.0, 0.0, 1.0), repeat=k)))
    if kind == "fraction":
        if k not in FRACTIONS:
            raise ValueError("a fraction needs 3 to 7 factors")
        base = [c for c in LETTERS[:k] if c not in FRACTIONS[k]]
        rows = []
        for r in itertools.product((-1.0, 1.0), repeat=len(base)):
            v = dict(zip(base, r, strict=True))
            for c, g in FRACTIONS[k].items():
                v[c] = math.prod(v[x] for x in g)
            rows.append([v[c] for c in LETTERS[:k]])
        return np.array(rows)
    if kind == "curve":
        # central composite, scaled so that the star stays within the given limits
        if not 2 <= k <= 5:
            raise ValueError("this plan needs 2 to 5 factors")
        far = 2 ** (k / 4)
        cube = np.array(list(itertools.product((-1.0, 1.0), repeat=k))) / far
        star = np.concatenate([np.eye(k), -np.eye(k)])
        return np.concatenate([cube, star, np.zeros((max(3, k + 1), k))])
    from scipy.stats import qmc

    return np.asarray(
        qmc.scale(qmc.LatinHypercube(k, rng=seed).random(runs), [-1.0] * k, [1.0] * k)
    )


def power(per_side: int, spare: int, ratio: float, alpha: float = 0.05) -> float:
    """Chance to see a difference of ``ratio`` standard deviations between two halves."""
    from scipy.stats import nct
    from scipy.stats import t as student

    if spare < 1:
        return 0.0
    nc = ratio * math.sqrt(per_side / 2)
    q = float(student.ppf(1 - alpha / 2, spare))
    p = float(1 - nct.cdf(q, spare, nc) + nct.cdf(-q, spare, nc))
    return p if math.isfinite(p) else 1.0


def repeats(rows: int, terms: int, ratio: float, want: float = 0.8, most: int = 50) -> tuple[
    int, float]:  # fmt: skip
    """Repeats of a two-level plan that show the difference with chance ``want``."""
    p = 0.0
    for r in range(1, most + 1):
        n = rows * r
        p = power(n // 2, n - terms, ratio)
        if p >= want:
            return r, p
    return most, p


def order(rows: int, times: int, blocks: int, seed: int) -> list[tuple[int, int, int]]:
    """(setting, repeat, block): random order within each block; repeats go to different blocks
    when there are enough of them."""
    rng = np.random.default_rng(seed)
    all_runs = [(i, r) for r in range(times) for i in rng.permutation(rows).tolist()]
    out, n = [], len(all_runs)
    for b in range(blocks):  # sizes differ by one run at most
        part = all_runs[b * n // blocks : (b + 1) * n // blocks]
        out += [(*part[i], b + 1) for i in rng.permutation(len(part)).tolist()]
    return out


COMMON = [
    "Write down before the first run: aim, response, unit, the difference that matters, the plan.",
    "Mark every specimen; note batch, supplier, date and the person who made it.",
    "Check the instrument against a reference piece at the start and at the end of each block.",
    "Follow the random order of the sheet, even when it is inconvenient.",
    "Write each result in the sheet at once, with everything unusual; never delete a value.",
    "Leave out a value only for a cause you can name, and say so in the report.",
]
#: standard, steps, what to record, dangers
TESTS: dict[str, tuple[str, list[str], list[str], list[str]]] = {
    "tensile": ("ISO 527 (plastics), ISO 6892-1 (metals)", [
        "Condition the specimens (plastics: 23 °C, 50 % humidity, at least 88 h).",
        "Measure width and thickness at three places in the gauge length; use the mean.",
        "Clamp in line with the axis; set the force to zero before clamping.",
        "Pull at a constant speed (stiffness of plastics: 1 mm/min) with an extensometer.",
        "Discard specimens that slip or break in the clamp, and test a new one.",
    ], ["width mm", "thickness mm", "gauge length mm", "speed mm/min", "temperature °C",
        "humidity %", "place of break"],
        ["Eye protection: brittle specimens splinter.", "Keep hands away from the clamps."]),
    "peel": ("ISO 8510, ASTM D1876", [
        "Prepare all surfaces the same way and note the time until bonding.",
        "Bond with a constant glue line; cure as the maker says; condition 24 h.",
        "Peel at a constant angle and speed over at least 150 mm.",
        "Leave out the first 25 mm; average the next 100 mm or more.",
        "Look at both faces: glue left on one side, on both, or a torn sheet.",
    ], ["width mm", "angle °", "speed mm/min", "surface treatment", "glue line mm", "cure",
        "kind of failure"], ["Solvents and primers: ventilation and gloves."]),
    "lap": ("ISO 4587, ASTM D1002", [
        "Prepare all surfaces the same way and note the time until bonding.",
        "Set overlap (12.5 mm) and glue line with a jig; remove the squeezed-out glue.",
        "Use tabs so that the pull runs through the glue line.",
        "Pull to failure in about one minute.",
        "Look at both faces and estimate the share of each kind of failure.",
    ], ["overlap mm", "width mm", "sheet thickness mm", "glue line mm", "surface treatment", "cure",
        "kind of failure"], ["Eye protection.", "Solvents and primers: ventilation and gloves."]),
    "viscosity": ("ISO 3219 (rotation), ISO 11443 (capillary)", [
        "Load the same amount each time; let it rest and reach the temperature.",
        "Sweep the shear rate up and then down; a gap between both shows thixotropy.",
        "Stop where the sample leaves the gap or the torque is too small.",
        "Repeat with a fresh sample; test a reference oil.",
    ], ["geometry", "gap mm", "temperature °C", "rest time s", "direction of the sweep"],
        ["Hot melts burn: gloves.", "Know the data sheet of each solvent."]),
    "ageing": ("ISO 188, ISO 11346, IEC 60216", [
        "Choose at least three temperatures; the lowest at most 25 K above that of use.",
        "Stay below any melting or glass transition the part does not pass in use.",
        "Take specimens out at 5 or more times; the last beyond the limit.",
        "Hang them freely; do not age different materials in one oven.",
        "Test the property after conditioning, always in the same way.",
    ], ["oven", "temperature °C", "time h", "place in the oven", "property before ageing"],
        ["Hot surfaces and fumes: ventilation."]),
    "impact": ("ISO 179 (Charpy), ISO 180 (Izod)", [
        "Cut notches with one sharp tool; measure the width left.",
        "Condition the specimens; test within 10 s after taking them out of the cold.",
        "Choose a pendulum that loses 10 to 80 % of its energy.",
        "Note the kind of break: complete, hinge, partial, none.",
    ], ["width left mm", "thickness mm", "temperature °C", "kind of break"],
        ["Keep out of the path of the pendulum."]),
    "general": ("your own method: write it down in full", [
        "Describe the set-up with a drawing, instruments, ranges and serial numbers.",
        "Do two trial runs that do not count, and correct the method.",
        "Keep everything that is not a factor constant, and write down its value.",
    ], ["temperature °C", "humidity %", "instrument", "operator"],
        ["List the dangers of the set-up before the first run."]),
}  # fmt: skip


def checklist(rows: int, times: int, blocks: int) -> list[dict[str, Any]]:
    """What makes the result repeatable by others."""
    return [
        {"key": "repeats", "good": times >= 3},
        {"key": "random", "good": True},
        {"key": "blocks", "good": blocks >= 2},
        {"key": "enough", "good": rows * times >= 8},
    ]
