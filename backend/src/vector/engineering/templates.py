"""Built-in engineering model templates for the Day 15 test domains.

Each template is a standard textbook model with its inputs, definitions, optional dynamics,
metrics, explicit assumptions (with validity conditions where one can be checked) and
consistency cross-checks between its algebraic results and its simulation. Templates supply
equations only: every input value (mass, stiffness, material properties, prices...) must come
from the problem specification; a template never supplies a number for one.

These are educational models for simple systems. They are not design codes and do not cover
safety factors, standards, fatigue, buckling, failure modes or manufacturing.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from vector.engineering.spec import Assumption, Condition, Definition, Dynamics, Metric, StateDef


@dataclass(frozen=True)
class Input:
    name: str
    unit: str
    description: str
    required: bool = True  # False: only some definitions need it


@dataclass(frozen=True)
class CrossCheck:
    """At the end of a long enough simulation, ``metric`` should equal ``definition``:
    checked when the horizon exceeds ``factor`` x ``timescale`` (a definition)."""

    metric: str
    definition: str
    timescale: str
    factor: float
    scale_metric: str  # tolerance = rel x max(|expected|, |scale_metric|)
    rel: float = 1e-2
    description: str = ""


@dataclass(frozen=True)
class Template:
    name: str
    domain: str
    description: str
    inputs: tuple[Input, ...]
    definitions: tuple[Definition, ...]
    dynamics: Dynamics | None = None
    metrics: tuple[Metric, ...] = ()
    assumptions: tuple[Assumption, ...] = ()
    cross_checks: tuple[CrossCheck, ...] = ()
    limitations: tuple[str, ...] = field(default_factory=tuple)


def _d(name: str, expression: str, unit: str, description: str) -> Definition:
    return Definition(name=name, expression=expression, unit=unit, description=description)


def _a(
    aid: str, text: str, category: str = "modelling", validity: Condition | None = None
) -> Assumption:
    return Assumption.model_validate(
        {"id": aid, "text": text, "category": category, "validity": validity}
    )


MASS_SPRING_DAMPER = Template(
    name="mass_spring_damper",
    domain="mechanical_vibration",
    description="Single-degree-of-freedom mass-spring-damper under a constant force: "
    "m x'' + c x' + k x = F",
    inputs=(
        Input("m", "kg", "mass"),
        Input("k", "N/m", "spring stiffness"),
        Input("c", "N*s/m", "viscous damping coefficient"),
        Input("F", "N", "constant applied force (0 for free vibration)"),
        Input("x0", "m", "initial displacement"),
        Input("v0", "m/s", "initial velocity"),
    ),
    definitions=(
        _d("omega_n", "sqrt(k/m)", "rad/s", "undamped natural frequency"),
        _d("f_n", "omega_n/(2*pi)", "Hz", "undamped natural frequency"),
        _d("zeta", "c/(2*sqrt(k*m))", "1", "damping ratio"),
        _d("static_deflection", "F/k", "m", "static deflection under F"),
        _d(
            "settling_time_estimate",
            "4/(zeta*omega_n)",
            "s",
            "2 % settling-time estimate 4/(zeta omega_n) (underdamped approximation)",
        ),
    ),
    dynamics=Dynamics(
        states=[
            StateDef(name="x", initial="x0", unit="m"),
            StateDef(name="v", initial="v0", unit="m/s"),
        ],
        equations={"x": "v", "v": "(F - c*v - k*x)/m"},
    ),
    metrics=(
        Metric(
            name="max_displacement",
            state="x",
            statistic="max_abs",
            unit="m",
            description="largest |x| over the simulated span",
        ),
        Metric(
            name="final_displacement",
            state="x",
            statistic="final",
            unit="m",
            description="x at the end of the simulated span",
        ),
        Metric(
            name="max_velocity",
            state="v",
            statistic="max_abs",
            unit="m/s",
            description="largest |v| over the simulated span",
        ),
    ),
    assumptions=(
        _a("MSD-1", "The spring is linear (Hooke's law) over the whole motion."),
        _a("MSD-2", "Damping is linear viscous (force proportional to velocity)."),
        _a(
            "MSD-3",
            "The system is a single rigid mass with one degree of freedom.",
            "simplification",
        ),
        _a(
            "MSD-4", "The applied force is constant over the simulated span.", "operating_condition"
        ),
        _a(
            "MSD-5",
            "The settling-time estimate 4/(zeta omega_n) applies to underdamped systems "
            "(0 < zeta < 1).",
            "modelling",
            Condition(quantity="zeta", operator="<", value=1.0),
        ),
    ),
    cross_checks=(
        CrossCheck(
            metric="final_displacement",
            definition="static_deflection",
            timescale="settling_time_estimate",
            factor=3.0,
            scale_metric="max_displacement",
            description="after several settling times the simulated displacement should equal "
            "the static deflection F/k",
        ),
    ),
    limitations=(
        "no nonlinearity, friction, impact, fatigue or multi-degree-of-freedom behaviour",
    ),
)

LUMPED_THERMAL = Template(
    name="lumped_thermal",
    domain="thermal",
    description="Lumped-capacitance body with convection and constant heat input: "
    "m cp dT/dt = Q - h A (T - T_inf)",
    inputs=(
        Input("m", "kg", "mass of the body"),
        Input("cp", "J/(kg*K)", "specific heat capacity"),
        Input("h", "W/(m^2*K)", "convective heat-transfer coefficient"),
        Input("A", "m^2", "surface area"),
        Input("T_inf", "K", "ambient temperature"),
        Input("T0", "K", "initial temperature"),
        Input("Q", "W", "constant heat input (0 for pure cooling)"),
        Input("k_s", "W/(m*K)", "thermal conductivity of the body (Biot check)", False),
        Input("L_c", "m", "characteristic length V/A (Biot check)", False),
    ),
    definitions=(
        _d("C_th", "m*cp", "J/K", "heat capacity"),
        _d("R_th", "1/(h*A)", "K/W", "convective thermal resistance"),
        _d("tau", "m*cp/(h*A)", "s", "thermal time constant"),
        _d("T_steady", "T_inf + Q/(h*A)", "K", "steady-state temperature"),
        _d("Biot", "h*L_c/k_s", "1", "Biot number"),
    ),
    dynamics=Dynamics(
        states=[StateDef(name="T", initial="T0", unit="K")],
        equations={"T": "(Q - h*A*(T - T_inf))/(m*cp)"},
    ),
    metrics=(
        Metric(
            name="final_temperature",
            state="T",
            statistic="final",
            unit="K",
            description="T at the end of the simulated span",
        ),
        Metric(
            name="max_temperature",
            state="T",
            statistic="max",
            unit="K",
            description="highest T over the simulated span",
        ),
        Metric(
            name="min_temperature",
            state="T",
            statistic="min",
            unit="K",
            description="lowest T over the simulated span",
        ),
    ),
    assumptions=(
        _a(
            "LT-1",
            "The body has a uniform temperature (lumped capacitance); valid for Biot < 0.1.",
            "modelling",
            Condition(quantity="Biot", operator="<", value=0.1),
        ),
        _a("LT-2", "Material properties and the convection coefficient are constant.", "parameter"),
        _a("LT-3", "Heat input and ambient temperature are constant.", "operating_condition"),
        _a("LT-4", "Radiation and phase change are neglected.", "simplification"),
    ),
    cross_checks=(
        CrossCheck(
            metric="final_temperature",
            definition="T_steady",
            timescale="tau",
            factor=7.0,
            scale_metric="max_temperature",
            rel=1e-3,
            description="after about seven time constants the simulated temperature should "
            "equal the steady-state temperature",
        ),
    ),
    limitations=(
        "no spatial temperature gradients, radiation or temperature-dependent properties",
    ),
)

AXIAL_MEMBER = Template(
    name="axial_member",
    domain="mechanical",
    description="Prismatic member under a static axial load: stress, strain, elongation",
    inputs=(
        Input("F", "N", "axial load (tension positive)"),
        Input("A", "m^2", "cross-sectional area"),
        Input("L", "m", "length"),
        Input("E", "Pa", "Young's modulus of the material (supplied data)"),
        Input("sigma_y", "Pa", "yield strength of the material (supplied data)"),
    ),
    definitions=(
        _d("stress", "F/A", "Pa", "axial normal stress"),
        _d("strain", "stress/E", "1", "axial strain"),
        _d("elongation", "F*L/(A*E)", "m", "change in length"),
        _d("yield_ratio", "sigma_y/abs(stress)", "1", "yield strength / |stress|"),
    ),
    assumptions=(
        _a(
            "AX-1",
            "The material is linear elastic: the stress stays below the yield strength.",
            "modelling",
            Condition(quantity="yield_ratio", operator=">", value=1.0),
        ),
        _a(
            "AX-2",
            "The member is prismatic and the load is static, axial and centred.",
            "simplification",
        ),
        _a("AX-3", "Buckling of members in compression is not analysed.", "simplification"),
    ),
    limitations=(
        "an educational stress calculation, not a structural design check: no buckling, "
        "fatigue, connections, stress concentrations, load factors or design codes",
    ),
)

ENERGY_USE = Template(
    name="energy_use",
    domain="energy",
    description="Energy use of a device delivering constant useful power at a constant "
    "efficiency; cost only from a supplied price",
    inputs=(
        Input("P_out", "W", "useful output power"),
        Input("eta", "1", "efficiency (0-1)"),
        Input("hours", "h/day", "operating hours per day"),
        Input("days", "day", "operating days"),
        Input("price", "currency/kWh", "energy price (supplied data only)", False),
    ),
    definitions=(
        _d("P_in", "P_out/eta", "W", "input power"),
        _d("energy_in_kwh", "P_in*hours*days/1000", "kWh", "energy consumed"),
        _d("useful_kwh", "P_out*hours*days/1000", "kWh", "useful energy delivered"),
        _d("loss_kwh", "energy_in_kwh - useful_kwh", "kWh", "energy lost"),
        _d("energy_cost", "energy_in_kwh*price", "currency", "energy cost at the supplied price"),
    ),
    assumptions=(
        _a(
            "EU-1",
            "Efficiency is a fraction between 0 and 1 and constant over the load.",
            "parameter",
            Condition(quantity="eta", operator="between", value=1e-9, upper=1.0),
        ),
        _a(
            "EU-2", "Output power and operating time are constant as stated.", "operating_condition"
        ),
        _a("EU-3", "Standby, start-up and part-load losses are neglected.", "simplification"),
    ),
    limitations=("no tariffs, time-of-use pricing, degradation or lifetime costs",),
)

TEMPLATES: dict[str, Template] = {
    t.name: t for t in (MASS_SPRING_DAMPER, LUMPED_THERMAL, AXIAL_MEMBER, ENERGY_USE)
}
