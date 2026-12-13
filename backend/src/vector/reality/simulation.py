"""Simulation registry: independent solvers behind one interface, and honesty about the rest.

Every result names its solver and version, domain, units, assumptions, boundary and initial
conditions, inputs, numerical limitations, validation status and uncertainty. A domain without a
solver is registered as ``not_implemented``; asking it to run returns that status and no
numbers. Nothing here turns a visual effect into a result.

Implemented (Day 4): ``kinematics.gear_train`` — rigid-body kinematics of gear trains, exact
closed-form motion laws, validated analytically (ratio, direction) and geometrically (the
tooth-outline interference sweep at the solved phase).
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any, Literal

from vector.reality import kinematics as K
from vector.reality.scene import SceneDocument

Status = Literal["implemented", "not_implemented"]


@dataclass(frozen=True)
class SolverInfo:
    id: str
    domain: str
    version: str
    status: Status
    description: str
    candidates: str = ""  # for not_implemented domains: what could provide it, if evaluated


@dataclass
class SimulationResult:
    solver: SolverInfo
    ok: bool
    units: dict[str, str] = field(default_factory=dict)
    assumptions: list[str] = field(default_factory=list)
    boundary_conditions: list[str] = field(default_factory=list)
    initial_conditions: dict[str, Any] = field(default_factory=dict)
    inputs: dict[str, Any] = field(default_factory=dict)
    numerical_limitations: list[str] = field(default_factory=list)
    validation: dict[str, Any] = field(default_factory=dict)
    uncertainty: str = ""
    outputs: dict[str, Any] = field(default_factory=dict)
    errors: list[str] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        return {
            "solver": {
                "id": self.solver.id,
                "domain": self.solver.domain,
                "version": self.solver.version,
                "status": self.solver.status,
            },
            "ok": self.ok,
            "units": self.units,
            "assumptions": self.assumptions,
            "boundary_conditions": self.boundary_conditions,
            "initial_conditions": self.initial_conditions,
            "inputs": self.inputs,
            "numerical_limitations": self.numerical_limitations,
            "validation": self.validation,
            "uncertainty": self.uncertainty,
            "outputs": self.outputs,
            "errors": self.errors,
        }


KINEMATICS = SolverInfo(
    "kinematics.gear_train",
    "mechanical.kinematics",
    "1.0.0",
    "implemented",
    "Rigid-body kinematics of joint graphs with gear couplings; exact closed-form motion laws",
)

NOT_IMPLEMENTED = [
    SolverInfo(
        "mechanical.dynamics",
        "mechanical.dynamics",
        "-",
        "not_implemented",
        "Forces, inertia, friction, contact dynamics",
        "Rapier, MuJoCo or PyBullet (evaluated in ADR-0025, not integrated); "
        "vector.simulation ODEs for lumped models",
    ),
    SolverInfo(
        "structural.fea",
        "structural",
        "-",
        "not_implemented",
        "Stress, strain and deflection by finite elements",
        "an FEA solver such as CalculiX or FEniCSx, after evaluation",
    ),
    SolverInfo(
        "thermal.conduction",
        "thermal",
        "-",
        "not_implemented",
        "Heat conduction and temperature fields",
        "an FEA/FVM solver, after evaluation",
    ),
    SolverInfo(
        "fluid.cfd",
        "fluid",
        "-",
        "not_implemented",
        "Flow fields and pressure",
        "OpenFOAM-class CFD, after evaluation",
    ),
    SolverInfo(
        "em.fields",
        "electromagnetics",
        "-",
        "not_implemented",
        "Electromagnetic fields",
        "an FEM solver such as Elmer or openEMS, after evaluation",
    ),
    SolverInfo(
        "optics.raytrace",
        "optics",
        "-",
        "not_implemented",
        "Geometric or wave optics",
        "a ray tracer, after evaluation",
    ),
    SolverInfo(
        "materials.science",
        "materials",
        "-",
        "not_implemented",
        "Microstructure and property prediction",
        "none evaluated",
    ),
    SolverInfo(
        "chemistry",
        "chemistry",
        "-",
        "not_implemented",
        "Reactions and molecular modelling",
        "none evaluated",
    ),
    SolverInfo(
        "biology", "biology", "-", "not_implemented", "Biological systems", "none evaluated"
    ),
    SolverInfo(
        "environment",
        "environment",
        "-",
        "not_implemented",
        "Environmental systems",
        "none evaluated",
    ),
]

REGISTRY: dict[str, SolverInfo] = {s.id: s for s in [KINEMATICS, *NOT_IMPLEMENTED]}


def catalogue() -> list[dict[str, str]]:
    return [
        {
            "id": s.id,
            "domain": s.domain,
            "version": s.version,
            "status": s.status,
            "description": s.description,
            "candidates": s.candidates,
        }
        for s in REGISTRY.values()
    ]


def run(
    solver_id: str,
    doc: SceneDocument,
    *,
    duration_s: float = 10.0,
    steps: int = 50,
    pair_analyses: list[dict[str, Any]] | None = None,
) -> SimulationResult:
    info = REGISTRY.get(solver_id)
    if info is None:
        return SimulationResult(
            SolverInfo(solver_id, "unknown", "-", "not_implemented", "unknown solver"),
            False,
            errors=[f"no solver named {solver_id}"],
        )
    if info.status != "implemented":
        return SimulationResult(
            info,
            False,
            errors=[
                f"{info.domain}: no solver is implemented; nothing was computed. "
                f"Candidates: {info.candidates}"
            ],
        )
    return _kinematics(doc, duration_s, steps, pair_analyses or [])


def _kinematics(
    doc: SceneDocument, duration: float, steps: int, pairs: list[dict[str, Any]]
) -> SimulationResult:
    r = SimulationResult(KINEMATICS, False)
    r.units = {
        "time": "s",
        "angle": "rad",
        "angular_velocity": "rad/s",
        "speed": "rpm",
        "length": "m",
    }
    r.assumptions = [
        "rigid bodies: no deflection of teeth, shafts or frame",
        "perfect involute flanks and exact constraints: no transmission error, runout or wear",
        "constant driver speed; no inertia, torque, friction or lubrication (kinematics only)",
        "backlash is clearance only; the driven gear follows the conjugate law without impact",
    ]
    r.boundary_conditions = [
        f"joint {d.joint} driven at a constant {d.rate:.6g} rad/s" for d in doc.drivers
    ]
    r.boundary_conditions += [
        f"joint {j.id} ({j.type}) about {list(j.axis)} through {list(j.origin)} "
        f"to {'ground' if j.parent is None else j.parent}"
        for j in doc.joints
    ]
    if not 0 < duration <= 3600 or not 2 <= steps <= 2000:
        r.errors.append("duration must be in (0, 3600] s and steps in [2, 2000]")
        return r
    res = K.resolve(doc)
    if not res.ok:
        r.errors += res.errors
        return r
    r.initial_conditions = {jid: law.q0 for jid, law in res.laws.items()}
    r.inputs = {
        "duration_s": duration,
        "steps": steps,
        "drivers": [{"joint": d.joint, "rate": d.rate} for d in doc.drivers],
    }
    times = [duration * k / (steps - 1) for k in range(steps)]
    series = {jid: [law.at(t) for t in times] for jid, law in res.laws.items()}
    rates = {jid: law.rate for jid, law in res.laws.items()}
    checks = []
    for cp in doc.couplings:
        wa, wb = rates[cp.driver_joint], rates[cp.driven_joint]
        measured = wb / wa if wa else math.nan
        # the same ratio from the time series, independently of the law's rate
        qa, qb = series[cp.driver_joint], series[cp.driven_joint]
        from_series = (qb[-1] - qb[0]) / (qa[-1] - qa[0]) if qa[-1] != qa[0] else math.nan
        expected = -cp.teeth_driver / cp.teeth_driven
        checks.append(
            {
                "coupling": cp.id,
                "expected_ratio": expected,
                "law_ratio": measured,
                "series_ratio": from_series,
                "opposite_directions": wa * wb < 0,
                "pass": abs(measured - expected) <= 1e-12
                and abs(from_series - expected) <= 1e-9
                and wa * wb < 0,
            }
        )
    r.validation = {
        "status": "verified_analytically" if all(c["pass"] for c in checks) else "failed",
        "ratio_checks": checks,
        "geometric_checks": pairs,
        "method": (
            "speed ratios from the motion laws and from the sampled series compared with −z1/z2; "
            "geometric meshing checked by the tooth-outline interference sweep at the solved phase"
        ),
    }
    r.numerical_limitations = [
        "closed form: no time-step error; floating-point rounding only (about 1e-15 relative)",
        "the interference sweep samples one tooth pitch at discrete positions; outlines are "
        "polygons whose chords lie inside the true involute",
    ]
    r.uncertainty = (
        "none from the solver itself; the model's assumptions dominate (see assumptions)"
    )
    r.outputs = {
        "times_s": times,
        "joint_angles_rad": series,
        "joint_rates_rad_s": rates,
        "joint_speeds_rpm": {k: v * 60 / (2 * math.pi) for k, v in rates.items()},
        "warnings": res.warnings,
    }
    r.ok = r.validation["status"] == "verified_analytically"
    return r
