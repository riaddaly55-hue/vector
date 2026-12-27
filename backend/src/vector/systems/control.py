"""Control loops: a PID controller for a plant, its margins, its behaviour in time with sampling,
limits and dead time, linear state feedback, and the controller as C code.

The plant is ``num(s)/den(s)·exp(−dead·s)``. Design is done in the frequency domain with the exact
dead time; the course in time uses the exact discretisation of the plant (zero-order hold)."""

from __future__ import annotations

import math
from collections import deque
from dataclasses import dataclass
from typing import Any

import numpy as np
from numpy.typing import NDArray
from scipy.linalg import expm, solve_continuous_are
from scipy.signal import tf2ss

from vector.kernel import budget

type Arr = NDArray[np.float64]
type Wave = NDArray[np.complex128]


@dataclass(frozen=True)
class Plant:
    num: tuple[float, ...]
    den: tuple[float, ...]
    dead_s: float = 0.0

    def __post_init__(self) -> None:
        if not self.num or not self.den or self.den[0] == 0 or not any(self.num):
            raise ValueError("the plant needs a numerator and a denominator that are not zero")
        if len(np.trim_zeros(np.array(self.num), "f")) >= len(self.den):
            raise ValueError(
                "the plant must answer later than its input: the denominator needs a "
                "higher power of s than the numerator"
            )
        if self.dead_s < 0:
            raise ValueError("the dead time cannot be negative")

    def at(self, w: Arr) -> Wave:
        s = 1j * np.asarray(w)
        return np.asarray(
            np.polyval(self.num, s) / np.polyval(self.den, s) * np.exp(-s * self.dead_s)
        )


@dataclass(frozen=True)
class Pid:
    """``kp + ki/s + kd·s/(filter_s·s + 1)``"""

    kp: float
    ki: float = 0.0
    kd: float = 0.0
    filter_s: float = 0.0

    def __post_init__(self) -> None:
        if self.kd and not self.filter_s > 0:
            raise ValueError("the derivative needs a filter time")

    def at(self, w: Arr) -> Wave:
        s = 1j * np.asarray(w)
        return np.asarray(self.kp + self.ki / s + self.kd * s / (self.filter_s * s + 1))


def grid(p: Plant, extra: float = 1.0) -> Arr:
    """Frequencies wide enough for every corner of the plant, dense near its resonances."""
    roots = np.concatenate([np.roots(p.den), np.roots(np.trim_zeros(np.array(p.num), "f"))])
    corners = [abs(r) for r in roots if abs(r) > 1e-9]
    corners += [extra] + ([1 / p.dead_s] if p.dead_s else [])
    lo, hi = min(corners) / 1e4, max(corners) * 1e4
    w = [np.geomspace(lo, hi, 6000)]
    for r in roots:
        if abs(r.imag) > 1e-9:  # a sharp resonance falls between the points of an even grid
            half = max(abs(r.real), 1e-7 * abs(r))
            w.append(abs(r.imag) + half * np.sinh(np.linspace(-9, 9, 401)))
    x = np.unique(np.concatenate(w))
    return np.asarray(x[(x >= lo) & (x <= hi)])


def _loop(p: Plant, c: Pid, held_s: float) -> Plant:
    """Sampling and holding costs half a sample of time, the calculation up to another one."""
    return Plant(p.num, p.den, p.dead_s + held_s)


def design(
    p: Plant,
    crossover_hz: float,
    phase_margin_deg: float = 60.0,
    kind: str = "auto",
    sample_s: float = 0.0,
    integral: float = 0.1,
) -> tuple[Pid, dict[str, Any]]:
    """Gains that give the wanted crossover and phase margin exactly. ``integral`` is the corner of
    the integral part as a share of the crossover."""
    w = 2 * math.pi * crossover_hz
    if sample_s and w * sample_s > 1.0:
        raise ValueError(
            f"the controller is too slow: with {1 / sample_s:.4g} readings per second "
            f"the crossover can be at most {1 / (2 * math.pi * sample_s):.3g} Hz"
        )
    g = complex(_loop(p, Pid(1), 1.5 * sample_s).at(np.array([w]))[0])
    if g == 0:
        raise ValueError("the plant does not answer at this frequency")
    # the controller must turn the plant to −180° + margin with gain one
    need = np.exp(1j * (-math.pi + math.radians(phase_margin_deg))) / g
    lead = math.degrees(math.atan2(need.imag, need.real))
    ti_part = integral if kind != "p" else 0.0
    kp = need.real
    if kp <= 0:
        raise ValueError(_out_of_reach(kind, lead))
    kd_w = need.imag + ti_part * kp  # imaginary part: kd·w − ki/w
    if kind == "auto":
        kind = "pid" if kd_w >= 0 else "pi"
    if kind == "p":
        return Pid(abs(need)), {"lead_deg": lead, "exact": abs(lead) < 1}
    if kind == "pi":
        # without a derivative part the phase is given by the integral corner alone
        ratio = -need.imag / kp
        if not 0 < ratio <= 1:
            raise ValueError(_out_of_reach(kind, lead))
        return Pid(float(kp), float(kp * ratio * w)), {"lead_deg": lead, "exact": True}
    if kd_w < 0:
        raise ValueError(
            f"no derivative part is needed here (the plant leads by {-lead:.0f}° "
            "too much): use kind 'pi'"
        )
    # the filter of the derivative at ten times the crossover; solve with the filter in place
    tf = 0.1 / w
    d = 1j * w / (1j * w * tf + 1)
    # need = kp + ki/(jw) + kd·d with ki = ti·w·kp
    a = np.array([[1.0, d.real], [-ti_part, d.imag]])
    kp, kd = np.linalg.solve(a, [need.real, need.imag])
    if kp <= 0 or kd < 0:
        raise ValueError(_out_of_reach(kind, lead))
    return Pid(float(kp), float(ti_part * w * kp), float(kd), tf), {"lead_deg": lead, "exact": True}


def _out_of_reach(kind: str, lead: float) -> str:
    return (
        f"a {kind.upper()} controller cannot turn the phase by {lead:+.0f}° at this frequency: "
        "take a lower crossover, a smaller phase margin"
        + (" or a derivative part" if kind in ("p", "pi") and lead > 0 else "")
    )


def _fine(q: Plant, c: Pid, plus: float, low: bool = False) -> tuple[Arr, Wave]:
    """Frequencies and ``plus + L`` there, dense where the angle turns fast."""
    w = grid(q, c.ki / c.kp if c.ki and c.kp else 1.0)
    if c.kd:  # above the corner of the filter
        w = np.unique(np.concatenate([w, np.geomspace(w[0], max(w[-1], 1e3 / c.filter_s), 6000)]))
    while abs(q.at(w[-1:])[0] * c.at(w[-1:])[0]) > 0.05 and w[-1] < 1e15:
        w = np.append(w, w[-1] * np.geomspace(1, 10, 101)[1:])
    if low:
        w = np.concatenate([np.geomspace(w[0] * 1e-4, w[0], 200)[:-1], w])
    while True:  # a loop close to its limit turns within a hair's breadth
        budget.check()
        f = plus + q.at(w) * c.at(w)
        gaps = np.flatnonzero(np.abs(np.diff(np.unwrap(np.angle(f)))) > 0.4)
        if not len(gaps) or len(w) > 60_000:
            return w, f
        w = np.unique(np.concatenate([w, np.sqrt(w[gaps] * w[gaps + 1])]))


def margins(p: Plant, c: Pid, held_s: float = 0.0) -> dict[str, float | None]:
    """Gain, phase and time margin and the greatest sensitivity of the loop."""
    q = _loop(p, c, held_s)
    w, loop = _fine(q, c, 0.0)
    mag, ang = np.abs(loop), np.unwrap(np.angle(loop))
    # unwrap the phase from its known value at low frequency
    out: dict[str, float | None] = {}
    lg = np.log(mag)
    pm, wc = None, None
    for i in np.flatnonzero(np.diff(np.sign(lg))):
        t = -lg[i] / (lg[i + 1] - lg[i])
        a = ang[i] + t * (ang[i + 1] - ang[i])
        m = math.degrees((a + math.pi + math.pi) % (2 * math.pi) - math.pi)
        x = math.exp(math.log(w[i]) + t * math.log(w[i + 1] / w[i]))
        if pm is None or abs(m) < abs(pm):
            pm, wc = m, x
    out["phase_margin_deg"], out["crossover_hz"] = pm, None if wc is None else wc / (2 * math.pi)
    out["delay_margin_s"] = None if pm is None or wc is None or pm <= 0 else math.radians(pm) / wc
    up, down = None, None
    turn = (ang + math.pi) / (2 * math.pi)
    for i in np.flatnonzero(np.diff(np.floor(turn))):
        if abs(turn[i + 1] - turn[i]) > 0.5:
            continue
        edge = max(math.floor(turn[i]), math.floor(turn[i + 1]))
        t = (edge - turn[i]) / (turn[i + 1] - turn[i])
        g = math.exp(-(lg[i] + t * (lg[i + 1] - lg[i])))
        if g >= 1:
            up = g if up is None else min(up, g)
        else:
            down = g if down is None else max(down, g)
    out["gain_margin"], out["gain_margin_down"] = up, down
    out["gain_margin_db"] = None if up is None else 20 * math.log10(up)
    out["sensitivity_peak"] = float(np.max(1 / np.abs(1 + loop)))
    return out


def stable(p: Plant, c: Pid, held_s: float = 0.0) -> bool:
    """Nyquist: turns of 1 + L around zero against the unstable poles of the open loop. Exact dead
    time, no approximation of it."""
    poles = np.roots(p.den)
    right = int((poles.real > 1e-9 * (1 + abs(poles))).sum())
    on = int((np.abs(poles.real) <= 1e-9 * (1 + abs(poles))).sum()) + (1 if c.ki else 0)
    q = _loop(p, c, held_s)
    f = _fine(q, c, 1.0, bool(c.ki or on))[1]
    ang = np.unwrap(np.angle(f))
    # half the contour, from low to high frequency; a pole on the axis is passed on its right
    turned = float((ang[-1] - ang[0]) / math.pi)
    # the closed loop has Z = P − (turns); poles on the axis add a quarter turn each at w → 0
    z = right + on / 2 - turned
    return abs(z) < 0.25


def discrete(p: Plant, ts: float) -> tuple[Arr, Arr, Arr]:
    a, b, c, _ = tf2ss(np.trim_zeros(np.array(p.num, float), "f"), np.array(p.den, float))
    n = len(a)
    big = np.zeros((n + 1, n + 1))
    big[:n, :n], big[:n, n:] = a * ts, b * ts
    e = expm(big)
    return e[:n, :n], e[:n, n], c[0]


def course(
    p: Plant,
    c: Pid,
    sample_s: float,
    end_s: float,
    *,
    target: float = 1.0,
    limit: float | None = None,
    push: float = 0.0,
    delay_samples: int = 1,
) -> dict[str, Any]:
    """Step of the target, then a constant push at the plant input from half time on. The
    controller is the one of ``code``: sampled, limited, without wind-up."""
    if not 0 < sample_s < end_s:
        raise ValueError("the sampling time must be shorter than the course")
    n = math.ceil(end_s / sample_s)
    if n > 40_000:
        raise ValueError("too many samples: take a shorter course")
    sub = max(1, min(20, 400 // n + 1))
    dt = sample_s / sub
    ad, bd, cd = discrete(p, dt)
    late = math.ceil(p.dead_s / dt - 1e-9)
    if late > 200_000:
        raise ValueError("the dead time is too long for this sampling: take fewer readings")
    x = np.zeros(len(ad))
    t, y, u = [0.0], [0.0], [0.0]
    ctrl = Digital(c, sample_s, limit)
    held = 0.0
    line = deque([0.0] * (late + delay_samples * sub))
    for k in range(n):
        budget.check()
        held = ctrl.step(target, float(cd @ x))
        for j in range(sub):
            line.append(held)
            v = line.popleft()
            now = (k + (j + 1) / sub) * sample_s
            x = ad @ x + bd * (v + (push if now > end_s / 2 else 0.0))
            t.append(now)
            y.append(float(cd @ x))
            u.append(held)
        if not np.isfinite(x).all() or abs(y[-1]) > 1e6 * max(abs(target), 1e-9):
            return {"t": t, "y": y, "u": u, "runs_away": True}
    return {"t": t, "y": y, "u": u, "runs_away": False}


class Digital:
    """The sampled controller, step by step the same as the C code."""

    def __init__(self, c: Pid, ts: float, limit: float | None = None) -> None:
        self.ts, self.limit = ts, limit if limit is not None else math.inf
        self.kp, self.ki_t = c.kp, c.ki * ts
        self.a = c.filter_s / (c.filter_s + ts)
        self.b = c.kd / (c.filter_s + ts)
        self.i = self.d = self.last = 0.0
        self.first = True

    def step(self, target: float, y: float) -> float:
        e = target - y
        if self.first:
            self.last, self.first = y, False
        # the derivative looks at the reading only: a jump of the target gives no kick
        self.d = self.a * self.d - self.b * (y - self.last)
        self.last = y
        new = self.i + self.ki_t * e
        u = self.kp * e + new + self.d
        out = min(max(u, -self.limit), self.limit)
        if out == u or (u > out) != (e > 0):  # at the limit the integral only goes back
            self.i = new
        return out


def facts(run: dict[str, Any], target: float, half: bool) -> dict[str, float | None]:
    """Rise, overshoot, settling (2 %) and error of a step, and the answer to the push."""
    t, y = np.array(run["t"]), np.array(run["y"])
    cut = len(t) // 2 if half else len(t)
    a, b = y[:cut] / target, t[:cut]
    if run["runs_away"]:
        return {"overshoot": None, "rise_s": None, "settling_s": None, "error": None}
    out: dict[str, float | None] = {"overshoot": max(0.0, float(a.max() - 1))}
    lo, hi = np.flatnonzero(a >= 0.1), np.flatnonzero(a >= 0.9)
    out["rise_s"] = float(b[hi[0]] - b[lo[0]]) if len(hi) else None
    away = np.flatnonzero(np.abs(a - 1) > 0.02)
    out["settling_s"] = (
        0.0 if not len(away) else float(b[away[-1] + 1]) if away[-1] + 1 < len(b) else None
    )
    out["error"] = float(1 - a[-1])
    if half:
        out["push_deviation"] = float(np.abs(y[cut:] - y[cut - 1]).max())
    return out


def lqr(a: Arr, b: Arr, q: Arr, r: Arr) -> dict[str, Any]:
    """State feedback ``u = −K·x`` that keeps ∫(xᵀQx + uᵀRu) dt smallest."""
    n = len(a)
    if a.shape != (n, n) or b.shape[0] != n or q.shape != (n, n) or r.shape != (b.shape[1],) * 2:
        raise ValueError("the sizes of A, B, Q and R do not fit together")
    if np.linalg.eigvalsh((q + q.T) / 2).min() < -1e-12 or np.linalg.eigvalsh(r).min() <= 0:
        raise ValueError("Q must not be negative and R must be positive")
    reach = np.hstack([np.linalg.matrix_power(a, i) @ b for i in range(n)])
    rank = int(np.linalg.matrix_rank(reach / (np.linalg.norm(reach, axis=0) + 1e-300)))
    try:
        x = solve_continuous_are(a, b, q, r)
    except np.linalg.LinAlgError as exc:
        raise ValueError(
            f"no stable state feedback exists: the input reaches {rank} of {n} states"
        ) from exc
    k = np.linalg.solve(r, b.T @ x)
    poles = np.linalg.eigvals(a - b @ k)
    left = a.T @ x + x @ a - x @ b @ k + q
    return {
        "k": k.tolist(),
        "poles": [[float(z.real), float(z.imag)] for z in poles],
        "cost": x.tolist(),
        # a pole on the border comes out as ±1e-17
        "stable": bool(poles.real.max() < -1e-9 * (np.abs(poles).max() + 1e-300)),
        "reachable": rank,
        "states": n,
        "residual": float(np.abs(left).max() / (np.abs(q).max() + 1e-300)),
    }


def free(a: Arr, b: Arr, k: Arr, x0: Arr, end_s: float, points: int = 300) -> dict[str, Any]:
    """States and inputs from a start position under the feedback."""
    step = expm((a - b @ k) * end_s / (points - 1))
    x, rows, puts = np.array(x0, float), [], []
    for _ in range(points):
        rows.append(x.tolist())
        puts.append((-(k @ x)).tolist())
        x = step @ x
    return {"t": np.linspace(0, end_s, points).tolist(), "x": rows, "u": puts}


def code(c: Pid, ts: float, limit: float | None) -> str:
    """The controller as C, single precision, for any microcontroller."""
    a, b = c.filter_s / (c.filter_s + ts), c.kd / (c.filter_s + ts)
    top = (
        "1.0e30f"
        if limit is None
        else f"{limit:.9g}f"
        if "." in f"{limit:.9g}"
        else f"{limit:.9g}.0f"
    )

    def f(x: float) -> str:
        s = f"{x:.9g}"
        return s + ("f" if "." in s or "e" in s else ".0f")

    return f"""/* PID controller made by VECTOR. Call pid_step every {ts * 1000:g} ms.
   Not tested on hardware: try it first with a low limit and an emergency stop within reach. */
#include <stdbool.h>

#define PID_KP    {f(c.kp)}
#define PID_KI_T  {f(c.ki * ts)}   /* integral gain times sampling time */
#define PID_D_A   {f(a)}   /* filter of the derivative */
#define PID_D_B   {f(b)}
#define PID_LIMIT {top}

typedef struct {{ float i, d, last; bool started; }} pid_state;

float pid_step(pid_state *s, float target, float reading)
{{
    float e = target - reading;
    if (!s->started) {{ s->last = reading; s->started = true; }}
    s->d = PID_D_A * s->d - PID_D_B * (reading - s->last);
    s->last = reading;
    float i = s->i + PID_KI_T * e;
    float u = PID_KP * e + i + s->d;
    float out = u > PID_LIMIT ? PID_LIMIT : (u < -PID_LIMIT ? -PID_LIMIT : u);
    if (out == u || ((u > out) != (e > 0.0f))) s->i = i;
    return out;
}}
"""
