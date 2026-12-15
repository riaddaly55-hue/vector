"""Pattern discovery on a dataset, with statistical verification (pure Python).

Pipeline: profile -> seeded split into a discovery half and a held-out half -> candidate
tests -> seeded permutation p-values on the discovery half -> Benjamini-Hochberg across every
test -> for the tests under the FDR level: replication on the held-out half (never used for
selection) and an effect-size bootstrap interval on all rows -> ranked findings.

Tests (one family for the FDR adjustment):

* numeric x numeric: Pearson r and Spearman rho (each its own test);
* categorical x categorical: Cramér's V (permuted chi-square);
* numeric x categorical: eta squared (permuted between-group sum of squares), with group means
  and the largest pairwise standardized difference (Hedges g) as the subgroup difference;
* monotonic trend of each numeric column over the time column (or the row order): Spearman rho
  against time as the permutation statistic, Mann-Kendall S/Z and Sen's slope reported for the
  tests that pass the FDR level;
* change points: binary segmentation with the CUSUM mean-shift statistic, each split tested by
  permutation within its segment.

Anomalies (robust z > 3.5) are flagged observations, not tests. A finding *survives* only if
its BH q-value is at or below ``alpha``, its permutation test could resolve such a p-value, the
sample is large enough, and the effect replicates (same direction, one-sided permutation
p < ``replication_alpha``) on the held-out half. Nothing here establishes causation.
"""

from __future__ import annotations

import math
import random
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from vector.discovery import datastats as ds
from vector.discovery.datasets import Column, Table, profile

SCHEMA = "discovery.patterns.v0"
CAUSATION_WARNING = (
    "Correlation is not causation: an association found in observational data can come from "
    "a common cause, reverse causation, selection or measurement artifacts."
)
MULTIPLE_TESTING_WARNING = (
    "Multiple testing: {m} tests were run on the same data. Benjamini-Hochberg controls the "
    "expected proportion of false discoveries among the reported findings at {alpha:g}; it "
    "does not make any single finding certain."
)
CONFOUNDER_WARNING = (
    "Confounders: only measured variables can be checked (partial correlations below); "
    "unmeasured common causes remain possible for every association."
)
HOLDOUT_NOTE = (
    "The held-out half is not used to find or select patterns, so replication on it guards "
    "against chance patterns of the search. It comes from the same dataset, so it does not "
    "guard against biases shared by the whole dataset: it is not an independent replication."
)
EXCHANGEABILITY_NOTE = (
    "Permutation tests assume exchangeable rows under the null hypothesis. Autocorrelated "
    "(time-ordered) data violates this, so trend and change-point p-values may be too small "
    "for serially dependent series."
)
DREDGING_NOTE = (
    "These patterns were found by searching the data, so they are hypotheses to test on new "
    "data, not confirmed results."
)


@dataclass(frozen=True)
class Options:
    alpha: float = 0.05
    replication_alpha: float = 0.05
    seed: int = 1729
    min_n: int = 20
    min_level: int = 5
    max_analysis_rows: int = 3000
    max_permutations: int | None = None
    bootstrap: int = 400
    time_column: str | None = None
    columns: tuple[str, ...] | None = None
    max_change_points: int = 3
    work_budget: int = 200_000_000  # rows x permutations, shared by all tests
    z_threshold: float = 3.5


@dataclass
class _Test:
    id: str
    kind: str  # pearson | spearman | cramers_v | eta_squared | trend | change_point
    family: str  # association | trend | change_point
    variables: list[str]
    rows: list[int]  # analysis-row positions used (time-ordered for trend / change point)
    effect: float
    effect_name: str
    observed: float  # permutation statistic (>= 0)
    signed: bool
    stat: Callable[[list[int]], float | None]  # effect on a subset/resample of rows
    draw: Callable[[list[int], random.Random, float], Callable[[], float]]
    # draw(rows, rng, sign): permutation statistic; sign 0 = two-sided |stat|, +-1 one-sided
    details: dict[str, Any] = field(default_factory=dict)
    perm: ds.PermResult | None = None
    q: float = 1.0
    status: str = "not_tested"
    holdout: dict[str, Any] | None = None
    ci: tuple[float, float] | None = None
    all_rows: list[int] = field(default_factory=list)  # every complete row (effect, bootstrap)
    disc_effect: float = 0.0  # effect on the discovery half (``rows``)


def _iso(t: float) -> str:
    return datetime.fromtimestamp(t, UTC).isoformat()


class _Data:
    """Column vectors over the analysis rows, with categorical levels merged."""

    def __init__(self, table: Table, rows: list[int], opt: Options, warnings: list[str]) -> None:
        self.n = len(rows)
        self.num: dict[str, list[float | None]] = {}
        self.cat: dict[str, list[int | None]] = {}
        self.levels: dict[str, list[str]] = {}
        self.cols: dict[str, Column] = {c.name: c for c in table.columns}
        for c in table.columns:
            if c.kind == "numeric":
                self.num[c.name] = [c.values[r] for r in rows]
            elif c.kind == "categorical":
                labs = [c.labels[r] for r in rows]
                counts: dict[str, int] = {}
                for lab in labs:
                    if lab is not None:
                        counts[lab] = counts.get(lab, 0) + 1
                rare = {k for k, v in counts.items() if v < opt.min_level}
                other = sum(counts[k] for k in rare)
                keep = sorted(k for k in counts if k not in rare)
                if rare and other >= opt.min_level:
                    keep.append("(other)")
                    warnings.append(
                        f"{c.name}: {len(rare)} level(s) with fewer than {opt.min_level} rows "
                        "merged into '(other)'"
                    )
                elif rare:
                    warnings.append(
                        f"{c.name}: {other} row(s) in levels with fewer than {opt.min_level} rows "
                        "were excluded from its tests"
                    )
                if len(keep) < 2:
                    continue
                code = {k: i for i, k in enumerate(keep)}
                self.levels[c.name] = keep
                self.cat[c.name] = [
                    None
                    if lab is None
                    else code.get(lab, code.get("(other)"))
                    if lab in rare
                    else code[lab]
                    for lab in labs
                ]


def _complete(*vecs: Sequence[Any]) -> list[int]:
    return [i for i in range(len(vecs[0])) if all(v[i] is not None for v in vecs)]


def _f(v: Sequence[float | None], rows: Sequence[int]) -> list[float]:
    return [float(v[i]) for i in rows]  # type: ignore[arg-type]


def _c(v: Sequence[int | None], rows: Sequence[int]) -> list[int]:
    return [int(v[i]) for i in rows]  # type: ignore[arg-type]


# ---- test builders ---------------------------------------------------------------------------


def _pearson_test(
    tid: str,
    a: str,
    b: str,
    x: list[float | None],
    y: list[float | None],
    rows: list[int],
    rank: bool,
) -> _Test | None:
    def stat(idx: list[int]) -> float | None:
        xs, ys = _f(x, idx), _f(y, idx)
        return ds.spearman(xs, ys) if rank else ds.pearson(xs, ys)

    def draw(idx: list[int], rng: random.Random, sign: float) -> Callable[[], float]:
        xs, ys = _f(x, idx), _f(y, idx)
        if rank:
            xs, ys = ds.ranks(xs), ds.ranks(ys)
        if sign == 0:
            return ds.pearson_drawer(xs, ys, rng)
        return ds.signed_pearson_drawer(xs, ys, rng, sign)

    r = stat(rows)
    if r is None:
        return None
    return _Test(
        tid,
        "spearman" if rank else "pearson",
        "association",
        [a, b],
        rows,
        r,
        "spearman_rho" if rank else "pearson_r",
        abs(r),
        True,
        stat,
        draw,
    )


def _cramer_test(
    tid: str,
    a: str,
    b: str,
    x: list[int | None],
    y: list[int | None],
    rows: list[int],
    la: list[str],
    lb: list[str],
) -> _Test | None:
    def stat(idx: list[int]) -> float | None:
        return ds.cramers_v(_c(x, idx), _c(y, idx))

    def draw(idx: list[int], rng: random.Random, sign: float) -> Callable[[], float]:
        xs, ys = _c(x, idx), _c(y, idx)
        n = len(xs)
        k = max(1, min(len(set(xs)), len(set(ys))) - 1)
        inner = ds.chi2_drawer(xs, ys, rng)
        return lambda: math.sqrt(inner() / (n * k))

    v = stat(rows)
    if v is None:
        return None
    return _Test(
        tid,
        "cramers_v",
        "association",
        [a, b],
        rows,
        v,
        "cramers_v",
        v,
        False,
        stat,
        draw,
        details={"levels": {a: la, b: lb}},
    )


def _eta_test(
    tid: str,
    num: str,
    cat: str,
    x: list[float | None],
    g: list[int | None],
    rows: list[int],
    levels: list[str],
    min_level: int,
) -> _Test | None:
    counts: dict[int, int] = {}
    for i in rows:
        k = int(g[i])  # type: ignore[arg-type]
        counts[k] = counts.get(k, 0) + 1
    rows = [i for i in rows if counts[int(g[i])] >= min_level]  # type: ignore[arg-type]
    if len({g[i] for i in rows}) < 2:
        return None

    def stat(idx: list[int]) -> float | None:
        return ds.eta_squared(_f(x, idx), _c(g, idx))

    def draw(idx: list[int], rng: random.Random, sign: float) -> Callable[[], float]:
        xs, gs = _f(x, idx), _c(g, idx)
        m = ds.mean(xs)
        sst = math.fsum((v - m) ** 2 for v in xs) or 1.0
        inner = ds.ssb_drawer(xs, gs, rng)
        return lambda: inner() / sst

    e = stat(rows)
    if e is None:
        return None
    groups: dict[int, list[float]] = {}
    for i in rows:
        groups.setdefault(int(g[i]), []).append(float(x[i]))  # type: ignore[arg-type]
    means = {
        levels[k]: {"n": len(v), "mean": ds.mean(v), "sd": ds.sd(v)}
        for k, v in sorted(groups.items())
    }
    best: dict[str, Any] | None = None
    keys = sorted(groups)
    for i, ka in enumerate(keys):
        for kb in keys[i + 1 :]:
            gg = ds.hedges_g(groups[ka], groups[kb])
            if gg is not None and (best is None or abs(gg) > abs(best["hedges_g"])):
                best = {
                    "from": levels[ka],
                    "to": levels[kb],
                    "hedges_g": gg,
                    "mean_difference": ds.mean(groups[kb]) - ds.mean(groups[ka]),
                }
    return _Test(
        tid,
        "eta_squared",
        "association",
        [num, cat],
        rows,
        e,
        "eta_squared",
        e,
        False,
        stat,
        draw,
        details={"group_means": means, "largest_subgroup_difference": best},
    )


def _trend_test(
    tid: str, col: str, t: list[float], x: list[float | None], rows: list[int], axis: str
) -> _Test | None:
    def stat(idx: list[int]) -> float | None:
        return ds.spearman([t[i] for i in idx], _f(x, idx))

    def draw(idx: list[int], rng: random.Random, sign: float) -> Callable[[], float]:
        tr, xr = ds.ranks([t[i] for i in idx]), ds.ranks(_f(x, idx))
        if sign == 0:
            return ds.pearson_drawer(tr, xr, rng)
        return ds.signed_pearson_drawer(tr, xr, rng, sign)

    r = stat(rows)
    if r is None:
        return None
    return _Test(
        tid, "trend", "trend", [col], rows, r, "spearman_rho_vs_" + axis, abs(r), True, stat, draw
    )


def _cp_stat(
    x: list[float | None], t: list[float], split_t: float
) -> Callable[[list[int]], float | None]:
    def stat(idx: list[int]) -> float | None:
        before = [float(x[i]) for i in idx if t[i] < split_t]  # type: ignore[arg-type]
        after = [float(x[i]) for i in idx if t[i] >= split_t]  # type: ignore[arg-type]
        if len(before) < 2 or len(after) < 2:
            return None
        return ds.mean(after) - ds.mean(before)

    return stat


def _cp_draw(
    x: list[float | None], t: list[float], split_t: float, min_seg: int
) -> Callable[[list[int], random.Random, float], Callable[[], float]]:
    def draw(idx: list[int], rng: random.Random, sign: float) -> Callable[[], float]:
        xs = _f(x, idx)
        if sign == 0:
            return ds.cusum_drawer(xs, max(2, min_seg), rng)
        # one-sided mean difference at the fixed split (hold-out replication)
        labels = [1 if t[i] >= split_t else 0 for i in idx]
        n1 = sum(labels)
        n0 = len(labels) - n1
        lp = list(labels)

        def d() -> float:
            rng.shuffle(lp)
            s1 = math.fsum(v for v, k in zip(xs, lp, strict=True) if k)
            s0 = math.fsum(xs) - s1
            return sign * (s1 / max(n1, 1) - s0 / max(n0, 1))

        return d

    return draw


# ---- analysis --------------------------------------------------------------------------------


def _choose_rows(table: Table, opt: Options, warnings: list[str]) -> list[int]:
    rows = list(range(table.rows))
    if len(rows) > opt.max_analysis_rows:
        rng = ds.rng(ds.seed_for(opt.seed, "rows"))
        rows = sorted(rng.sample(rows, opt.max_analysis_rows))
        warnings.append(
            f"{table.rows} rows loaded; a seeded random sample of {opt.max_analysis_rows} rows "
            "was analysed (row-order patterns keep their order)"
        )
    return rows


def _time_axis(
    table: Table, rows: list[int], opt: Options, warnings: list[str]
) -> tuple[str, str, list[float | None]]:
    """(axis label, column name or '', time values per analysis row)."""
    col: Column | None = None
    if opt.time_column:
        col = table.column(opt.time_column)
        if col is None or col.kind not in ("datetime", "numeric"):
            raise ValueError(f"time column {opt.time_column!r} is not a datetime or numeric column")
    else:
        col = next((c for c in table.columns if c.kind == "datetime"), None)
    if col is None:
        warnings.append(
            "no time column: trends and change points use the row order, which is meaningful "
            "only if the rows are in time (or another natural) order"
        )
        return "row_index", "", [float(r) for r in rows]
    vals = [col.values[r] for r in rows]
    if col.kind == "datetime":
        vals = [None if v is None else v / 86400.0 for v in vals]  # days
        return "time_days", col.name, vals
    return col.name, col.name, vals


def _run_perm(test: _Test, opt: Options, b_max: int, budget: list[int]) -> None:
    rng = ds.rng(ds.seed_for(opt.seed, test.id + "|" + "|".join(test.variables) + test.kind))
    draw = test.draw(test.rows, rng, 0.0)
    test.perm = ds.permutation_test(
        test.observed, draw, max_permutations=b_max, budget=budget, cost=max(1, len(test.rows))
    )


def _holdout(test: _Test, half_b: set[int], opt: Options, budget: list[int]) -> dict[str, Any]:
    rows_b = [i for i in test.all_rows if i in half_b]
    out: dict[str, Any] = {"n_discovery_half": len(test.rows), "n_holdout_half": len(rows_b)}
    if len(rows_b) < max(10, opt.min_n // 2):
        out.update({"replicated": False, "reason": "hold-out half too small"})
        return out
    eff_b = test.stat(rows_b)
    out["effect_discovery_half"] = test.disc_effect
    out["effect_holdout_half"] = eff_b
    if eff_b is None:
        out.update({"replicated": False, "reason": "effect undefined on the hold-out half"})
        return out
    rng = ds.rng(ds.seed_for(opt.seed, "holdout|" + test.id))
    if test.signed or test.kind == "change_point":
        sign = 1.0 if test.disc_effect >= 0 else -1.0
        try:
            draw = test.draw(rows_b, rng, sign)
        except ValueError:
            out.update({"replicated": False, "reason": "constant variable on the hold-out half"})
            return out
        perm = ds.permutation_test(
            sign * eff_b, draw, max_permutations=999, budget=budget, cost=len(rows_b)
        )
        same = eff_b * test.disc_effect > 0
        out["test"] = "one-sided permutation in the discovered direction"
    else:
        draw = test.draw(rows_b, rng, 0.0)
        perm = ds.permutation_test(
            eff_b, draw, max_permutations=999, budget=budget, cost=len(rows_b)
        )
        same = True
        out["test"] = "permutation (no direction)"
    out["p_holdout"] = perm.p
    out["permutations"] = perm.permutations
    out["replicated"] = bool(same and perm.p < opt.replication_alpha)
    if not out["replicated"]:
        out["reason"] = (
            "opposite direction on the hold-out half"
            if not same
            else (f"hold-out p = {perm.p:.3g} is not below {opt.replication_alpha:g}")
        )
    return out


def _resampled(t: _Test) -> Callable[[list[int]], float | None]:
    base, stat = t.all_rows, t.stat
    return lambda idx: stat([base[i] for i in idx])


def _strength(t: _Test) -> float:
    if t.kind == "eta_squared":
        return math.sqrt(max(t.effect, 0.0))
    if t.kind == "change_point":
        g = float(t.details.get("hedges_g") or 0.0)
        return abs(g) / math.sqrt(g * g + 4)
    return abs(t.effect)


def _partial(r_ab: float, r_ac: float, r_bc: float) -> float | None:
    den = math.sqrt(max(0.0, (1 - r_ac**2) * (1 - r_bc**2)))
    return None if den <= 1e-12 else (r_ab - r_ac * r_bc) / den


def analyze(table: Table, opt: Options | None = None) -> dict[str, Any]:
    opt = opt or Options()
    warnings: list[str] = list(table.warnings)
    if opt.columns:
        keep = set(opt.columns) | ({opt.time_column} if opt.time_column else set())
        missing = [c for c in opt.columns if table.column(c) is None]
        if missing:
            raise ValueError(f"unknown column(s): {', '.join(missing)}")
        table = Table(
            [c for c in table.columns if c.name in keep or c.header in keep],
            table.rows,
            table.source,
            table.warnings,
        )
    prof = profile(table)
    rows = _choose_rows(table, opt, warnings)
    axis, time_col, tvals = _time_axis(table, rows, opt, warnings)
    data = _Data(table, rows, opt, warnings)
    n = data.n
    nums = [k for k in data.num if k != time_col]
    cats = list(data.cat)
    tests: list[_Test] = []
    skipped: list[dict[str, Any]] = []
    # hold-out split first: discovery (p-values, BH, change-point location) uses half A only
    split_rng = ds.rng(ds.seed_for(opt.seed, "holdout-split"))
    perm_rows = list(range(n))
    split_rng.shuffle(perm_rows)
    half_b = set(perm_rows[n // 2 :])
    half_min = max(10, opt.min_n // 2)

    def tid() -> str:
        return f"T{len(tests) + 1}"

    def add(t: _Test | None) -> None:
        if t is None:
            return
        t.all_rows = t.rows
        t.rows = [i for i in t.all_rows if i not in half_b]
        e = t.stat(t.rows) if len(t.rows) >= half_min else None
        if e is None:
            skipped.append(
                {
                    "kind": t.family,
                    "variables": t.variables,
                    "reason": "too few usable rows (or a constant variable) in the discovery half",
                }
            )
            return
        t.disc_effect = e
        t.observed = abs(e) if t.signed else e
        tests.append(t)

    def need(kind: str, variables: list[str], k: int) -> bool:
        if k < opt.min_n:
            skipped.append(
                {
                    "kind": kind,
                    "variables": variables,
                    "reason": f"only {k} complete rows (minimum {opt.min_n})",
                }
            )
            return False
        return True

    for i, a in enumerate(nums):
        for b in nums[i + 1 :]:
            rr = _complete(data.num[a], data.num[b])
            if not need("association", [a, b], len(rr)):
                continue
            for rank in (False, True):
                add(_pearson_test(tid(), a, b, data.num[a], data.num[b], rr, rank))
    for i, a in enumerate(cats):
        for b in cats[i + 1 :]:
            rr = _complete(data.cat[a], data.cat[b])
            if need("association", [a, b], len(rr)):
                add(
                    _cramer_test(
                        tid(), a, b, data.cat[a], data.cat[b], rr, data.levels[a], data.levels[b]
                    )
                )
    for a in nums:
        for b in cats:
            rr = _complete(data.num[a], data.cat[b])
            if need("association", [a, b], len(rr)):
                add(
                    _eta_test(
                        tid(), a, b, data.num[a], data.cat[b], rr, data.levels[b], opt.min_level
                    )
                )
    tser: dict[str, list[int]] = {}
    t_list: list[float] = [v if v is not None else math.nan for v in tvals]
    for a in nums:
        rr = sorted(_complete(data.num[a], tvals), key=lambda i: (t_list[i], i))
        tser[a] = rr
        if need("trend", [a], len(rr)):
            add(_trend_test(tid(), a, t_list, data.num[a], rr, axis))
    # family size estimate (change points are found during segmentation)
    cp_cols = [
        a for a in nums if len([i for i in tser[a] if i not in half_b]) >= max(30, opt.min_n)
    ]
    m_est = len(tests) + len(cp_cols) * opt.max_change_points
    if opt.max_permutations:
        b_max = opt.max_permutations
    else:
        b_max = min(9999, max(999, math.ceil(4 * max(m_est, 1) / opt.alpha) - 1))
    budget = [opt.work_budget]
    for t in tests:
        _run_perm(t, opt, b_max, budget)
    # change points: binary segmentation over the ordered series
    for a in cp_cols:
        full = tser[a]
        series = [i for i in full if i not in half_b]
        min_seg = max(10, len(series) // 20)
        queue = [(0, len(series))]
        found = 0
        while queue and found < opt.max_change_points:
            lo, hi = queue.pop(0)
            seg = series[lo:hi]
            if len(seg) < 2 * min_seg:
                continue
            xs = _f(data.num[a], seg)
            k, stat_v = ds.cusum_change(xs, min_seg)
            split_t = t_list[seg[k]]
            if any(t_list[i] >= split_t for i in seg[:k]):
                continue  # tied times straddle the split
            stat_fn = _cp_stat(data.num[a], t_list, split_t)
            t_lo = t_list[seg[0]] if lo > 0 else -math.inf
            t_hi = t_list[series[hi]] if hi < len(series) else math.inf
            all_seg = [i for i in full if t_lo <= t_list[i] < t_hi]
            before = _f(data.num[a], [i for i in all_seg if t_list[i] < split_t])
            after = _f(data.num[a], [i for i in all_seg if t_list[i] >= split_t])
            g = ds.hedges_g(before, after)
            t5 = _Test(
                tid(),
                "change_point",
                "change_point",
                [a],
                seg,
                ds.mean(after) - ds.mean(before),
                "mean_shift",
                stat_v,
                False,
                stat_fn,
                _cp_draw(data.num[a], t_list, split_t, min_seg),
                details={
                    "split_position": full.index(seg[k]),
                    "split_at": _iso(split_t * 86400) if axis == "time_days" else split_t,
                    "axis": axis,
                    "mean_before": ds.mean(before),
                    "mean_after": ds.mean(after),
                    "n_before": len(before),
                    "n_after": len(after),
                    "hedges_g": g,
                    "cusum_statistic_discovery_half": stat_v,
                },
                all_rows=all_seg,
                disc_effect=ds.mean(xs[k:]) - ds.mean(xs[:k]),
            )
            _run_perm(t5, opt, b_max, budget)
            tests.append(t5)
            found += 1
            assert t5.perm is not None
            if t5.perm.p < opt.alpha:  # keep splitting only where a shift is evident
                queue += [(lo, lo + k), (lo + k, hi)]
    # Benjamini-Hochberg over the whole family
    ps = [t.perm.p if t.perm else 1.0 for t in tests]
    qs = ds.benjamini_hochberg(ps) if ps else []
    m = len(tests)
    for t, q in zip(tests, qs, strict=True):
        t.q = q
        assert t.perm is not None
        if q > opt.alpha:
            limited = t.perm.exceedances == 0 and t.perm.min_attainable_p * m > opt.alpha
            t.status = "resolution_limited" if limited else "failed_fdr"
            continue
        t.holdout = _holdout(t, half_b, opt, budget)
        if not t.holdout["replicated"]:
            t.status = "failed_holdout"
            continue
        t.status = "survived"
        rng = ds.rng(ds.seed_for(opt.seed, "bootstrap|" + t.id))
        t.ci = ds.bootstrap_ci(len(t.all_rows), _resampled(t), rng, reps=opt.bootstrap)
    survivors = [t for t in tests if t.status == "survived"]
    # trend descriptives (Mann-Kendall, Sen's slope) for surviving trends
    for t in survivors:
        if t.kind == "trend":
            sub = t.all_rows
            if len(sub) > 2000:
                sub = sorted(
                    ds.rng(ds.seed_for(opt.seed, "mk|" + t.id)).sample(sub, 2000),
                    key=lambda i: (t_list[i], i),
                )
            xs = _f(data.num[t.variables[0]], sub)
            mk = ds.mann_kendall(xs)
            slope, sampled = ds.sen_slope(
                [t_list[i] for i in sub], xs, ds.rng(ds.seed_for(opt.seed, "sen|" + t.id))
            )
            t.details.update(
                {
                    "mann_kendall": mk,
                    "sen_slope": slope,
                    "sen_slope_per": axis,
                    "sen_slope_sampled_pairs": sampled,
                    "mk_rows": len(sub),
                }
            )
    # measured-confounder check for surviving numeric associations
    for t in survivors:
        if t.kind not in ("pearson", "spearman"):
            continue
        a, b = t.variables
        checks = []
        for c in nums:
            if c in (a, b):
                continue
            rr = _complete(data.num[a], data.num[b], data.num[c])
            if len(rr) < opt.min_n:
                continue
            fa, fb, fc = _f(data.num[a], rr), _f(data.num[b], rr), _f(data.num[c], rr)
            corr = ds.spearman if t.kind == "spearman" else ds.pearson
            r_ab, r_ac, r_bc = corr(fa, fb), corr(fa, fc), corr(fb, fc)
            if r_ab is None or r_ac is None or r_bc is None:
                continue
            if abs(r_ac) >= 0.3 and abs(r_bc) >= 0.3:
                checks.append(
                    {
                        "variable": c,
                        "r_with_" + a: r_ac,
                        "r_with_" + b: r_bc,
                        "partial_r": _partial(r_ab, r_ac, r_bc),
                        "n": len(rr),
                    }
                )
        t.details["measured_confounder_candidates"] = checks
    # trend and change point on the same variable compete as descriptions
    for t in survivors:
        if t.family in ("trend", "change_point"):
            other = [
                o.id
                for o in survivors
                if o.variables == t.variables
                and o.family != t.family
                and o.family in ("trend", "change_point")
            ]
            if other:
                t.details["competing_descriptions"] = other
    survivors.sort(key=lambda t: (-_strength(t), t.q, t.id))
    findings = [_finding(t, f"F{i + 1}") for i, t in enumerate(survivors)]
    to_finding = {t.id: f["id"] for t, f in zip(survivors, findings, strict=True)}
    for f in findings:
        if "competing_descriptions" in f["details"]:
            f["details"]["competing_descriptions"] = [
                to_finding[x] for x in f["details"]["competing_descriptions"]
            ]
    anomalies = _anomalies(prof, opt)
    statuses: dict[str, int] = {}
    for t in tests:
        statuses[t.status] = statuses.get(t.status, 0) + 1
    if budget[0] <= 0:
        warnings.append(
            "the permutation work budget ran out: later tests used fewer permutations "
            "(marked resolution_limited when that prevents a decision)"
        )
    return {
        "schema": SCHEMA,
        "dataset": {**table.source, "rows_analysed": n, "columns": len(table.columns)},
        "profile": prof,
        "method": {
            "alpha_fdr": opt.alpha,
            "replication_alpha": opt.replication_alpha,
            "seed": opt.seed,
            "max_permutations": b_max,
            "permutation_stopping": (
                "Besag-Clifford: stop after 20 permuted statistics reach the observed one"
            ),
            "bootstrap_replicates": opt.bootstrap,
            "min_n": opt.min_n,
            "min_level_rows": opt.min_level,
            "holdout": (
                "a seeded random half of the rows is held out: permutation p-values, BH and "
                "change-point locations use the other (discovery) half only; a finding must "
                "replicate on the held-out half; effects and bootstrap intervals use all rows"
            ),
            "time_axis": axis,
            "time_column": time_col or None,
            "tests": m,
            "work_budget_left": max(budget[0], 0),
        },
        "tests": [_test_row(t) for t in tests],
        "status_counts": statuses,
        "findings": findings,
        "skipped": skipped[:200],
        "anomalies": anomalies,
        "warnings": warnings,
        "statements": [
            CAUSATION_WARNING,
            MULTIPLE_TESTING_WARNING.format(m=m, alpha=opt.alpha),
            CONFOUNDER_WARNING,
            HOLDOUT_NOTE,
            EXCHANGEABILITY_NOTE,
            DREDGING_NOTE,
        ],
    }


def _test_row(t: _Test) -> dict[str, Any]:
    return {
        "id": t.id,
        "kind": t.kind,
        "variables": t.variables,
        "n": len(t.all_rows),
        "n_discovery": len(t.rows),
        "effect_name": t.effect_name,
        "effect": t.effect,
        "effect_discovery_half": t.disc_effect,
        "p_perm": t.perm.p if t.perm else None,
        "permutations": t.perm.permutations if t.perm else 0,
        "q_bh": t.q,
        "status": t.status,
    }


def _describe(t: _Test) -> str:
    if t.kind in ("pearson", "spearman"):
        a, b = t.variables
        word = "increases" if t.effect > 0 else "decreases"
        return f"{b} tends to {word[:-1]} as {a} increases ({t.effect_name} = {t.effect:.3f})"
    if t.kind == "cramers_v":
        return f"{t.variables[0]} and {t.variables[1]} are associated (Cramér's V = {t.effect:.3f})"
    if t.kind == "eta_squared":
        best = t.details.get("largest_subgroup_difference") or {}
        extra = ""
        if best:
            extra = (
                f"; largest subgroup difference {best['to']} vs {best['from']}: "
                f"{best['mean_difference']:.4g} (Hedges g = {best['hedges_g']:.2f})"
            )
        a, g = t.variables
        return f"{a} differs between {g} groups (eta² = {t.effect:.3f}){extra}"
    if t.kind == "trend":
        word = "increasing" if t.effect > 0 else "decreasing"
        return f"{t.variables[0]} shows a monotonic {word} trend ({t.effect_name} = {t.effect:.3f})"
    d = t.details
    return (
        f"{t.variables[0]} shifts in mean at {d['split_at']} (position {d['split_position']}): "
        f"{d['mean_before']:.4g} -> {d['mean_after']:.4g}"
    )


def _finding(t: _Test, fid: str) -> dict[str, Any]:
    assert t.perm is not None
    return {
        "id": fid,
        "test": t.id,
        "kind": t.family,
        "measure": t.kind,
        "variables": t.variables,
        "statement": _describe(t),
        "n": len(t.all_rows),
        "n_discovery": len(t.rows),
        "effect_name": t.effect_name,
        "effect": t.effect,
        "ci95_bootstrap": list(t.ci) if t.ci else None,
        "p_perm": t.perm.p,
        "permutations": t.perm.permutations,
        "q_bh": t.q,
        "holdout": t.holdout,
        "strength": _strength(t),
        "details": t.details,
        "status": "survived",
    }


def _anomalies(prof: dict[str, Any], opt: Options) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for c in prof["columns"]:
        o = c.get("outliers")
        if c["kind"] != "numeric" or not o or not o["robust_z_count"]:
            continue
        out.append(
            {
                "id": f"A{len(out) + 1}",
                "kind": "anomaly",
                "variable": c["name"],
                "rows": o["robust_z"][:10],
                "count": o["robust_z_count"],
                "method": f"robust z (median/MAD) above {opt.z_threshold:g}",
                "note": "a flagged value is an observation to check, not an error by itself",
            }
        )
    return out
