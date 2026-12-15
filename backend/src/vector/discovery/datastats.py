"""Pure-Python statistics for dataset pattern discovery (no NumPy/SciPy).

Effect sizes (Pearson, Spearman, Cramér's V, eta squared, Mann-Kendall with Sen's slope, a
CUSUM mean-shift statistic), seeded permutation tests with Besag-Clifford sequential stopping,
Benjamini-Hochberg adjustment, percentile bootstrap intervals and robust outlier scores.
Every random step takes an explicit ``random.Random`` so results are reproducible.
"""

from __future__ import annotations

import math
import operator
import random
import zlib
from collections import Counter
from collections.abc import Callable, Sequence
from dataclasses import dataclass


def percentile(sorted_xs: Sequence[float], q: float) -> float:
    """Linear interpolation between closest ranks (Hyndman-Fan type 7, NumPy's default; the
    same rule as ``vector.scientific``, which this pure library may not import)."""
    n = len(sorted_xs)
    h = (n - 1) * q / 100
    lo = math.floor(h)
    hi = min(lo + 1, n - 1)
    return sorted_xs[lo] + (h - lo) * (sorted_xs[hi] - sorted_xs[lo])


__all__ = [
    "PermResult",
    "benjamini_hochberg",
    "bootstrap_ci",
    "chi2_statistic",
    "cramers_v",
    "cusum_change",
    "eta_squared",
    "hedges_g",
    "iqr_fences",
    "mann_kendall",
    "mean",
    "normal_sf",
    "pearson",
    "percentile",
    "permutation_test",
    "ranks",
    "rng",
    "robust_z",
    "sd",
    "seed_for",
    "sen_slope",
    "spearman",
]


def rng(seed: int) -> random.Random:
    """A seeded generator for statistical resampling (not for anything security-related)."""
    return random.Random(seed)  # noqa: S311 - reproducible statistics, not cryptography


def seed_for(base: int, key: str) -> int:
    """A per-test seed: stable across runs and platforms (CRC32, not ``hash``)."""
    return (base * 1_000_003 + zlib.crc32(key.encode())) & 0x7FFFFFFF


def mean(xs: Sequence[float]) -> float:
    return math.fsum(xs) / len(xs)


def sd(xs: Sequence[float]) -> float:
    """Sample standard deviation (n-1)."""
    n = len(xs)
    if n < 2:
        return 0.0
    m = mean(xs)
    return math.sqrt(math.fsum((x - m) ** 2 for x in xs) / (n - 1))


def ranks(xs: Sequence[float]) -> list[float]:
    """1-based ranks; ties get the average rank."""
    order = sorted(range(len(xs)), key=lambda i: xs[i])
    out = [0.0] * len(xs)
    i = 0
    while i < len(order):
        j = i
        while j + 1 < len(order) and xs[order[j + 1]] == xs[order[i]]:
            j += 1
        r = (i + j) / 2 + 1
        for k in range(i, j + 1):
            out[order[k]] = r
        i = j + 1
    return out


def _standardize(xs: Sequence[float]) -> list[float] | None:
    m = mean(xs)
    ss = math.fsum((x - m) ** 2 for x in xs)
    if ss <= 0:
        return None
    s = math.sqrt(ss)
    return [(x - m) / s for x in xs]


def pearson(x: Sequence[float], y: Sequence[float]) -> float | None:
    """Pearson's r, or None when either variable is constant."""
    zx, zy = _standardize(x), _standardize(y)
    if zx is None or zy is None:
        return None
    return max(-1.0, min(1.0, math.fsum(map(operator.mul, zx, zy))))


def spearman(x: Sequence[float], y: Sequence[float]) -> float | None:
    return pearson(ranks(x), ranks(y))


def chi2_statistic(a: Sequence[int], b: Sequence[int]) -> float:
    n = len(a)
    ca, cb = Counter(a), Counter(b)
    joint = Counter(zip(a, b, strict=True))
    chi2 = 0.0
    for i, ni in ca.items():
        for j, nj in cb.items():
            e = ni * nj / n
            chi2 += (joint.get((i, j), 0) - e) ** 2 / e
    return chi2


def cramers_v(a: Sequence[int], b: Sequence[int]) -> float | None:
    k = min(len(set(a)), len(set(b)))
    if k < 2:
        return None
    return math.sqrt(chi2_statistic(a, b) / (len(a) * (k - 1)))


def _ssb(values: Sequence[float], groups: Sequence[int]) -> float:
    sums: dict[int, float] = {}
    counts: dict[int, int] = {}
    for v, g in zip(values, groups, strict=True):
        sums[g] = sums.get(g, 0.0) + v
        counts[g] = counts.get(g, 0) + 1
    total = math.fsum(values)
    return math.fsum(s * s / counts[g] for g, s in sums.items()) - total * total / len(values)


def eta_squared(values: Sequence[float], groups: Sequence[int]) -> float | None:
    """Between-group sum of squares over total sum of squares (one-way ANOVA effect size)."""
    m = mean(values)
    sst = math.fsum((v - m) ** 2 for v in values)
    if sst <= 0 or len(set(groups)) < 2:
        return None
    return max(0.0, min(1.0, _ssb(values, groups) / sst))


def hedges_g(a: Sequence[float], b: Sequence[float]) -> float | None:
    """Standardized mean difference (b - a) with the small-sample correction."""
    na, nb = len(a), len(b)
    if na < 2 or nb < 2:
        return None
    sp2 = ((na - 1) * sd(a) ** 2 + (nb - 1) * sd(b) ** 2) / (na + nb - 2)
    if sp2 <= 0:
        return None
    j = 1 - 3 / (4 * (na + nb) - 9)
    return j * (mean(b) - mean(a)) / math.sqrt(sp2)


def normal_sf(z: float) -> float:
    """Upper tail of the standard normal."""
    return 0.5 * math.erfc(z / math.sqrt(2))


def mann_kendall(x: Sequence[float]) -> dict[str, float]:
    """Mann-Kendall S, its variance with the tie correction, Z (continuity-corrected) and the
    two-sided normal-approximation p (O(n^2): callers bound n)."""
    n = len(x)
    s = 0
    for i in range(n - 1):
        xi = x[i]
        for j in range(i + 1, n):
            d = x[j] - xi
            s += (d > 0) - (d < 0)
    ties = Counter(x)
    var = (n * (n - 1) * (2 * n + 5) - sum(t * (t - 1) * (2 * t + 5) for t in ties.values())) / 18
    if var <= 0:
        z = 0.0
    elif s > 0:
        z = (s - 1) / math.sqrt(var)
    elif s < 0:
        z = (s + 1) / math.sqrt(var)
    else:
        z = 0.0
    tau = s / (n * (n - 1) / 2)
    return {"S": float(s), "var_S": var, "Z": z, "p_normal": 2 * normal_sf(abs(z)), "tau": tau}


def sen_slope(
    t: Sequence[float], x: Sequence[float], rng: random.Random, max_pairs: int = 200_000
) -> tuple[float | None, bool]:
    """Median of pairwise slopes (x_j - x_i)/(t_j - t_i). Above ``max_pairs`` pairs a seeded
    random sample of pairs is used (returned flag True)."""
    n = len(x)
    total = n * (n - 1) // 2
    slopes: list[float] = []
    sampled = total > max_pairs
    if not sampled:
        for i in range(n - 1):
            for j in range(i + 1, n):
                dt = t[j] - t[i]
                if dt != 0:
                    slopes.append((x[j] - x[i]) / dt)
    else:
        for _ in range(max_pairs):
            i, j = rng.randrange(n), rng.randrange(n)
            if i == j:
                continue
            i, j = min(i, j), max(i, j)
            dt = t[j] - t[i]
            if dt != 0:
                slopes.append((x[j] - x[i]) / dt)
    if not slopes:
        return None, sampled
    slopes.sort()
    return percentile(slopes, 50), sampled


def cusum_change(x: Sequence[float], min_seg: int) -> tuple[int, float]:
    """Most likely single mean shift: index k (first index of the second segment) maximising
    |S_k| = |sum_{i<k}(x_i - mean)|, with the statistic max|S_k| / (sd * sqrt(n))."""
    n = len(x)
    m = mean(x)
    s_dev = sd(x) or 1.0
    best_k, best = min_seg, -1.0
    acc = 0.0
    for k in range(1, n):
        acc += x[k - 1] - m
        if min_seg <= k <= n - min_seg and abs(acc) > best:
            best, best_k = abs(acc), k
    return best_k, max(best, 0.0) / (s_dev * math.sqrt(n))


def _max_cusum(x: Sequence[float], min_seg: int, m: float) -> float:
    n = len(x)
    acc, best = 0.0, 0.0
    for k in range(1, n - min_seg + 1):
        acc += x[k - 1] - m
        if k >= min_seg and abs(acc) > best:
            best = abs(acc)
    return best


@dataclass(frozen=True)
class PermResult:
    p: float
    permutations: int
    exceedances: int
    stopped_early: bool
    min_attainable_p: float


def permutation_test(
    observed: float,
    draw: Callable[[], float],
    *,
    max_permutations: int,
    stop_after: int = 20,
    budget: list[int] | None = None,
    cost: int = 1,
) -> PermResult:
    """Two-sided (or one-sided if ``draw`` returns a signed statistic compared with a positive
    ``observed``) Monte-Carlo permutation test: p = (e + 1) / (B + 1), stopping early once
    ``stop_after`` permuted statistics reach the observed one (Besag & Clifford 1991: then
    p = e / B). ``budget`` is a shared one-element work counter (rows x permutations); when it
    runs out the test stops with a resolution-limited p."""
    tol = 1e-12 * max(1.0, abs(observed))
    e = 0
    b = 0
    while b < max_permutations:
        if budget is not None:
            if budget[0] <= 0 and b >= 99:
                break
            budget[0] -= cost
        b += 1
        if draw() >= observed - tol:
            e += 1
            if e >= stop_after:
                return PermResult(e / b, b, e, True, 1 / (b + 1))
    return PermResult((e + 1) / (b + 1), b, e, False, 1 / (b + 1))


def pearson_drawer(
    x: Sequence[float], y: Sequence[float], rng: random.Random
) -> Callable[[], float]:
    """|r| under random permutation of y (x, y already free of missing values)."""
    zx, zy = _standardize(x), _standardize(y)
    if zx is None or zy is None:
        raise ValueError("constant variable")
    zyp = list(zy)

    def draw() -> float:
        rng.shuffle(zyp)
        return abs(float(sum(map(operator.mul, zx, zyp))))

    return draw


def signed_pearson_drawer(
    x: Sequence[float], y: Sequence[float], rng: random.Random, sign: float
) -> Callable[[], float]:
    """sign * r under permutation (one-sided test in the direction ``sign``)."""
    zx, zy = _standardize(x), _standardize(y)
    if zx is None or zy is None:
        raise ValueError("constant variable")
    zyp = list(zy)

    def draw() -> float:
        rng.shuffle(zyp)
        return sign * float(sum(map(operator.mul, zx, zyp)))

    return draw


def chi2_drawer(a: Sequence[int], b: Sequence[int], rng: random.Random) -> Callable[[], float]:
    bp = list(b)

    def draw() -> float:
        rng.shuffle(bp)
        return chi2_statistic(a, bp)

    return draw


def ssb_drawer(
    values: Sequence[float], groups: Sequence[int], rng: random.Random
) -> Callable[[], float]:
    gp = list(groups)

    def draw() -> float:
        rng.shuffle(gp)
        return _ssb(values, gp)

    return draw


def ssb(values: Sequence[float], groups: Sequence[int]) -> float:
    return _ssb(values, groups)


def cusum_drawer(x: Sequence[float], min_seg: int, rng: random.Random) -> Callable[[], float]:
    xp = list(x)
    m = mean(x)
    s_dev = sd(x) or 1.0
    scale = s_dev * math.sqrt(len(x))

    def draw() -> float:
        rng.shuffle(xp)
        return _max_cusum(xp, min_seg, m) / scale

    return draw


def benjamini_hochberg(ps: Sequence[float]) -> list[float]:
    """BH-adjusted p-values (q-values), monotone, capped at 1."""
    m = len(ps)
    order = sorted(range(m), key=lambda i: ps[i])
    q = [1.0] * m
    prev = 1.0
    for rank in range(m, 0, -1):
        i = order[rank - 1]
        prev = min(prev, ps[i] * m / rank)
        q[i] = min(prev, 1.0)
    return q


def bootstrap_ci(
    n: int,
    stat: Callable[[list[int]], float | None],
    rng: random.Random,
    *,
    reps: int = 400,
    level: float = 0.95,
) -> tuple[float, float] | None:
    """Percentile bootstrap interval of ``stat`` over resampled row indices 0..n-1."""
    vals: list[float] = []
    for _ in range(reps):
        idx = [rng.randrange(n) for _ in range(n)]
        v = stat(idx)
        if v is not None and math.isfinite(v):
            vals.append(v)
    if len(vals) < reps // 2:
        return None
    vals.sort()
    a = (1 - level) / 2 * 100
    return percentile(vals, a), percentile(vals, 100 - a)


def robust_z(xs: Sequence[float]) -> list[float]:
    """Modified z-scores 0.6745 (x - median) / MAD (Iglewicz & Hoaglin); when MAD is 0 the
    mean absolute deviation is used (scaled by 0.7979, i.e. 1/1.2533)."""
    s = sorted(xs)
    med = percentile(s, 50)
    mad = percentile(sorted(abs(x - med) for x in xs), 50)
    if mad > 0:
        return [0.6745 * (x - med) / mad for x in xs]
    mean_ad = math.fsum(abs(x - med) for x in xs) / len(xs)
    if mean_ad <= 0:
        return [0.0] * len(xs)
    return [(x - med) / (1.253314 * mean_ad) for x in xs]


def iqr_fences(xs: Sequence[float], k: float = 1.5) -> tuple[float, float, float, float]:
    s = sorted(xs)
    q1, q3 = percentile(s, 25), percentile(s, 75)
    iqr = q3 - q1
    return q1, q3, q1 - k * iqr, q3 + k * iqr
