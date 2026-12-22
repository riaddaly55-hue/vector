"""Multibody motion with MuJoCo (Directive #4 capability 6), run in the forge worker.

``multibody.run`` takes a ``vector.forge.multibody.MultibodySpec``. The model is always built by
``build_mjcf`` from a validated spec; no MJCF comes from a request.

Each result carries checks. ``verified`` is true only when every check passes:

* pendulum: the measured period against the exact elliptic-integral period (every amplitude)
  and, for amplitudes up to 5°, against the small-angle period 2π√(L/g);
* double pendulum: the drift of the total energy (MuJoCo's and our own closed-form energy)
  without damping, and the agreement over a short horizon with an independent SciPy (DOP853)
  integration of the Lagrangian equations. The motion is chaotic: the separation of two starts
  1e-9 rad apart is reported (with a finite-time Lyapunov estimate), not a long-horizon match;
* slider-crank: the piston position and velocity at the simulated crank angle against the
  closed-form kinematics x = r cos θ + √(l² − r² sin² θ);
* arm statics: MuJoCo's gravity holding torques of the robot-arm template (masses, centres of
  mass and inertia from the CAD engine) against hand statics τ = Σ m g x, and the model mass
  against the CAD mass;
* a model or assembly simulation: finite results, and the energy drift when the model is
  conservative (no actuators, damping, friction, contacts or loop closures). Without a
  reference the evidence is numerical only, and the result says so.
"""

from __future__ import annotations

import itertools
import math
import time
from collections.abc import Callable
from typing import Any

from vector.forge.catalog import JobContext, Operation, OperationError
from vector.forge.multibody import (
    MAX_FRAMES,
    BenchmarkSpec,
    G,
    ModelSpec,
    MultibodySpec,
    SimSpec,
    assembly_model,
    build_mjcf,
    control_scale,
    controls_at,
    double_pendulum_energy,
    double_pendulum_model,
    double_pendulum_rhs,
    pendulum_model,
    pendulum_period_exact,
    pendulum_period_small,
    slider_crank_model,
    slider_crank_v,
    slider_crank_x,
)

_DEG = math.pi / 180.0


def _check(name: str, ok: bool, detail: str) -> dict[str, Any]:
    return {"name": name, "status": "passed" if ok else "failed", "detail": detail}


def _ref(
    quantity: str, expected: float, computed: float, tol_pct: float, source: str
) -> dict[str, Any]:
    diff = (computed - expected) / expected * 100 if expected else 0.0
    return {
        "quantity": quantity,
        "expected": expected,
        "computed": computed,
        "difference_pct": diff,
        "tolerance_pct": tol_pct,
        "source": source,
    }


# ---- compile, state, display ----------------------------------------------------------------


class Sim:
    """A compiled model with name lookups in request units."""

    def __init__(self, spec: ModelSpec) -> None:
        import mujoco

        self.mj = mujoco
        self.spec = spec
        xml = build_mjcf(spec)
        try:
            self.m = mujoco.MjModel.from_xml_string(xml)
        except ValueError as exc:  # MuJoCo's compiler message (mass, inertia, ...)
            raise OperationError("invalid_model", f"MuJoCo rejected the model: {exc}") from exc
        self.d = mujoco.MjData(self.m)
        self.xml = xml
        self.joints = spec.joints()
        self.jid = {
            j.name: mujoco.mj_name2id(self.m, mujoco.mjtObj.mjOBJ_JOINT, j.name)
            for j in self.joints
        }
        self.scale = {j.name: (_DEG if j.type == "hinge" else 1.0) for j in self.joints}
        self.ctrl_scale = control_scale(spec)
        self.aid = {a.name: k for k, a in enumerate(spec.actuators)}
        self.reset()

    def reset(self) -> None:
        mj, m, d = self.mj, self.m, self.d
        mj.mj_resetData(m, d)
        for name, v in self.spec.initial.items():
            d.qpos[m.jnt_qposadr[self.jid[name]]] = v * self.scale[name]
        for name, v in self.spec.initial_velocity.items():
            d.qvel[m.jnt_dofadr[self.jid[name]]] = v * self.scale[name]
        # position servos without a schedule hold their joint's initial value
        for a in self.spec.actuators:
            if a.kind == "position":
                d.ctrl[self.aid[a.name]] = (
                    self.spec.initial.get(a.joint, 0.0) * self.ctrl_scale[a.name]
                )
        mj.mj_forward(m, d)

    def q(self, name: str) -> float:
        return float(self.d.qpos[self.m.jnt_qposadr[self.jid[name]]]) / self.scale[name]

    def qd(self, name: str) -> float:
        return float(self.d.qvel[self.m.jnt_dofadr[self.jid[name]]]) / self.scale[name]

    def set_ctrl(self, values: dict[str, float]) -> None:
        for n, v in values.items():
            if n in self.aid:
                self.d.ctrl[self.aid[n]] = v * self.ctrl_scale[n]

    def joint_force(self, name: str) -> float:
        """Generalized actuator force on a joint (N·m or N)."""
        return float(self.d.qfrc_actuator[self.m.jnt_dofadr[self.jid[name]]])

    def energy(self) -> float:
        return float(self.d.energy[0] + self.d.energy[1])

    def geoms(self) -> list[dict[str, Any]]:
        mj, m = self.mj, self.m
        types = {0: "plane", 2: "sphere", 3: "capsule", 5: "cylinder", 6: "box"}
        out = []
        for k in range(m.ngeom):
            out.append(
                {
                    "body": mj.mj_id2name(m, mj.mjtObj.mjOBJ_BODY, int(m.geom_bodyid[k])),
                    "type": types.get(int(m.geom_type[k]), "other"),
                    "size": [float(x) for x in m.geom_size[k]],
                }
            )
        return out

    def frame(self) -> list[float]:
        """World pose of every geom: x y z qw qx qy qz each (m)."""
        import numpy as np

        mj, m, d = self.mj, self.m, self.d
        out: list[float] = []
        q = np.zeros(4)
        for k in range(m.ngeom):
            mj.mju_mat2Quat(q, d.geom_xmat[k])
            out += [round(float(v), 6) for v in (*d.geom_xpos[k], *q)]
        return out


def _finite(values: list[float]) -> bool:
    return all(math.isfinite(v) for v in values)


# ---- generic simulation -------------------------------------------------------------------


def _conservative(spec: ModelSpec) -> bool:
    return (
        not spec.actuators
        and not spec.connects
        and not spec.contacts
        and all(j.damping == 0 and j.frictionloss == 0 and j.range is None for j in spec.joints())
    )


def simulate(spec: ModelSpec, sim_spec: SimSpec, budget_s: float = 1e9) -> dict[str, Any]:
    sim = Sim(spec)
    m, d = sim.m, sim.d
    dt = spec.timestep
    total = round(sim_spec.duration_s / dt)
    per_sample = max(1, round(1.0 / (sim_spec.sample_hz * dt)))
    n_samples = total // per_sample
    stride = max(1, math.ceil(n_samples / MAX_FRAMES))  # animation frames kept
    chunk = max(1, min(per_sample, math.ceil(0.005 / dt)))  # controls update at least at 200 Hz
    names = [j.name for j in sim.joints]
    series: dict[str, list[float]] = {"t": []}
    for n in names:
        series[f"q:{n}"] = []
        series[f"qd:{n}"] = []
        series[f"tau:{n}"] = []
    series["energy"] = []
    frames: list[list[float]] = []
    e0 = sim.energy()
    t0 = time.monotonic()
    done = 0
    stopped = None

    def record() -> None:
        series["t"].append(round(float(d.time), 6))
        for n in names:
            series[f"q:{n}"].append(sim.q(n))
            series[f"qd:{n}"].append(sim.qd(n))
            series[f"tau:{n}"].append(sim.joint_force(n))
        series["energy"].append(sim.energy())

    record()
    frames.append(sim.frame())
    sample = 0
    while done < total:
        if sim_spec.controls:
            sim.set_ctrl(controls_at(sim_spec, float(d.time)))
        k = min(chunk, total - done, per_sample - (done % per_sample))
        sim.mj.mj_step(m, d, nstep=k)
        done += k
        if done % per_sample == 0:
            sample += 1
            record()
            if sample % stride == 0:
                frames.append(sim.frame())
            if not _finite(series["energy"][-1:]):
                stopped = "the simulation diverged (non-finite state)"
                break
        if time.monotonic() - t0 > budget_s:
            stopped = f"stopped at t = {d.time:.3f} s: the time budget ran out"
            break
    checks = [
        _check(
            "finite",
            all(_finite(v) for v in series.values()) and stopped is None,
            stopped or f"{len(series['t'])} samples, every value finite",
        )
    ]
    drift = None
    if _conservative(spec):
        scale = max(abs(e0), _energy_scale(spec), 1e-12)
        drift = max(abs(e - e0) for e in series["energy"]) / scale
        checks.append(
            _check(
                "energy_conservation",
                drift <= 1e-4,
                f"conservative model (no actuators, damping, friction, limits, contacts or loop "
                f"closures): max |E − E0| / {scale:.4g} J = {drift:.3e} (≤ 1e-4)",
            )
        )
    final = {n: series[f"q:{n}"][-1] for n in names}
    return {
        "joints": [
            {"name": j.name, "type": j.type, "unit": "deg" if j.type == "hinge" else "m"}
            for j in sim.joints
        ],
        "final_q": final,
        "max_abs_tau": {n: max(abs(x) for x in series[f"tau:{n}"]) for n in names},
        "energy_drift_rel": drift,
        "samples": len(series["t"]),
        "duration_s": float(d.time),
        "checks": checks,
        "display": {
            "geoms": sim.geoms(),
            "frames": frames,
            "frame_dt": stride * per_sample * dt,
            "series": series,
        },
        "evidence": "numerical only (finite results"
        + (", energy conservation)" if drift is not None else ")")
        + "; no independent reference for a custom model",
        "mjcf_bytes": len(sim.xml),
    }


def _energy_scale(spec: ModelSpec) -> float:
    """m g h for the whole model, from the explicit inertials (a size for relative drift)."""
    g = math.sqrt(sum(c * c for c in spec.gravity))
    span = 0.0
    mass = 0.0
    for b in spec.bodies:
        if b.inertial:
            mass += b.inertial.mass
        span += math.sqrt(sum(c * c for c in b.pos))
        for gg in b.geoms:
            if gg.fromto:
                a, c = gg.fromto[:3], gg.fromto[3:]
                span += math.sqrt(sum((x - y) ** 2 for x, y in zip(a, c, strict=True)))
    return mass * g * max(span, 1e-3)


def statics(spec: ModelSpec, pose: dict[str, float]) -> dict[str, float]:
    """Gravity holding torque (N·m or N) of every joint at ``pose`` (spec values elsewhere)."""
    sim = Sim(spec)
    m, d = sim.m, sim.d
    for j in sim.joints:
        v = pose.get(j.name, spec.initial.get(j.name, 0.0))
        d.qpos[m.jnt_qposadr[sim.jid[j.name]]] = v * sim.scale[j.name]
    d.qvel[:] = 0
    sim.mj.mj_forward(m, d)
    return {j.name: float(d.qfrc_bias[m.jnt_dofadr[sim.jid[j.name]]]) for j in sim.joints}


# ---- benchmarks ---------------------------------------------------------------------------


def _crossings(ts: list[float], th: list[float], w: list[float]) -> list[float]:
    """Times of downward zero crossings of θ, by cubic Hermite interpolation of (θ, θ')."""
    out = []
    for k in range(1, len(ts)):
        a, b = th[k - 1], th[k]
        if a > 0 >= b:
            t0, h = ts[k - 1], ts[k] - ts[k - 1]
            m0, m1 = w[k - 1] * h, w[k] * h

            def p(s: float, a: float = a, b: float = b, m0: float = m0, m1: float = m1) -> float:
                s2, s3 = s * s, s * s * s
                return (
                    (2 * s3 - 3 * s2 + 1) * a
                    + (s3 - 2 * s2 + s) * m0
                    + (-2 * s3 + 3 * s2) * b
                    + (s3 - s2) * m1
                )

            lo, hi = 0.0, 1.0
            for _ in range(60):
                mid = (lo + hi) / 2
                if p(mid) > 0:
                    lo = mid
                else:
                    hi = mid
            out.append(t0 + h * (lo + hi) / 2)
    return out


def _pendulum(b: BenchmarkSpec) -> dict[str, Any]:
    length = b.length_m
    t_small = pendulum_period_small(length)
    runs, checks, refs = [], [], []
    display = None
    for amp in b.amplitudes_deg:
        t_exact = pendulum_period_exact(length, amp * _DEG)
        dt = t_exact / 20000  # 20 000 RK4 steps per period
        sim = Sim(ModelSpec.model_validate(pendulum_model(length, amp, dt)))
        m, d = sim.m, sim.d
        ts, th, w = [0.0], [sim.q("swing")], [sim.qd("swing")]
        frames, every = [sim.frame()], 200
        for k in range(1, 4 * 20000 + 50):
            sim.mj.mj_step(m, d)
            ts.append(float(d.time))
            th.append(sim.q("swing"))
            w.append(sim.qd("swing"))
            if k % every == 0 and display is None:
                frames.append(sim.frame())
        cross = _crossings(ts, th, w)
        periods = [y - x for x, y in itertools.pairwise(cross)]
        period = sum(periods) / len(periods) if periods else float("nan")
        ref_exact = _ref(
            f"period at {amp:g}° (s)",
            t_exact,
            period,
            0.01,
            "exact period 4√(L/g)·K(sin θ0/2), K by the arithmetic-geometric mean",
        )
        refs.append(ref_exact)
        checks.append(
            _check(
                f"period_exact_{amp:g}deg",
                abs(ref_exact["difference_pct"]) <= 0.01,
                f"{period:.9f} s vs {t_exact:.9f} s ({ref_exact['difference_pct']:+.1e} %, "
                f"≤ 0.01 %); {len(periods)} periods measured",
            )
        )
        small_dev = (period - t_small) / t_small * 100
        if amp <= 5.0:
            refs.append(
                _ref(
                    f"period at {amp:g}° vs 2π√(L/g) (s)",
                    t_small,
                    period,
                    0.1,
                    "small-angle period 2π√(L/g)",
                )
            )
            checks.append(
                _check(
                    f"period_small_angle_{amp:g}deg",
                    abs(small_dev) <= 0.1,
                    f"{period:.8f} s vs 2π√(L/g) = {t_small:.8f} s ({small_dev:+.4f} %, ≤ 0.1 %; "
                    f"the small-angle formula itself is {(t_exact / t_small - 1) * 100:.4f} % "
                    "short at this amplitude)",
                )
            )
        runs.append(
            {
                "amplitude_deg": amp,
                "period_s": period,
                "exact_period_s": t_exact,
                "small_angle_period_s": t_small,
                "small_angle_error_pct": small_dev,
                "periods_measured": len(periods),
                "timestep_s": dt,
            }
        )
        if display is None:
            display = {
                "geoms": sim.geoms(),
                "frames": frames,
                "frame_dt": every * dt,
                "series": {
                    "t": ts[::every],
                    "q:swing": th[::every],
                    "qd:swing": w[::every],
                },
            }
    return {
        "title": f"simple pendulum, L = {length:g} m",
        "runs": runs,
        "references": refs,
        "reference": refs[0],
        "checks": checks,
        "display": display,
        "method": "MuJoCo RK4, 20 000 steps per period, point mass on a massless rod; period "
        "from downward zero crossings (cubic Hermite interpolation), mean of the measured periods",
    }


def _double_pendulum(b: BenchmarkSpec) -> dict[str, Any]:
    import numpy as np
    from scipy.integrate import solve_ivp

    m1, m2 = b.masses_kg
    l1, l2 = b.lengths_m
    p1, p2 = b.angles_deg[0] * _DEG, b.angles_deg[1] * _DEG
    dt = 1e-4
    per = 10  # sample every 1 ms

    def run(perturb: float, keep_frames: bool) -> dict[str, Any]:
        sim = Sim(
            ModelSpec.model_validate(double_pendulum_model(m1, m2, l1, l2, p1 + perturb, p2, dt))
        )
        mm, d = sim.m, sim.d
        n = round(b.duration_s / dt) // per
        stride = max(1, math.ceil(n / MAX_FRAMES))
        out: dict[str, list[float]] = {"t": [], "p1": [], "p2": [], "e_mj": [], "e_ours": []}
        frames = []

        def rec() -> None:
            a1 = float(d.qpos[0])
            a2 = a1 + float(d.qpos[1])
            w1 = float(d.qvel[0])
            w2 = w1 + float(d.qvel[1])
            out["t"].append(float(d.time))
            out["p1"].append(a1)
            out["p2"].append(a2)
            out["e_mj"].append(sim.energy())
            out["e_ours"].append(double_pendulum_energy(m1, m2, l1, l2, a1, a2, w1, w2))

        rec()
        if keep_frames:
            frames.append(sim.frame())
        for k in range(1, n + 1):
            sim.mj.mj_step(mm, d, nstep=per)
            rec()
            if keep_frames and k % stride == 0:
                frames.append(sim.frame())
        return {"series": out, "frames": frames, "stride": stride, "geoms": sim.geoms()}

    base = run(0.0, True)
    near = run(b.perturbation_rad, False)
    s = base["series"]
    scale = (m1 + m2) * G * l1 + m2 * G * l2  # energy scale: the potential span / 2
    drift_mj = max(abs(e - s["e_mj"][0]) for e in s["e_mj"]) / scale
    drift_ours = max(abs(e - s["e_ours"][0]) for e in s["e_ours"]) / scale
    # independent integration of the Lagrangian equations over the short horizon
    t = np.asarray(s["t"])
    sel = t <= b.horizon_s + 1e-12
    sol = solve_ivp(
        double_pendulum_rhs(m1, m2, l1, l2),
        (0.0, float(t[sel][-1])),
        [p1, p2, 0.0, 0.0],
        method="DOP853",
        t_eval=t[sel],
        rtol=1e-12,
        atol=1e-12,
    )
    dev = float(
        max(
            np.max(np.abs(sol.y[0] - np.asarray(s["p1"])[sel])),
            np.max(np.abs(sol.y[1] - np.asarray(s["p2"])[sel])),
        )
    )
    # sensitivity to the initial conditions
    sep = np.hypot(
        np.asarray(near["series"]["p1"]) - np.asarray(s["p1"]),
        np.asarray(near["series"]["p2"]) - np.asarray(s["p2"]),
    )
    d0 = b.perturbation_rad
    window = (sep > 1e3 * d0) & (sep < 1e-2)
    lyap = None
    if int(window.sum()) > 50:
        slope = np.polyfit(t[window], np.log(sep[window]), 1)[0]
        lyap = float(slope)
    growth = float(np.max(sep) / d0)
    chaotic = growth > 1e6 and lyap is not None and lyap > 0
    # when the nearby start has separated by 0.1 rad, a long-horizon trajectory is no longer
    # predictable from the initial conditions
    lost = t[sep > 0.1]
    predictability = float(lost[0]) if lost.size else None
    tol_dev = 1e-4
    checks = [
        _check(
            "energy_conservation",
            max(drift_mj, drift_ours) <= 1e-6,
            f"no damping: max |E − E0| / {scale:.4g} J = {drift_mj:.3e} (MuJoCo energy) and "
            f"{drift_ours:.3e} (closed-form energy from the joint states) over "
            f"{b.duration_s:g} s (≤ 1e-6)",
        ),
        _check(
            "short_horizon_vs_scipy",
            dev <= tol_dev,
            f"max |φ_MuJoCo − φ_SciPy| = {dev:.3e} rad over the first {b.horizon_s:g} s "
            f"(≤ {tol_dev:g} rad); SciPy DOP853 on the Lagrangian equations, rtol = atol = 1e-12",
        ),
    ]
    stride = base["stride"]
    return {
        "title": f"double pendulum, m = {m1:g}/{m2:g} kg, l = {l1:g}/{l2:g} m, "
        f"φ0 = {b.angles_deg[0]:g}°/{b.angles_deg[1]:g}°",
        "energy_drift_rel": {"mujoco": drift_mj, "closed_form": drift_ours},
        "short_horizon_max_dev_rad": dev,
        "sensitivity": {
            "perturbation_rad": d0,
            "max_separation_rad": float(np.max(sep)),
            "growth_factor": growth,
            "lyapunov_estimate_per_s": lyap,
            "predictability_horizon_s": predictability,
            "regime": "chaotic" if chaotic else "regular (no exponential separation observed)",
            "note": "Chaotic motion: two starts 1e-9 rad apart separate exponentially, so only "
            "the short-horizon trajectory and the conserved energy are compared with "
            "references; a long-horizon trajectory is not a verifiable prediction."
            if chaotic
            else "No exponential separation was observed for these initial conditions.",
        },
        "reference": {
            "quantity": "max angle deviation from the SciPy solution (rad)",
            "expected": 0.0,
            "computed": dev,
            "difference_pct": None,
            "tolerance_pct": None,
            "tolerance_abs": tol_dev,
            "source": "independent Lagrangian integration (SciPy DOP853, rtol = atol = 1e-12)",
        },
        "checks": checks,
        "display": {
            "geoms": base["geoms"],
            "frames": base["frames"],
            "frame_dt": stride * per * dt,
            "series": {
                "t": s["t"][::stride],
                "q:shoulder": [x / _DEG for x in s["p1"][::stride]],
                "q:elbow_absolute": [x / _DEG for x in s["p2"][::stride]],
                "energy": s["e_mj"][::stride],
                "separation": [float(x) for x in sep[::stride]],
            },
        },
        "method": "MuJoCo RK4, timestep 1e-4 s, point masses on massless rods, no damping",
    }


def _slider_crank(b: BenchmarkSpec) -> dict[str, Any]:
    r, rod = b.crank_m, b.rod_m
    omega = b.rpm * 2 * math.pi / 60
    dt = 1e-4
    duration = max(2 * 60 / b.rpm, 0.5)  # at least two revolutions
    duration = min(duration, 30.0)
    spec = ModelSpec.model_validate(slider_crank_model(r, rod, omega, dt))
    sim = Sim(spec)
    m, d = sim.m, sim.d
    sim.set_ctrl({"drive": omega / _DEG})  # deg/s
    per = 10
    n = round(duration / dt) // per
    stride = max(1, math.ceil(n / MAX_FRAMES))
    xs_err, vs_err, ts, th, xs, xr = [], [], [], [], [], []
    frames = [sim.frame()]
    for k in range(1, n + 1):
        sim.mj.mj_step(m, d, nstep=per)
        theta = float(d.qpos[m.jnt_qposadr[sim.jid["crank"]]])
        w = float(d.qvel[m.jnt_dofadr[sim.jid["crank"]]])
        x = r + rod + sim.q("slide")
        v = sim.qd("slide")
        x_ref = slider_crank_x(r, rod, theta)
        v_ref = slider_crank_v(r, rod, theta, w)
        ts.append(float(d.time))
        th.append(theta / _DEG)
        xs.append(x)
        xr.append(x_ref)
        xs_err.append(abs(x - x_ref))
        vs_err.append(abs(v - v_ref))
        if k % stride == 0:
            frames.append(sim.frame())
    max_x = max(xs_err)
    stroke = 2 * r
    max_v = max(vs_err)
    v_peak = r * omega * (1 + r / rod)
    tol_x = 1e-4 * stroke
    tol_v = 1e-3 * v_peak
    revolutions = abs(th[-1]) / 360
    checks = [
        _check(
            "piston_position",
            max_x <= tol_x,
            f"max |x − x_closed_form(θ)| = {max_x * 1e3:.4g} mm over {len(ts)} samples "
            f"({revolutions:.2f} revolutions; ≤ 1e-4 × stroke = {tol_x * 1e3:.3g} mm)",
        ),
        _check(
            "piston_velocity",
            max_v <= tol_v,
            f"max |v − v_closed_form(θ, ω)| = {max_v:.3e} m/s (≤ 1e-3 × peak {v_peak:.4g} m/s)",
        ),
        _check(
            "full_revolutions",
            revolutions >= 1.0,
            f"{revolutions:.2f} crank revolutions simulated",
        ),
    ]
    stride_s = max(1, len(ts) // MAX_FRAMES)
    return {
        "title": f"slider-crank, crank {r * 1e3:g} mm, rod {rod * 1e3:g} mm, {b.rpm:g} rpm",
        "max_position_error_m": max_x,
        "max_velocity_error_m_s": max_v,
        "stroke_m": stroke,
        "revolutions": revolutions,
        "reference": {
            "quantity": "max piston position error (m)",
            "expected": 0.0,
            "computed": max_x,
            "difference_pct": None,
            "tolerance_pct": None,
            "tolerance_abs": tol_x,
            "source": "closed-form kinematics x = r cos θ + √(l² − r² sin² θ)",
        },
        "checks": checks,
        "display": {
            "geoms": sim.geoms(),
            "frames": frames,
            "frame_dt": stride * per * dt,
            "series": {
                "t": ts[::stride_s],
                "q:crank": th[::stride_s],
                "x:piston": xs[::stride_s],
                "x:closed_form": xr[::stride_s],
            },
        },
        "method": "MuJoCo RK4, timestep 1e-4 s; crank driven by a velocity servo from consistent "
        "initial velocities at 90°; the loop is "
        "closed by a connect constraint (time constant 0.4 ms); the reference is evaluated at "
        "the simulated crank angle",
    }


# ---- CAD assemblies -----------------------------------------------------------------------


def _assembly(ref: Any) -> tuple[Any, dict[str, Any], dict[str, Any], list[dict[str, Any]]]:
    """(AssemblySpec, model spec dict, per-part CAD mass properties, instance records)."""
    import numpy as np

    from vector.forge import templates
    from vector.forge.cad_spec import UNITS, AssemblySpec
    from vector.forge.ops import cad

    if ref.template is not None:
        builder: dict[str, Callable[..., dict[str, Any]]] = {
            "robot_arm": templates.robot_arm,
            "two_bar_linkage": templates.two_bar_linkage,
        }
        try:
            raw = builder[ref.template](**ref.params)
        except TypeError as exc:
            raise OperationError("invalid_spec", f"template parameters: {exc}") from exc
    else:
        raw = ref.spec
    spec = AssemblySpec.model_validate(raw)
    scale = UNITS[spec.unit] / 1e-3
    parts: dict[str, Any] = {}
    records = []
    for inst in spec.instances:
        _, shape = cad.build_part(inst.part)
        density, source = cad._density(inst.part)
        mp = cad.mass_properties(shape, density)
        parts[inst.name] = {**mp, "density_source": source}
        rec: dict[str, Any] = {
            "name": inst.name,
            "parent": inst.parent,
            "mass": {
                "mass_kg": mp["mass_kg"],
                "com_mm": mp["center_of_mass_mm"],
                "inertia": mp["inertia_kg_m2_about_com"],
                "bbox": [mp["bbox_mm"]["min"], mp["bbox_mm"]["max"]],
            },
        }
        if inst.parent is not None:
            a, bm, _axis = cad.joint_frames(inst, scale)
            rel = a @ bm
            ca = np.asarray(inst.joint.child_axis, dtype=float)
            rec["joint"] = {
                "type": inst.joint.type,
                "lower": inst.joint.lower,
                "upper": inst.joint.upper,
                "value": inst.joint.value,
                "rel": rel.tolist(),
                "pos_mm": (np.asarray(inst.joint.child_origin, dtype=float) * scale).tolist(),
                "axis": (ca / np.linalg.norm(ca)).tolist(),
                "m_per_unit": UNITS[spec.unit],
            }
        records.append(rec)
    model = assembly_model(records, name=spec.name, kp=ref.kp, kv=ref.kv, damping=ref.damping)
    # the requested pose becomes the initial pose
    for k, v in ref.pose.items():
        if k not in model["initial"]:
            raise OperationError("invalid_spec", f"pose names no moving joint {k!r}")
        model["initial"][k] = v
    return spec, model, parts, records


def _hand_statics(
    spec: Any, parts: dict[str, Any], pose: dict[str, float]
) -> dict[str, dict[str, Any]]:
    """τ_hold = Σ m g x for every revolute joint, x the horizontal lever arm of each part's
    centre of mass about the joint axis (from the CAD placements; no MuJoCo)."""
    import numpy as np

    from vector.forge.ops import cad

    world = cad.placements(spec, pose)
    children: dict[str, list[str]] = {}
    for inst in spec.instances:
        if inst.parent:
            children.setdefault(inst.parent, []).append(inst.name)

    def subtree(n: str) -> list[str]:
        out = [n]
        for c in children.get(n, []):
            out += subtree(c)
        return out

    zhat = np.array([0.0, 0.0, 1.0])
    out = {}
    from vector.forge.cad_spec import UNITS

    scale = UNITS[spec.unit] / 1e-3
    for inst in spec.instances:
        if inst.parent is None or inst.joint.type != "revolute":
            continue
        j = inst.joint
        parent = world[inst.parent]
        origin = (parent @ np.array([*(np.asarray(j.origin) * scale), 1.0]))[:3]
        axis = parent[:3, :3] @ (np.asarray(j.axis, dtype=float) / np.linalg.norm(j.axis))
        lever_dir = np.cross(zhat, axis)  # x is measured along ẑ × axis
        terms = []
        for n in subtree(inst.name):
            c = (world[n] @ np.array([*parts[n]["center_of_mass_mm"], 1.0]))[:3]
            x = float(np.dot((c - origin) * 1e-3, lever_dir))
            mass = parts[n]["mass_kg"]
            terms.append({"part": n, "mass_kg": mass, "x_m": x, "m_g_x_nm": mass * G * x})
        out[inst.name] = {"torque_nm": sum(t["m_g_x_nm"] for t in terms), "terms": terms}
    return out


def _arm_statics(b: BenchmarkSpec) -> dict[str, Any]:
    from vector.forge.multibody import AssemblyRef

    ref = AssemblyRef(template="robot_arm", params=b.params)
    spec, model_dict, parts, _ = _assembly(ref)
    model = ModelSpec.model_validate(model_dict)
    poses = b.poses or [
        {},
        {"upper_arm": 90.0, "forearm": 0.0},
        {"turret": 45.0, "upper_arm": -45.0, "forearm": 90.0},
        {"upper_arm": 60.0, "forearm": -120.0},
    ]
    sim = Sim(model)
    cad_mass = sum(p["mass_kg"] for p in parts.values())
    mj_mass = float(sim.m.body_subtreemass[0])
    rows = []
    worst = 0.0
    for pose in poses:
        full = {
            i.name: pose.get(i.name, i.joint.value)
            for i in spec.instances
            if i.parent and i.joint.type == "revolute"
        }
        tau = statics(model, full)
        hand = _hand_statics(spec, parts, full)
        for name, h in hand.items():
            err = abs(tau[name] - h["torque_nm"])
            worst = max(worst, err / max(1.0, abs(h["torque_nm"])))
            rows.append(
                {
                    "pose": full,
                    "joint": name,
                    "mujoco_nm": tau[name],
                    "hand_nm": h["torque_nm"],
                    "difference_nm": tau[name] - h["torque_nm"],
                    "terms": h["terms"],
                }
            )
    biggest = max(rows, key=lambda r: abs(r["hand_nm"]))
    checks = [
        _check(
            "holding_torques_vs_hand_statics",
            worst <= 1e-6,
            f"{len(rows)} joint torques at {len(poses)} poses; max |τ_MuJoCo − Σ m g x| / "
            f"max(1 N·m, |τ|) = {worst:.2e} (≤ 1e-6)",
        ),
        _check(
            "model_mass_vs_cad",
            abs(mj_mass - cad_mass) <= 1e-9 * max(cad_mass, 1.0),
            f"MuJoCo model mass {mj_mass:.9g} kg vs CAD {cad_mass:.9g} kg",
        ),
    ]
    return {
        "title": "robot-arm template: gravity holding torques",
        "torques": rows,
        "model_mass_kg": mj_mass,
        "cad_mass_kg": cad_mass,
        "parts": {
            n: {
                "mass_kg": p["mass_kg"],
                "center_of_mass_mm": p["center_of_mass_mm"],
                "density_source": p["density_source"],
            }
            for n, p in parts.items()
        },
        "reference": _ref(
            f"holding torque, {biggest['joint']} at {biggest['pose']} (N·m)",
            biggest["hand_nm"],
            biggest["mujoco_nm"],
            1e-4,
            "hand statics τ = Σ m g x on the CAD engine's masses and centres of mass",
        ),
        "checks": checks,
        "method": "parts built by OpenCascade (mass, centre of mass, inertia tensor); exported "
        "to MJCF (one body per part, a hinge per revolute joint); MuJoCo's bias force at rest "
        "(qfrc_bias with zero velocity) is the gravity holding torque",
    }


# ---- entry ----------------------------------------------------------------------------------


def op_multibody(args: dict[str, Any], ctx: JobContext) -> dict[str, Any]:
    spec = MultibodySpec.model_validate(args.get("multibody", {}))
    import mujoco
    import numpy as np

    ctx.engines["mujoco"] = mujoco.__version__
    ctx.engines["numpy"] = np.__version__
    budget = 0.8 * ctx.solver_timeout_s
    if spec.kind == "benchmark":
        b = spec.benchmark
        assert b is not None
        if b.name in ("double_pendulum",):
            import scipy

            ctx.engines["scipy"] = scipy.__version__
        if b.name == "arm_statics":
            from vector.forge.ops.cad import _engines

            _engines(ctx)
        result = {
            "pendulum": _pendulum,
            "double_pendulum": _double_pendulum,
            "slider_crank": _slider_crank,
            "arm_statics": _arm_statics,
        }[b.name](b)
        result["benchmark"] = b.name
    else:
        if spec.kind == "assembly":
            from vector.forge.ops.cad import _engines

            _engines(ctx)
            assert spec.assembly is not None
            _, model_dict, parts, _ = _assembly(spec.assembly)
            model = ModelSpec.model_validate(model_dict)
            extra: dict[str, Any] = {
                "model": model_dict,
                "cad_parts": {
                    n: {"mass_kg": p["mass_kg"], "density_source": p["density_source"]}
                    for n, p in parts.items()
                },
            }
        else:
            assert spec.model is not None
            model = spec.model
            extra = {}
        title = f"{spec.kind} {model.name}"
        if spec.analysis == "export":
            sim = Sim(model)  # compiles: the export is a model MuJoCo accepts
            result = {
                "title": title,
                "mjcf": sim.xml,
                "dof": int(sim.m.nv),
                "bodies": int(sim.m.nbody) - 1,
                "actuators": int(sim.m.nu),
                "mass_kg": float(sim.m.body_subtreemass[0]),
                "checks": [_check("compiles", True, "MuJoCo compiled the exported model")],
                **extra,
            }
            ctx.keep("model.xml")
            with open("model.xml", "w", encoding="utf-8") as fh:
                fh.write(sim.xml)
        elif spec.analysis == "statics":
            tau = statics(model, dict(model.initial))
            result = {
                "title": title,
                "holding_torques": tau,
                "pose": dict(model.initial),
                "checks": [_check("finite", _finite(list(tau.values())), "every torque finite")],
                "evidence": "numerical only; no independent reference for a custom model",
                **extra,
            }
        else:
            result = {"title": title, **simulate(model, spec.simulation, budget), **extra}
    result["kind"] = spec.kind
    result["analysis"] = spec.analysis if spec.kind != "benchmark" else "benchmark"
    checks = result.get("checks") or []
    result["verified"] = bool(checks) and all(c["status"] == "passed" for c in checks)
    return result


OPS = [
    Operation(
        "multibody.run",
        op_multibody,
        preload=("numpy", "mujoco", "scipy", "scipy.integrate", "cadquery"),
        summary="multibody dynamics (MuJoCo): benchmarks, models, CAD assemblies",
    ),
]
