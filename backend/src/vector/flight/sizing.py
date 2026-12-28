"""Conceptual design of an electric multirotor of any mass, including human-carrying ones.

From payload, rotor layout and endurance to a closed mass budget, thrust and power sizing, arm
structure, control margins, motor-failure redundancy, an FMEA and a staged test plan. First-order
methods: momentum theory, thin-tube beam theory and linear control analysis. The result is a
starting point for detailed design, not an approval to fly.
"""

from __future__ import annotations

import cmath
import dataclasses
import itertools
import math
from dataclasses import dataclass
from typing import Any

from vector.flight.thrusters import G0, RHO0, rotor_hover

# yield (or allowable) stress Pa, Young's modulus Pa, density kg/m³
MATERIALS: dict[str, tuple[float, float, float, str]] = {
    "al6061_t6": (276e6, 68.9e9, 2700.0, "6061-T6 aluminium, typical yield"),
    "al7075_t6": (503e6, 71.7e9, 2810.0, "7075-T6 aluminium, typical yield"),
    "cfrp_qi": (400e6, 50e9, 1600.0, "quasi-isotropic carbon/epoxy, assumed allowable"),
}


@dataclass(frozen=True)
class Design:
    payload_kg: float
    rotors: int = 8
    rotor_diameter_m: float = 1.6
    endurance_min: float = 10.0
    battery_wh_kg: float = 180.0  # pack level
    usable_battery: float = 0.8
    figure_of_merit: float = 0.65
    drive_efficiency: float = 0.85
    thrust_to_weight: float = 2.0
    motor_kw_kg: float = 3.0  # motor and controller, peak
    structure_fraction: float = 0.25  # of take-off mass
    systems_kg: float = 3.0
    load_factor: float = 2.5  # manoeuvre and gust
    safety_factor: float = 1.5
    arm_material: str = "al6061_t6"
    tube_t_over_d: float = 0.05
    motor_failure_per_h: float = 1e-4  # assumed; replace with test data
    spin: tuple[int, ...] | None = None


def arm_length(rotors: int, diameter_m: float, clearance: float = 1.1) -> float:
    """Hub-to-rotor distance that keeps neighbouring disks ``clearance`` diameters apart."""
    return clearance * diameter_m / (2 * math.sin(math.pi / rotors))


def _power_max_w(d: Design, mass: float) -> float:
    t = mass * G0 * d.thrust_to_weight
    return rotor_hover(t, d.rotor_diameter_m, d.rotors, d.figure_of_merit).shaft_power_w


def _closest(d: Design) -> str:
    """What would close: less endurance or larger rotors, the rest unchanged."""

    def ok(**change: float) -> bool:
        return bool(_close(dataclasses.replace(d, **change))["closed"])  # type: ignore[arg-type]

    found = []
    minutes = next((m for m in range(int(d.endurance_min), 0, -1) if ok(endurance_min=m)), None)
    if minutes:
        found.append(f"up to {minutes} min")
    tenths = range(math.ceil(d.rotor_diameter_m * 10), 61)
    size = next((k / 10 for k in tenths if ok(rotor_diameter_m=k / 10)), None)
    if size:
        found.append(f"with rotors of {size:g} m or more")
    return f" The rest unchanged, it closes {' or '.join(found)}" if found else ""


def close_mass(d: Design) -> dict[str, Any]:
    """Fixed-point mass closure: every component that scales with mass is iterated."""
    out = _close(d)
    return out if out["closed"] else {**out, "reason": f"{out['reason']}.{_closest(d)}".rstrip(".")}


def _close(d: Design) -> dict[str, Any]:
    fixed = d.payload_kg + d.systems_kg
    m = fixed * 2
    hist = []
    for _ in range(500):
        hov = rotor_hover(m * G0, d.rotor_diameter_m, d.rotors, d.figure_of_merit)
        elec = hov.shaft_power_w / d.drive_efficiency
        bat = elec * d.endurance_min / 60 / (d.battery_wh_kg * d.usable_battery)
        mot = _power_max_w(d, m) / 1000 / d.motor_kw_kg
        new = fixed + bat + mot + d.structure_fraction * m
        hist.append(new)
        if not math.isfinite(new) or new > 1e5:
            break
        if abs(new - m) < 1e-9 * m:
            return {
                "closed": True,
                "takeoff_kg": new,
                "payload_kg": d.payload_kg,
                "systems_kg": d.systems_kg,
                "battery_kg": bat,
                "motors_kg": mot,
                "structure_kg": d.structure_fraction * new,
                "hover_electrical_w": elec,
                "battery_wh": bat * d.battery_wh_kg,
                "max_shaft_power_w": _power_max_w(d, new),
            }
        m = new
    return {
        "closed": False,
        "reason": "mass does not close: battery, motors and structure grow faster than the lift "
        "they provide. Use larger rotors, less endurance, a better battery or a lighter payload",
    }


def _cols(d: Design, arm: float, kq_kt: float) -> list[tuple[float, float, float, float]]:
    out = []
    for i in range(d.rotors):
        a = math.pi / d.rotors + 2 * math.pi * i / d.rotors
        s = d.spin[i] if d.spin else (1 if i % 2 == 0 else -1)
        out.append((1.0, arm * math.sin(a), -arm * math.cos(a), s * kq_kt))
    return out


def redundancy(
    d: Design, mass: float, arm: float, kq_kt: float, max_out: int = 2
) -> dict[str, Any]:
    """Which motor failures leave a controllable hover.

    A static balance is not enough: it can sit exactly on a thrust limit, where no control
    moment is left. A case counts only when hover plus a small moment in every direction (2 % of
    weight times arm in roll and pitch, 2 % of the hover yaw torque scale) is attainable with
    every rotor between zero and its maximum thrust. Each check is a linear feasibility problem.
    This is the idea of the controllability index of Du et al. (2015).
    """
    from scipy.optimize import linprog  # optional 'numerical' extra: loaded on first use

    w = mass * G0
    f_max = w * d.thrust_to_weight / d.rotors
    cols = _cols(d, arm, kq_kt)
    eps = (0.02 * w * arm, 0.02 * w * arm, 0.02 * w * kq_kt)

    def controllable(failed: tuple[int, ...], yaw: bool) -> bool:
        keep = [c for i, c in enumerate(cols) if i not in failed]
        axes = 3 if yaw else 2
        # scaled rows, so that the solver tolerance means the same on every axis
        scale = (w, w * arm, w * arm, w * kq_kt)
        a_eq = [[c[r] / scale[r] * w for c in keep] for r in range(axes + 1)]
        for ax in range(axes):
            for sign in (1.0, -1.0):
                b = [w, 0.0, 0.0, 0.0]
                b[ax + 1] = sign * eps[ax]
                r = linprog(
                    [0.0] * len(keep),
                    A_eq=a_eq,
                    b_eq=[b[i] / scale[i] for i in range(axes + 1)],
                    bounds=[(0, f_max / w)] * len(keep),
                    method="highs",
                )
                if r.status != 0:
                    return False
        return True

    out: dict[str, Any] = {"max_thrust_per_rotor_n": f_max, "cases": []}
    for k in range(1, max_out + 1):
        combos = list(itertools.combinations(range(d.rotors), k))
        free = [c for c in combos if controllable(c, False)]
        full = [c for c in free if controllable(c, True)]
        out["cases"].append(
            {
                "motors_out": k,
                "combinations": len(combos),
                "hover_with_heading": len(full),
                "hover_heading_free": len(free),
                "lost": [[i + 1 for i in c] for c in combos if c not in free],
            }
        )
    lam, hours = d.motor_failure_per_h, d.endurance_min / 60
    p1 = 1 - math.exp(-lam * hours)
    # chance of losing hover: Σ_k P(exactly k failed)·(share of k-sets that cannot hover); every
    # set beyond max_out counts as lost
    loss, tail = 0.0, 1.0 - (1 - p1) ** d.rotors
    for case in out["cases"]:
        k = case["motors_out"]
        pk = math.comb(d.rotors, k) * p1**k * (1 - p1) ** (d.rotors - k)
        tail -= pk
        loss += pk * (1 - case["hover_heading_free"] / case["combinations"])
    out["loss_of_hover_per_flight"] = loss + max(0.0, tail)
    out["motor_failure_per_h"] = lam
    out["note"] = "independent motor failures only; shared causes (battery, wiring, software) "
    out["note"] += "usually dominate and are in the FMEA"
    return out


def arm_structure(d: Design, mass: float, arm: float) -> dict[str, float | str]:
    """Round-tube arm as a cantilever loaded at the tip by the ultimate rotor thrust."""
    sy, e, rho, name = MATERIALS[d.arm_material]
    tip = mass * G0 / d.rotors * max(d.load_factor, d.thrust_to_weight)
    moment = tip * arm * d.safety_factor
    k = 1 - (1 - 2 * d.tube_t_over_d) ** 4
    od = (32 * moment / (math.pi * k * sy)) ** (1 / 3)
    inertia = math.pi * od**4 * k / 64
    area = math.pi * od**2 * (1 - (1 - 2 * d.tube_t_over_d) ** 2) / 4
    m_arm = rho * area * arm
    # motor and rotor lumped at the tip, 0.243 of the beam mass moved there (Rayleigh)
    m_tip = _power_max_w(d, mass) / 1000 / d.motor_kw_kg / d.rotors
    freq = math.sqrt(3 * e * inertia / (arm**3 * (m_tip + 0.243 * m_arm))) / (2 * math.pi)
    return {
        "material": name,
        "limit_tip_load_n": tip,
        "ultimate_root_moment_nm": moment,
        "outer_diameter_mm": od * 1000,
        "wall_mm": od * d.tube_t_over_d * 1000,
        "limit_stress_mpa": moment / d.safety_factor * od / 2 / inertia / 1e6,
        "tip_deflection_mm": tip * arm**3 / (3 * e * inertia) * 1000,
        "first_bending_hz": freq,
        "arm_mass_kg": m_arm,
    }


def attitude_margins(k_r: float, k_w: float, tau_s: float) -> dict[str, float | bool]:
    """Margins of the attitude loop L(s) = (k_w s + k_r) / (s² (τ s + 1)), broken at the motors."""

    def loop(om: float) -> complex:
        s = 1j * om
        return (k_w * s + k_r) / (s * s * (tau_s * s + 1))

    lo, hi = 1e-4 / tau_s, 1e4 / tau_s
    for _ in range(200):  # |L| falls monotonically with frequency
        mid = math.sqrt(lo * hi)
        lo, hi = (mid, hi) if abs(loop(mid)) > 1 else (lo, mid)
    wc = math.sqrt(lo * hi)
    pm = 180 + math.degrees(cmath.phase(loop(wc)))
    pm = (pm + 180) % 360 - 180
    # τs³ + s² + k_w s + k_r: stable if and only if k_w > τ k_r (Routh)
    return {
        "crossover_rad_s": wc,
        "phase_margin_deg": pm,
        "delay_margin_ms": math.radians(pm) / wc * 1000,
        "stable": k_w > tau_s * k_r,
    }


def fmea(d: Design, red: dict[str, Any]) -> list[dict[str, Any]]:
    """A starting FMEA. The severity of motor loss comes from the redundancy analysis; the other
    ratings (1-10) are generic starting values for the team to replace."""
    one = red["cases"][0]
    ok = one["hover_heading_free"] == one["combinations"]
    rows = [
        (
            "Motor, controller or rotor stops",
            "loss of one thrust source"
            + ("; hover can be held" if ok else "; hover cannot be held in every case"),
            5 if ok else 10,
            4,
            3,
            "detect from speed and current feedback; re-allocate; land at once",
        ),
        (
            "Rotor blade breaks",
            "imbalance, fragments",
            9,
            2,
            5,
            "rotor guards and occupant shielding; balance checks; blade life limit",
        ),
        (
            "Battery pack drops out",
            "loss of all power on a single bus",
            10,
            3,
            4,
            "two or more independent packs and buses, each feeding opposite rotors",
        ),
        (
            "Cell thermal runaway",
            "fire, smoke",
            10,
            2,
            5,
            "cell spacing and venting, temperature monitoring, firewall to the occupant",
        ),
        (
            "Flight computer stops",
            "loss of control",
            10,
            2,
            4,
            "redundant computers with voting, watchdog restart",
        ),
        (
            "Inertial sensor fault",
            "wrong attitude, loss of control",
            9,
            3,
            4,
            "three sensors with voting; reject outliers",
        ),
        (
            "Magnetometer disturbed",
            "heading drift, position-hold circling",
            6,
            5,
            4,
            "check against GNSS course and gyro; place away from power cables",
        ),
        (
            "GNSS lost or wrong",
            "position drift",
            6,
            5,
            3,
            "attitude-only fallback mode; optical or range sensor near the ground",
        ),
        (
            "Arm or joint fails",
            "loss of a rotor and possible strike",
            10,
            2,
            6,
            "proof load test, strain inspection, damage-tolerant joint",
        ),
        (
            "Connector or wiring open",
            "loss of one or more rotors",
            9,
            4,
            5,
            "locked connectors, strain relief, separate routing",
        ),
        ("Command link or stick lost", "no pilot command", 7, 4, 2, "hold, then automatic landing"),
        (
            "Height loss below safe recovery",
            "impact before recovery",
            10,
            3,
            6,
            "avoid-height limits; energy-absorbing seat; parachute above its minimum height",
        ),
    ]
    out = [
        {
            "failure": f,
            "effect": e,
            "severity": s,
            "occurrence": o,
            "detection": dt,
            "rpn": s * o * dt,
            "action": a,
        }
        for f, e, s, o, dt, a in rows
    ]
    return sorted(out, key=lambda r: (-int(r["rpn"]), str(r["failure"])))


def test_plan(d: Design, mass: float, red: dict[str, Any]) -> list[dict[str, Any]]:
    """Staged test plan. Nobody is on board until the vehicle has flown the same envelope with a
    ballast mass and with injected faults."""
    w = mass * G0
    t_max = w * d.thrust_to_weight
    tether = 2.0 * max(t_max - w, w)
    one = red["cases"][0]
    rows = [
        (
            "Component bench",
            "no",
            "motor, controller, rotor and battery at 100 % power until "
            "temperatures settle; endurance run of the drive",
            f"peak {t_max / d.rotors:.0f} N per rotor behind a barrier",
            "measured thrust and power within 10 % of the model; no overheating",
        ),
        (
            "Structure proof test",
            "no",
            "static load on every arm",
            f"{d.load_factor * d.safety_factor * w / d.rotors:.0f} N at each arm tip",
            "no yield, no permanent set, joints inspected",
        ),
        (
            "Restrained system test",
            "no",
            "whole vehicle bolted to a load frame; all modes, sensor faults, power-bus loss",
            f"frame rated above {2 * t_max:.0f} N",
            "correct response to every injected fault",
        ),
        (
            "Tethered, ballast only",
            "no",
            "hover and small attitude steps on a slack tether",
            f"tether and anchor rated above {tether:.0f} N; people outside the rotor plane and "
            "tether radius",
            "stable hover, margins as predicted, 10 flights without a fault",
        ),
        (
            "Free flight, ballast only",
            "no",
            "envelope in steps: height, speed, wind; remote pilot",
            "closed area, geofence, flight-termination system",
            "20 flights inside limits; recorded loads below the limit load",
        ),
        (
            "Fault injection, ballast only",
            "no",
            f"one motor off in hover, each of {d.rotors} positions; battery bus off",
            f"analysis predicts hover held in {one['hover_heading_free']} of "
            f"{one['combinations']} cases",
            "lands under control in every case",
        ),
        (
            "Tethered, person on board",
            "yes",
            "hover below 1 m, then attitude steps",
            "calm wind, fire and medical cover, stop control outside",
            "all previous gates closed; independent safety review; aviation-authority permission",
        ),
        (
            "Free hover, person on board",
            "yes",
            "low hover over a prepared surface",
            "height limited to what seat and frame can absorb",
            "10 tethered flights without an open defect",
        ),
        (
            "Envelope expansion",
            "yes",
            "one parameter at a time, small steps, data review between flights",
            "never beyond the envelope flown with ballast",
            "each step signed off before the next",
        ),
    ]
    keys = ("stage", "person_on_board", "content", "limits", "gate")
    return [
        {"step": i + 1, **dict(zip(keys, r, strict=True)), "person_on_board": r[1] == "yes"}
        for i, r in enumerate(rows)
    ]


def rotor_constants(d: Design, mass: float) -> dict[str, float]:
    """Rotor speed, thrust and torque constants from disk loading and figure of merit."""
    hov = rotor_hover(mass * G0, d.rotor_diameter_m, d.rotors, d.figure_of_merit)
    # tip speed that keeps the thrust coefficient at a typical value
    vtip = max(40.0, min(200.0, 100.0 * math.sqrt(hov.disk_loading_n_m2 / 100.0)))
    om = vtip / (d.rotor_diameter_m / 2)
    k_t = mass * G0 / d.rotors / om**2
    return {
        "tip_speed_ms": vtip,
        "omega_rad_s": om,
        "k_t": k_t,
        "k_q": hov.shaft_power_w / om / (mass * G0) * k_t,
        # assumed: 30 ms for a 0.25 m rotor, growing with rotor inertia
        "motor_tau_s": 0.03 * max(1.0, d.rotor_diameter_m / 0.25) ** 0.75,
    }


def vehicle_from(d: Design, mass: dict[str, Any]) -> Any:
    """The simulator vehicle of a closed design: same mass, rotors, battery and thrust limit."""
    from vector.flight.multirotor import Vehicle, battery_ocv  # needs numpy and scipy

    m = float(mass["takeoff_kg"])
    rc = rotor_constants(d, m)
    arm = arm_length(d.rotors, d.rotor_diameter_m)
    tip = (float(mass["motors_kg"]) + 0.3 * float(mass["structure_kg"])) / d.rotors
    core = m - tip * d.rotors
    ixx = d.rotors / 2 * tip * arm**2 + 0.4 * core * (0.3 * arm) ** 2
    cells = min(200, max(4, 2 * round(2 * (m / 1.5) ** 0.45)))
    ocv = battery_ocv(1.0, cells)
    i_hover = float(mass["hover_electrical_w"]) / ocv
    om_max = rc["omega_rad_s"] * math.sqrt(d.thrust_to_weight)
    kv = 1.1 * om_max / (0.8 * ocv)  # speed margin on a sagging bus
    return Vehicle(
        mass_kg=m,
        arm_m=arm,
        rotors=d.rotors,
        inertia=(ixx, ixx, 2 * d.rotors / 2 * tip * arm**2 + 0.4 * core * (0.3 * arm) ** 2),
        k_t=rc["k_t"],
        k_q=rc["k_q"],
        motor_tau_s=rc["motor_tau_s"],
        kv_rad_s_per_v=kv,
        motor_i_max_a=om_max**2 * rc["k_q"] * kv,
        drag_coeff=0.25 * (m / 1.5) ** (2 / 3) * 0.5,
        cda_m2=0.5 * (m / 200) ** (2 / 3),
        cells=cells,
        capacity_ah=float(mass["battery_wh"]) / (3.7 * cells),
        r_internal_ohm=0.05 * ocv / i_hover,  # assumed: 5 % sag in hover
        esc_efficiency=d.drive_efficiency,
        spin=d.spin,
    )


def control(d: Design, mass: dict[str, Any], structure: dict[str, Any]) -> dict[str, Any]:
    """Attitude-loop margins with the simulator's gains, control authority, structural gap."""
    m = float(mass["takeoff_kg"])
    rc = rotor_constants(d, m)
    s = max(1.0, rc["motor_tau_s"] / 0.03)
    out: dict[str, Any] = attitude_margins(60 / s**2, 14 / s, rc["motor_tau_s"])
    arm = arm_length(d.rotors, d.rotor_diameter_m)
    tip = (float(mass["motors_kg"]) + 0.3 * float(mass["structure_kg"])) / d.rotors
    ixx = d.rotors / 2 * tip * arm**2 + 0.4 * (m - tip * d.rotors) * (0.3 * arm) ** 2
    # differential thrust about hover, limited by the smaller of the up and down travel
    df = m * G0 / d.rotors * min(1.0, d.thrust_to_weight - 1)
    step = math.pi / d.rotors
    lever = sum(abs(math.sin(step * (2 * i + 1))) for i in range(d.rotors))
    out["max_roll_accel_rad_s2"] = df * arm * lever / ixx
    ratio = 2 * math.pi * float(structure["first_bending_hz"]) / float(out["crossover_rad_s"])
    out["bending_to_crossover"] = ratio
    out["structure_separated"] = ratio > 5
    out["motor_tau_s"] = rc["motor_tau_s"]
    out["note"] = "margins of the simulator's attitude loop; motor lag from rotor size is assumed"
    return out


def design(d: Design, k_q_over_k_t: float | None = None) -> dict[str, Any]:
    """The whole study. Raises ValueError on inputs outside the model."""
    if d.rotors < 4 or d.rotors % 2 or (d.spin and len(d.spin) != d.rotors):
        raise ValueError("an even number of rotors, at least 4, with one spin sign each")
    mass = close_mass(d)
    if not mass["closed"]:
        return {"mass": mass}
    m = float(mass["takeoff_kg"])
    hov = rotor_hover(m * G0, d.rotor_diameter_m, d.rotors, d.figure_of_merit)
    arm = arm_length(d.rotors, d.rotor_diameter_m)
    rc = rotor_constants(d, m)
    vtip = rc["tip_speed_ms"]
    kq_kt = k_q_over_k_t or rc["k_q"] / rc["k_t"]
    red = redundancy(d, m, arm, kq_kt)
    structure = arm_structure(d, m, arm)
    return {
        "mass": mass,
        "control": control(d, mass, structure),
        "energy": {
            "battery_wh": mass["battery_wh"],
            "hover_wh_per_min": mass["hover_electrical_w"] / 60,
            "endurance_min": d.endurance_min,
            "specific_hover_power_w_kg": mass["hover_electrical_w"] / m,
        },
        "thrust": {
            "weight_n": m * G0,
            "max_thrust_n": m * G0 * d.thrust_to_weight,
            "max_thrust_per_rotor_n": m * G0 * d.thrust_to_weight / d.rotors,
            "thrust_to_weight": d.thrust_to_weight,
            "disk_loading_n_m2": hov.disk_loading_n_m2,
            "downwash_ms": 2 * hov.induced_velocity_ms,
            "hover_tip_speed_ms": vtip,
        },
        "geometry": {
            "arm_m": arm,
            "span_m": 2 * arm + d.rotor_diameter_m,
            "rotor_diameter_m": d.rotor_diameter_m,
        },
        "structure": structure,
        "redundancy": red,
        "fmea": fmea(d, red),
        "test_plan": test_plan(d, m, red),
        "rho": RHO0,
    }
