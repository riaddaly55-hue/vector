"""Test results against calculated ones (Directive #4, capability 17): how far they are apart,
whether the scatter of the test explains it, whether the difference follows a course, and values
of a model fitted to the results (pure; NumPy and SciPy).

``judge`` compares two columns; ``fit`` finds values of a model by least squares (SciPy, trust
region) with their 95 % ranges, and says which values the data cannot tell apart."""

from __future__ import annotations

import math
import re
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import numpy as np
from numpy.typing import NDArray

type Arr = NDArray[np.float64]
SURE = 0.95
#: how much a chance pattern may pass for a real one
RARE = 0.01


def together(settings: Arr) -> tuple[Arr, NDArray[np.intp]]:
    """Different settings in the order they come, and which one each row has."""
    if settings.shape[1] == 0:
        return settings[:1], np.zeros(len(settings), dtype=np.intp)
    _, first, inverse = np.unique(settings, axis=0, return_index=True, return_inverse=True)
    order = np.argsort(first)
    rank = np.empty_like(order)
    rank[order] = np.arange(len(order))
    return settings[np.sort(first)], rank[inverse.reshape(-1)]


def judge(settings: Arr, test: Arr, calc: Arr, names: list[str], sd: float | None = None,
          limit_pct: float | None = None, fitted: int = 0) -> dict[str, Any]:  # fmt: skip
    """``sd``: standard deviation of one measurement, when it is known. ``fitted``: values taken
    from these same results."""
    from scipy import stats

    n = len(test)
    err = calc - test
    places, which = together(settings)
    m = len(places)
    count = np.bincount(which, minlength=m).astype(float)
    mean_test = np.bincount(which, test, m) / count
    mean_calc = np.bincount(which, calc, m) / count
    diff = mean_calc - mean_test
    span = float(test.max() - test.min())
    size = float(np.abs(test).max())
    relative = bool(size > 0 and np.abs(mean_test).min() > 0.02 * size and
                    (np.sign(mean_test) == np.sign(mean_test[0])).all())  # fmt: skip
    base = np.abs(mean_test) if relative else np.full(m, span or size or 1.0)
    pct = 100 * diff / base
    worst = int(np.argmax(np.abs(err)))
    rmse = float(np.sqrt(np.mean(err**2)))
    out: dict[str, Any] = {
        "rows": n, "settings": m, "mean": float(diff.mean()), "rmse": rmse,
        "mean_pct": float(pct.mean()), "rms_pct": float(np.sqrt(np.mean(pct**2))),
        "of": "value" if relative else "range",
        "worst": {"index": worst, "difference": float(err[worst]),
                  "pct": float(100 * err[worst] / (abs(test[worst]) if relative else base[0]))},
        "fitted": fitted,
    }  # fmt: skip
    if m > 2:
        half = float(stats.t.ppf(0.5 + SURE / 2, m - 1) * diff.std(ddof=1) / math.sqrt(m))
        out["mean_range"] = [out["mean"] - half, out["mean"] + half]
    # scatter of the test: given, or from settings measured more than once
    spare = n - m
    inside = float(np.sum((test - mean_test[which]) ** 2))
    repeat = math.sqrt(inside / spare) if spare > 0 else None
    out["repeat_sd"], out["repeats"] = repeat, spare
    if sd and repeat and stats.chi2.sf(inside / sd**2, spare) < RARE:
        # the repeated rows scatter more than that: the given value cannot be right
        out["sd_refuted"], sd = sd, None
    out["sd"] = sd if sd else repeat
    free = m - fitted
    out["chance"], out["verdict"] = None, "unknown"
    if free > 0 and sd:
        out["chance"] = float(stats.chi2.sf(np.sum(count * diff**2) / sd**2, free))
    elif free > 0 and repeat:
        lack = float(np.sum(count * diff**2)) / free
        out["chance"] = float(stats.f.sf(lack / repeat**2, free, spare))
    if out["chance"] is not None:
        out["verdict"] = "agrees" if out["chance"] >= 1 - SURE else "differs"
        if out["verdict"] == "agrees" and not sd and repeat:
            # few repeats can never contradict a model; that is no agreement yet. It counts only
            # if the difference would also pass with this scatter taken as known.
            as_known = float(stats.chi2.sf(lack * free / repeat**2, free))
            if as_known < 1 - SURE:
                out["verdict"], out["few_repeats"] = "unknown", True
    if rmse <= 1e-7 * size and out["verdict"] == "unknown":
        out["verdict"], out["same"] = "agrees", True  # nothing between them to explain
    out["pattern"] = _pattern(places, diff, names, fitted, rmse, size) or _offset(
        diff, fitted, rmse, size, sd
    )
    shifted = out["pattern"] is not None and out["pattern"]["kind"] == "offset"
    if out["pattern"] is not None and (out["verdict"] == "unknown" or shifted):
        out["verdict"] = "pattern"
    if limit_pct is not None:
        ok = np.abs(pct) <= limit_pct
        out["limit"] = {"pct": limit_pct, "within": int(ok.sum()), "of": m, "ok": bool(ok.all())}
    out["odd"] = _odd(err, size)
    out["points"] = {"which": which.tolist(), "pct": pct.tolist()}
    return out


def _pattern(places: Arr, diff: Arr, names: list[str], fitted: int, rmse: float,
             size: float) -> dict[str, Any] | None:  # fmt: skip
    """Does the difference grow with a factor, or run in waves instead of jumping about?"""
    from scipy import stats

    m = len(diff)
    if m < 6 + fitted or rmse <= 1e-9 * size:
        return None
    best: dict[str, Any] | None = None
    tried = max(1, places.shape[1])
    for j in range(places.shape[1]):
        x = places[:, j]
        if len(np.unique(x)) < 4:
            continue
        got = stats.spearmanr(x, diff)
        r, p = float(got.statistic), float(got.pvalue)
        if p * tried < RARE and (best is None or abs(r) > abs(best["r"])):
            best = {"kind": "grows" if r > 0 else "falls", "factor": names[j], "r": r}
    if best is None and places.shape[1]:
        # along the factor with the most settings: do neighbours have the same sign?
        j = int(np.argmax([len(np.unique(places[:, k])) for k in range(places.shape[1])]))
        x = places[:, j]
        if m >= 10 and len(np.unique(x)) == m:
            e = diff[np.argsort(x)]
            e = e - np.median(e)
            r = float(np.sum(e[1:] * e[:-1]) / np.sum(e**2)) if np.any(e) else 0.0
            if r * math.sqrt(m) > stats.norm.isf(RARE / 2) * (1 + fitted / m):
                best = {"kind": "waves", "factor": names[j], "r": r}
    return best


def _offset(
    diff: Arr, fitted: int, rmse: float, size: float, sd: float | None
) -> dict[str, Any] | None:
    """Is the model too high or too low on the whole (zero point, calibration)? A known scatter
    decides by the mean. Else a t test, from eight settings on together with a sign test: both must
    agree, so neither one odd row nor lopsided scatter passes for a shift."""
    from scipy import stats

    m = len(diff)
    if fitted or m < 4 or abs(float(diff.mean())) <= max(1e-9 * size, 1e-6 * rmse):
        return None
    if float(diff.std()) <= 1e-9 * abs(float(diff.mean())):
        p = 0.0
    else:
        p = float(stats.ttest_1samp(diff, 0.0).pvalue)
        if m >= 8:
            above = int((diff > 0).sum())
            signs = float(stats.binomtest(above, int((diff != 0).sum()) or 1).pvalue)
            odd = abs(diff - np.median(diff)) > 5 * 1.4826 * np.median(abs(diff - np.median(diff)))
            if odd.sum() == 1:  # one row far out hides a shift from the t test
                p = min(p, float(stats.ttest_1samp(diff[~odd], 0.0).pvalue))
            p = max(p, signs)
    if sd:
        p = 2 * float(stats.norm.sf(abs(diff.mean()) * math.sqrt(m) / sd))
    return {"kind": "offset", "factor": "", "r": float(np.median(diff))} if p < RARE else None


def _odd(err: Arr, size: float) -> list[int]:
    """Rows far outside what the others do (five robust standard deviations), at most five."""
    if len(err) < 8:
        return []
    middle = np.median(err)
    s = 1.4826 * float(np.median(np.abs(err - middle)))
    if s <= 1e-9 * size:
        return []
    far = np.abs(err - middle) / s
    rows = [int(i) for i in np.argsort(-far) if far[i] > 5]
    return rows if len(rows) <= max(1, len(err) // 10) and len(rows) <= 5 else []


@dataclass(frozen=True)
class Unknown:
    name: str
    low: float
    high: float
    start: float

    @property
    def log(self) -> bool:
        return self.low * self.high > 0 and max(self.low / self.high, self.high / self.low) > 20

    def at(self, u: float) -> float:
        u = min(1.0, max(0.0, u))
        if self.log:
            sign = math.copysign(1.0, self.low)
            a, b = math.log(abs(self.low)), math.log(abs(self.high))
            return sign * math.exp(a + (b - a) * u)
        return self.low + (self.high - self.low) * u

    def share(self, x: float) -> float:
        x = min(self.high, max(self.low, x))
        if self.log:
            a, b = math.log(abs(self.low)), math.log(abs(self.high))
            return (math.log(abs(x)) - a) / (b - a)
        return (x - self.low) / (self.high - self.low)

    def slope(self, u: float) -> float:
        """Change of the value with ``u``."""
        if self.log:
            return self.at(u) * (math.log(abs(self.high)) - math.log(abs(self.low)))
        return self.high - self.low


def spans(name: str, now: float | None, low: float | None, high: float | None) -> Unknown:
    """The range to search: as given, or a hundredfold to both sides of today's value."""
    if low is None or high is None:
        if not now:
            raise ValueError(f"give low and high for {name}: it has no value to start from")
        a, b = sorted((now / 100, now * 100))
        low, high = a if low is None else low, b if high is None else high
    if not low < high:
        raise ValueError(f"{name}: low must be below high")
    if now is None or not low <= now <= high:
        now = math.copysign(math.sqrt(low * high), low) if low * high > 0 else (low + high) / 2
    return Unknown(name, low, high, now)


def fit(calc: Callable[[dict[str, float]], Arr], test: Arr, asked: list[Unknown],
        step: float = 1e-4, look: int = 12, seed: int = 1) -> dict[str, Any]:  # fmt: skip
    """Values that bring ``calc`` closest to ``test``. ``look``: settings tried before the
    search starts, so that it does not begin in the wrong valley."""
    from scipy import optimize, stats
    from scipy.stats import qmc

    n, k = len(test), len(asked)
    if n <= k:
        raise ValueError(f"{k} values cannot be found from {n} results: more rows are needed")
    runs, last = 0, ""

    def at(u: Arr) -> dict[str, float]:
        return {a.name: a.at(float(x)) for a, x in zip(asked, u, strict=True)}

    size = float(np.abs(test).max()) or 1.0

    def miss(u: Arr) -> Arr:
        nonlocal runs, last
        runs += 1
        try:
            r: Arr = np.asarray(calc(at(u)), dtype=float)
        except (ArithmeticError, ValueError) as exc:
            last = str(exc)
            r = np.full(n, np.nan)
        # where the model gives nothing it is as wrong as can be, but never infinite
        return np.clip(np.where(np.isfinite(r), r / size, 1e3) - test / size, -1e6, 1e6)

    begin = np.array([a.share(a.start) for a in asked])
    tries = [begin, *(0.02 + 0.96 * qmc.LatinHypercube(k, seed=seed).random(look))]
    seen = sorted(((float(np.sum(miss(u) ** 2)), i) for i, u in enumerate(tries)))
    if seen[0][0] >= 1e5 * n:
        raise ValueError(f"the model gives no value anywhere in the ranges: {last}" if last
                         else "the model gives no value anywhere in the ranges")  # fmt: skip
    best: Any = None
    # from the start given and from the best of the others
    for i in dict.fromkeys([0 if seen[0][1] == 0 else seen[0][1], 0]):
        if best is not None and float(np.sum(miss(tries[i]) ** 2)) >= 1e5 * n:
            continue
        got = optimize.least_squares(miss, np.clip(tries[i], 1e-6, 1 - 1e-6), bounds=(0, 1),
                                     jac="3-point", diff_step=step, max_nfev=60, xtol=1e-12,
                                     ftol=1e-12, gtol=1e-12)  # fmt: skip
        if best is None or got.cost < best.cost * (1 - 1e-9):
            best = got
    u, free = best.x, n - k
    slopes = np.array([a.slope(float(x)) for a, x in zip(asked, u, strict=True)])
    s = math.sqrt(2 * best.cost / free) * size
    _, values, right = np.linalg.svd(best.jac, full_matrices=False)
    weak = values < 1e-6 * values[0] if values[0] > 0 else np.ones(k, dtype=bool)
    cov = (right.T / np.where(weak, np.inf, values) ** 2) @ right * (s / size) ** 2
    t = float(stats.t.ppf(0.5 + SURE / 2, free))
    loose = np.sum(right[weak] ** 2, axis=0) > 0.05 if weak.any() else np.zeros(k, dtype=bool)
    rows = []
    for i, a in enumerate(asked):
        x = a.at(float(u[i]))
        se = float(math.sqrt(max(cov[i, i], 0)) * abs(slopes[i]))
        edge = "low" if u[i] < 1e-4 else "high" if u[i] > 1 - 1e-4 else ""
        open_ = bool(loose[i]) and not edge  # at an end the best value lies further out
        rows.append({
            "name": a.name, "value": x, "start": a.start, "low": a.low, "high": a.high,
            "se": None if open_ or edge else se, "edge": edge, "free": open_,
            "range": None if open_ or edge else [x - t * se, x + t * se],
        })  # fmt: skip
    d = np.sqrt(np.clip(np.diag(cov), 0, None))
    tied = [
        {"a": asked[i].name, "b": asked[j].name, "r": float(cov[i, j] / (d[i] * d[j]))}
        for i in range(k) for j in range(i)
        if d[i] > 0 and d[j] > 0 and abs(cov[i, j]) > 0.98 * d[i] * d[j]
    ]  # fmt: skip
    return {"rows": rows, "sd": s, "free": free, "runs": runs, "tied": tied,
            "settled": bool(best.status > 0)}  # fmt: skip


_REGISTRY: list[Any] = []


_ONE = r"[A-Za-zµΩ]{1,24}(?:\*\*-?[1-4])?"
_MANY = rf"{_ONE}(?:[*/]{_ONE}){{0,7}}"
#: names, each with one small whole power, and one bracket: pint works out whatever else is
#: written, and "m**9**9**9" would keep it busy for ever
_UNIT = re.compile(rf"(?:1/)?(?:{_MANY}|\({_MANY}\))(?:[*/]\({_MANY}\))?")


def units(text: str) -> Any:
    """A unit known to pint, or None (also when pint is not installed)."""
    if len(text) > 64 or not _UNIT.fullmatch(text):
        return None
    try:
        import pint
    except ImportError:
        return None
    if not _REGISTRY:
        _REGISTRY.append(pint.UnitRegistry())
    try:
        return _REGISTRY[0].Unit(text)
    except Exception:  # pint raises many kinds for a text that is no unit
        return None
