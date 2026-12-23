"""Reference cases for VECTOR's own models, one or more for each field: what is calculated, what
the published value or measurement is, how it was compared and what the case does not show.

The cases are plain data; ``vector.tools.lab`` runs them through the same tools the owner uses."""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any, Literal

Basis = Literal["measurement", "published value", "closed form"]

#: APC Thin Electric 10x7: r/R, chord/R, twist in degrees (UIUC Propeller Data Site, volume 1)
APC_10X7 = [
    [0.15, 0.138, 37.86], [0.2, 0.154, 45.82], [0.25, 0.175, 44.19], [0.3, 0.19, 38.35],
    [0.35, 0.198, 33.64], [0.4, 0.202, 29.9], [0.45, 0.2, 27.02], [0.5, 0.195, 24.67],
    [0.55, 0.186, 22.62], [0.6, 0.174, 20.88], [0.65, 0.161, 19.36], [0.7, 0.145, 17.98],
    [0.75, 0.129, 16.74], [0.8, 0.112, 15.79], [0.85, 0.096, 14.64], [0.9, 0.081, 13.86],
    [0.95, 0.061, 12.72], [1.0, 0.04, 11.53],
]  # fmt: skip
UIUC = ("Brandt and Selig, Propeller Performance Data at Low Reynolds Numbers, AIAA 2011-1255; "
        "UIUC Propeller Data Site, file apce_10x7_static")  # fmt: skip

ROBERTSON = """k1 = 0.04
k2 = 3e7
k3 = 1e4
da/dt = -k1*a + k3*b*c
db/dt = k1*a - k3*b*c - k2*b^2
dc/dt = k2*b^2
a(0) = 1
b(0) = 0
c(0) = 0"""
ARENSTORF = """mu = 0.012277471
m1 = 1 - mu
d1 = ((x+mu)^2 + y^2)^1.5
d2 = ((x-m1)^2 + y^2)^1.5
dx/dt = vx
dy/dt = vy
dvx/dt = x + 2*vy - m1*(x+mu)/d1 - mu*(x-m1)/d2
dvy/dt = y - 2*vx - m1*y/d1 - mu*y/d2
x(0) = 0.994
y(0) = 0
vx(0) = 0
vy(0) = -2.00158510637908252240537862224"""
BLASIUS = """df/dt = g
dg/dt = h
dh/dt = -f*h/2
f(0) = 0
g(0) = 0
h(0) = 0.332057336215196"""
SIR = """R0 = 2
ds/dt = -R0*s*i
di/dt = R0*s*i - i
dr/dt = i
s(0) = 1 - 1e-7
i(0) = 1e-7
r(0) = 0"""
STEP = """zeta = 0.5
dx/dt = v
dv/dt = 1 - x - 2*zeta*v
x(0) = 0
v(0) = 0"""
CHAIN = """la = 0.5
lb = 0.1
da/dt = -la*a
db/dt = la*a - lb*b
a(0) = 1
b(0) = 0"""
PENDULUM = """dth/dt = w
dw/dt = -sin(th)
th(0) = pi/2
w(0) = 0"""

SLEEP = "group,value\n" + "\n".join(
    f"{g},{x}"
    for g, row in (
        ("drug 1", (0.7, -1.6, -0.2, -1.2, -0.1, 3.4, 3.7, 0.8, 0.0, 2.0)),
        ("drug 2", (1.9, 0.8, 1.1, 0.1, -0.1, 4.4, 5.5, 1.6, 4.6, 3.4)),
    )
    for x in row
)
PLANTS = "group,value\n" + "\n".join(
    f"{g},{x}"
    for g, row in (
        ("ctrl", (4.17, 5.58, 5.18, 6.11, 4.50, 4.61, 5.17, 4.53, 5.33, 5.14)),
        ("trt1", (4.81, 4.17, 4.41, 3.59, 5.87, 3.83, 6.03, 4.89, 4.32, 4.69)),
        ("trt2", (6.31, 5.12, 5.54, 5.50, 5.37, 5.29, 4.92, 6.15, 5.80, 5.26)),
    )
    for x in row
)


@dataclass(frozen=True)
class Case:
    id: str
    field: str
    title: str
    tool: str
    args: dict[str, Any]
    output: str  # path of the number in the result of the tool
    reference: float
    unit: str
    tolerance_pct: float
    basis: Basis
    source: str
    limits: str  # what this case does not show
    kind: str = "textbook"
    slow: bool = False


def _ode(text: str, end: float) -> dict[str, Any]:
    return {"model": text, "end": end}


CASES = (
    Case("arenstorf", "aerospace engineering", "Periodic orbit of a spacecraft between Earth and "
         "Moon: position after one period", "lab.model", _ode(ARENSTORF, 17.0652165601579625589),
         "x", 0.994, "Earth-Moon distances", 0.1, "published value",
         "Hairer, Nørsett and Wanner, Solving Ordinary Differential Equations I, section II.0",
         "circular restricted three-body problem: no Sun, no thrust"),
    Case("propeller_thrust", "aerospace engineering", "Thrust coefficient of a 10 × 7 inch "
         "propeller at rest, 4409 rpm", "flight.propeller",
         {"diameter_in": 10, "pitch_in": 7, "rpm": 4409, "stations": APC_10X7},
         "static.CT", 0.105, "", 10, "measurement", UIUC,
         "one propeller family; slow-flyer blades and the 19 × 12 are off by 20 % and more "
         "(docs/flight.md)", "dataset"),
    Case("propeller_power", "aerospace engineering", "Power coefficient of the same propeller",
         "flight.propeller",
         {"diameter_in": 10, "pitch_in": 7, "rpm": 4409, "stations": APC_10X7},
         "static.CP", 0.0533, "", 10, "measurement", UIUC, "as above", "dataset"),
    Case("brayton", "energy engineering", "Efficiency of an ideal gas turbine cycle, pressure "
         "ratio 8", "flight.brayton", {"eta_compressor": 1, "eta_turbine": 1}, "efficiency", 0.448,
         "", 0.5, "published value", "Çengel and Boles, Thermodynamics, simple ideal Brayton "
         "cycle with constant specific heats",
         "cold air: with real specific heats the same cycle reaches 42.6 %"),
    Case("blasius", "fluid mechanics", "Boundary layer on a flat plate: stream function at "
         "η = 10", "lab.model", _ode(BLASIUS, 10), "f", 8.27921, "", 0.05, "published value",
         "Howarth 1938; Schlichting, Boundary-Layer Theory (displacement 1.7208)",
         "laminar flow without a pressure gradient"),
    Case("robertson", "chemistry", "Three reactions with very different speeds: second substance "
         "after 40 s", "lab.model", _ode(ROBERTSON, 40), "b", 9.1855e-6, "", 0.1,
         "published value", "Robertson 1966; Hairer and Wanner, Solving Ordinary Differential "
         "Equations II, section IV.10", "constant temperature, ideal mixing"),
    Case("epidemic", "biology", "Share of a population that is infected in the end, R0 = 2",
         "lab.model", _ode(SIR, 100), "r", 0.79681, "", 0.05, "closed form",
         "Kermack and McKendrick 1927: r = 1 − exp(−R0·r)", "even mixing, no births, no measures"),
    Case("decay_chain", "physics", "Radioactive chain: second nuclide after 5 time units",
         "lab.model", _ode(CHAIN, 5), "b", 0.655557, "", 0.01, "closed form", "Bateman 1910",
         "two members"),
    Case("pendulum", "physics", "Pendulum let go at 90°: speed after a quarter of its period",
         "lab.model", _ode(PENDULUM, 1.8540746773013719), "w", -1.4142136, "", 0.01, "closed form",
         "period 4·K(sin 45°) = 7.4163 (complete elliptic integral); energy gives √2",
         "no friction"),
    Case("step_response", "control engineering", "Overshoot of a second-order system with damping "
         "0.5", "lab.model", {"model": STEP, "end": 12, "points": 2000}, "x.most", 1.163034, "",
         0.01, "closed form", "Ogata, Modern Control Engineering: 1 + exp(−πζ/√(1−ζ²))",
         "linear system"),
    Case("nafems_le1", "structural engineering", "Elliptic membrane, stress at point D",
         "forge.fea", {"template": "nafems_le1", "convergence": False}, "reference.computed", 92.7,
         "MPa", 3, "published value", "NAFEMS, The Standard NAFEMS Benchmarks, LE1",
         "linear elastic, small movement", "benchmark", slow=True),
    Case("cantilever", "structural engineering", "Deflection of a cantilever with an end load",
         "science.simulate_structural",
         {"name": "cantilever",
          "nodes": [{"id": "n1", "x": 0, "y": 0}, {"id": "n2", "x": 2, "y": 0}],
          "materials": [{"id": "steel", "elastic_modulus": 2e11}],
          "sections": [{"id": "s", "area": 0.005, "second_moment": 8e-6}],
          "elements": [{"id": "e1", "type": "beam", "start": "n1", "end": "n2",
                        "material": "steel", "section": "s"}],
          "supports": [{"node": "n1", "ux": True, "uy": True, "rz": True}],
          "point_loads": [{"node": "n2", "fy": -10000}]},
         "displacements.n2.uy", -0.0166667, "m", 0.01, "closed form",
         "F·L³/3EI, any strength of materials text",
         "slender beam, no shear"),
    Case("power_screw", "mechanical engineering", "Torque to raise 6.4 kN with a 32 × 4 mm "
         "two-start screw and collar", "actuator.lead_screw",
         {"major_mm": 32, "pitch_mm": 4, "starts": 2, "force_n": 6400, "friction": 0.08,
          "thread_half_angle_deg": 0, "collar_mm": 40, "collar_friction": 0.08},
         "raise_nm", 26.18, "N·m", 0.2, "published value",
         "Shigley's Mechanical Engineering Design, example 8-1", "friction must be known"),
    Case("impact", "mechanical engineering", "Force of a 20 mm steel ball at 1 m/s on a steel "
         "plate 200 × 200 × 8 mm", "protect.strike",
         {"drop_m": 0.050986, "ball": "steel_hard", "ball_mm": 10}, "force_n", 1390, "N", 5,
         "published value", "Karas 1939, as given in Goldsmith, Impact",
         "elastic; read from a published curve, so the reference itself is only known to some %"),
    Case("puma", "robotics", "Height of the hand of a Puma 560 in a given posture",
         "robot.kinematics",
         {"robot": {"model": "puma560"},
          "q": [28.669769, 91.034699, 63.182505, -62.977873, -45.798514, 85.612143]},
         "position_m.2", 0.7235752389, "m", 0.001, "published value",
         "Corke, Robotics Toolbox for Python 1.4.4, run separately", "rigid links", "benchmark"),
    Case("pt100", "electrical engineering", "Resistance of a Pt100 at 100 °C",
         "sensor.environment", {"quantity": "rtd", "temperature_c": 100}, "ohm", 138.51, "Ω", 0.02,
         "published value", "IEC 60751, table for Pt100", "the ideal curve, not one sensor",
         "standard"),
    Case("clearance", "electrical engineering", "Clearance for 230 V mains, category II, "
         "degree 2", "protect.spacing", {"working_v": 230}, "clearance_mm", 1.5, "mm", 0.1,
         "published value", "IEC 60664-1, impulse 2500 V", "basic insulation at sea level",
         "standard"),
    Case("thermocouple", "electronics", "Voltage of a type K thermocouple at 100 °C",
         "sensor.environment",
         {"quantity": "thermocouple", "temperature_c": 100, "cold_junction_c": 0}, "mv", 4.096,
         "mV", 0.05, "published value", "NIST ITS-90 table, type K", "the ideal curve",
         "standard"),
    Case("free_space", "telecommunications", "Loss of a 2.44 GHz link over 100 m of free space",
         "headset.radio", {"link": "ble", "place": "free", "distance_m": 100}, "path_db", 80.196,
         "dB", 0.05, "closed form", "Friis 1946: 20·log10(4πd/λ)", "no ground, no walls"),
    Case("slab", "optical engineering", "Light through a scattering sheet of optical depth 2",
         "light.diffuser",
         {"thick_mm": 2, "scatter_per_mm": 0.9, "forward": 0.75, "absorb_per_m": 100, "index": 1},
         "through_straight_on", 0.66096, "", 1.5, "published value",
         "van de Hulst, Multiple Light Scattering, table 35",
         "same index inside and outside; random rays, so it scatters by some 0.3 %"),
    Case("heat_index", "biomedical engineering", "Heat index at 90 °F and 70 % humidity",
         "headset.surroundings", {"temperature_c": 32.2222, "humidity": 70}, "readings.0.value",
         41.1, "°C", 1.5, "published value", "US National Weather Service heat index chart: 106 °F",
         "in the shade, light wind, a person in light work", "standard"),
    Case("sleep_data", "mathematics", "Two sleeping drugs: p value of the Welch test",
         "testlab.compare", {"csv": SLEEP}, "p", 0.07939, "", 0.05, "published value",
         "Student 1908; help page of t.test in R", "groups taken as independent", "dataset"),
    Case("plant_growth", "mathematics", "Plant yield under three treatments: F of the Welch "
         "analysis", "testlab.compare", {"csv": PLANTS}, "f", 5.181, "", 0.05, "published value",
         "Dobson 1983; PlantGrowth and oneway.test in R", "normal scatter in each group",
         "dataset"),
    Case("melt_pipe", "chemical engineering", "Pressure loss of a melt that follows Newton in a "
         "pipe", "lab.model",
         {"model": "eta = 100\nq = 1e-6\nr = 0.001\nl = 0.02\ndp = 8*eta*q*l/(pi*r^4)\n"
                   "bar = dp/1e5"},
         "bar", 50.9296, "bar", 0.01, "closed form", "Hagen-Poiseuille",
         "checks the equation solver, not a polymer"),
    Case("necking", "materials science", "Hardening exponent read from a tensile curve with "
         "σ = 600·ε^0.2", "testlab.tensile", {"csv": "@hollomon"}, "n", 0.2, "", 2.5,
         "closed form", "Considère 1885: necking starts at ε = n", "a curve without scatter"),
    Case("warming", "earth and climate", "Effective temperature of the Earth",
         "earth.energy_balance", {"co2_ratio": 2.0}, "effective_temperature_k", 254.58, "K", 0.05,
         "closed form", "Stefan-Boltzmann with 1361 W/m² and albedo 0.3",
         "one temperature for the whole planet"),
    Case("co2", "earth and climate", "Forcing of twice the CO₂", "earth.energy_balance",
         {"co2_ratio": 2.0}, "inputs.forcing_w_m2", 3.708, "W/m²", 0.1, "published value",
         "Myhre et al. 1998: 5.35·ln 2", "simplified expression; newer values are near 3.9",
         "paper"),
)  # fmt: skip


def hollomon() -> str:
    """Engineering curve of a metal with true stress 600·ε^0.2 up to necking at ε = 0.2."""
    out = ["strain (mm/mm),stress (MPa)", "0,0"]
    start = (600 / 200_000) ** (1 / 0.8)  # where the elastic line meets the curve
    for i in range(1, 21):
        e = start * i / 20
        out.append(f"{math.expm1(e):.8g},{200_000 * e / math.exp(e):.8g}")
    for i in range(1, 300):
        e = start + (0.23 - start) * i / 299
        out.append(f"{math.expm1(e):.8g},{600 * e**0.2 / math.exp(e):.8g}")
    return "\n".join(out)


def fields() -> list[str]:
    return sorted({c.field for c in CASES})


def judge(case: Case, value: float | None, error: str = "") -> dict[str, Any]:
    """The row of the report."""
    row: dict[str, Any] = {
        "id": case.id, "field": case.field, "title": case.title, "tool": case.tool,
        "reference": case.reference, "unit": case.unit, "basis": case.basis, "source": case.source,
        "kind": case.kind, "limits": case.limits, "tolerance_pct": case.tolerance_pct,
        "value": value, "absolute": None, "relative_pct": None, "passed": None, "error": error,
    }  # fmt: skip
    if value is not None:
        off = value - case.reference
        row |= {"absolute": off, "relative_pct": 100 * off / abs(case.reference),
                "passed": abs(off) <= case.tolerance_pct / 100 * abs(case.reference)}  # fmt: skip
    return row
