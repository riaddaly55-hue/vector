"""The 13-step feasibility analysis, five classes, and the principle models per category."""

from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, Literal

Evidence = Literal["computed", "reference", "assumed", "input"]

CLASSES = ("established", "difficult", "breakthrough", "unknown", "inconsistent")
CLASS_LABEL = {
    "established": "Established",
    "difficult": "Difficult but feasible",
    "breakthrough": "Requires a technological breakthrough",
    "unknown": "Unknown",
    "inconsistent": "Inconsistent with established physical laws",
}
# worst-first ordering used to combine requirements (an unknown outranks a solvable gap)
_RANK = {"established": 0, "difficult": 1, "unknown": 2, "breakthrough": 3, "inconsistent": 4}

STEPS = (
    "Physical principles",
    "Required subsystems",
    "Energy requirements",
    "Power requirements",
    "Mass estimate",
    "Thrust",
    "Heat generation and dissipation",
    "Materials",
    "Nearest real technology",
    "Classification",
    "Research gaps",
    "Alternative approaches",
    "References",
)

CATEGORIES = {
    "power_source": "Compact power source",
    "flight": "Personal flight",
    "protective": "Protective self-healing material",
    "adhesive_fibre": "Smart adhesive fibre",
    "display": "Mid-air (holographic) display",
}

_KEYWORDS: dict[str, tuple[str, ...]] = {
    "power_source": (
        "fusion",
        "reactor",
        "power source",
        "power core",
        "energy core",
        "battery",
        "generator",
        "اندماج",
        "مفاعل",
        "مصدر طاقة",
        "بطارية",
    ),
    "flight": (
        "flight",
        "fly",
        "flying",
        "jetpack",
        "jet pack",
        "hover",
        "levitat",
        "thruster",
        "طيران",
        "يطير",
        "تحليق",
        "نفاث",
    ),
    "protective": (
        "armour",
        "armor",
        "self-healing",
        "self healing",
        "protective",
        "درع",
        "ذاتي الإصلاح",
        "واقي",
    ),
    "adhesive_fibre": (
        "adhesive",
        "fibre",
        "fiber",
        "silk",
        "gecko",
        "sticky",
        "لاصق",
        "ألياف",
        "حرير",
    ),
    "display": (
        "hologram",
        "holographic",
        "display",
        "projection",
        "floating image",
        "هولوغرام",
        "هولوغرافي",
        "شاشة",
    ),
}

REFERENCES: dict[str, tuple[str, str | None]] = {
    "lawson1957": (
        "J. D. Lawson, Some criteria for a power producing thermonuclear reactor, "
        "Proc. Phys. Soc. B 70, 6 (1957)",
        "10.1088/0370-1301/70/1/303",
    ),
    "boschhale1992": (
        "H.-S. Bosch, G. M. Hale, Improved formulas for fusion cross-sections and "
        "thermal reactivities, Nucl. Fusion 32, 611 (1992)",
        "10.1088/0029-5515/32/4/I07",
    ),
    "iter1999": ("ITER Physics Basis, Nucl. Fusion 39, 2137 (1999)", "10.1088/0029-5515/39/12/301"),
    "nif2024": (
        "H. Abu-Shawareb et al., Achievement of target gain larger than unity in an "
        "inertial fusion experiment, Phys. Rev. Lett. 132, 065102 (2024)",
        "10.1103/PhysRevLett.132.065102",
    ),
    "tarascon2001": (
        "J.-M. Tarascon, M. Armand, Issues and challenges facing rechargeable "
        "lithium batteries, Nature 414, 359 (2001)",
        "10.1038/35104644",
    ),
    "incropera": (
        "F. P. Incropera et al., Fundamentals of Heat and Mass Transfer, Wiley "
        "(radiation; pool-boiling critical heat flux of water)",
        None,
    ),
    "leishman": (
        "J. G. Leishman, Principles of Helicopter Aerodynamics, 2nd ed., Cambridge "
        "University Press (2006) (momentum theory, figure of merit)",
        None,
    ),
    "white2001": (
        "S. R. White et al., Autonomic healing of polymer composites, Nature 409, 794 (2001)",
        "10.1038/35057232",
    ),
    "toohey2007": (
        "K. S. Toohey et al., Self-healing materials with microvascular networks, "
        "Nature Materials 6, 581 (2007)",
        "10.1038/nmat1934",
    ),
    "autumn2000": (
        "K. Autumn et al., Adhesive force of a single gecko foot-hair, Nature 405, 681 (2000)",
        "10.1038/35015073",
    ),
    "autumn2002": (
        "K. Autumn et al., Evidence for van der Waals adhesion in gecko setae, PNAS 99, "
        "12252 (2002)",
        "10.1073/pnas.192252799",
    ),
    "gosline1999": (
        "J. M. Gosline et al., The mechanical design of spider silks: from fibroin "
        "sequence to mechanical function, J. Exp. Biol. 202, 3295 (1999)",
        "10.1242/jeb.202.23.3295",
    ),
    "smalley2018": (
        "D. E. Smalley et al., A photophoretic-trap volumetric display, Nature 553, 486 (2018)",
        "10.1038/nature25176",
    ),
    "hirayama2019": (
        "R. Hirayama et al., A volumetric display for visual, tactile and audio "
        "presentation using acoustic trapping, Nature 575, 320 (2019)",
        "10.1038/s41586-019-1739-5",
    ),
    "goodman": (
        "J. W. Goodman, Introduction to Fourier Optics, Roberts & Co. (grating equation, "
        "space-bandwidth product)",
        None,
    ),
}

G = 9.80665
RHO_AIR = 1.225
SIGMA = 5.670374419e-8
MEV = 1.602176634e-13
KEV = 1.602176634e-16
AMU = 1.66053906660e-27
MU0 = 1.25663706212e-6


# physical bounds per parameter: (lowest allowed, highest allowed, lowest is exclusive)
_BOUNDS: dict[str, tuple[float, float, bool]] = {
    "efficiency": (0, 1, True),
    "figure_of_merit": (0, 1, True),
    "drive_efficiency": (0, 1, True),
    "beta": (0, 1, True),
    "heal_efficiency": (0, 1, True),
    "free_space": (0, 1, False),
    "view_angle_deg": (0, 179, True),
    "wavelength_nm": (100, 20000, False),
    "plasma_keV": (0.1, 1000, False),
    "surface_K": (100, 5000, False),
}
_POSITIVE = (0.0, 1e12, True)


class ParameterError(ValueError):
    """A parameter outside its physical range."""


def _sig(x: float, n: int = 4) -> float:
    if x == 0 or not math.isfinite(x):
        return x
    return round(x, -math.floor(math.log10(abs(x))) + (n - 1))


def classify_ratio(ratio: float) -> str:
    """Need ÷ state of the art: ≤ 1 established, ≤ 3 difficult, otherwise a breakthrough."""
    if not math.isfinite(ratio) or ratio < 0:
        return "unknown"
    if ratio <= 1.0:
        return "established"
    if ratio <= 3.0:
        return "difficult"
    return "breakthrough"


@dataclass
class _B:
    params: dict[str, float]
    steps: dict[int, dict[str, list[Any]]] = field(
        default_factory=lambda: {i: {"values": [], "notes": []} for i in range(1, 14)}
    )
    requirements: list[dict[str, Any]] = field(default_factory=list)
    options: list[dict[str, Any]] = field(default_factory=list)
    refs: list[str] = field(default_factory=list)
    used: set[str] = field(default_factory=set)

    def p(self, step: int, key: str, default: float, unit: str, label: str) -> float:
        """A parameter: the caller's value (input) or the stated default (assumed)."""
        self.used.add(key)
        given = key in self.params
        v = float(self.params[key]) if given else default
        lo, hi, open_lo = _BOUNDS.get(key, _POSITIVE)
        if not math.isfinite(v) or v > hi or v < lo or (open_lo and v == lo):
            raise ParameterError(f"{key} must be in {'(' if open_lo else '['}{lo:g}, {hi:g}]")
        self.v(step, label, v, unit, "input" if given else "assumed", note=f"parameter {key}")
        return v

    def v(
        self,
        step: int,
        name: str,
        value: float,
        unit: str,
        ev: Evidence,
        ref: str | None = None,
        note: str = "",
    ) -> float:
        if ref:
            self.cite(ref)
        self.steps[step]["values"].append(
            {
                "name": name,
                "value": _sig(value),
                "unit": unit,
                "evidence": ev,
                "ref": ref,
                "note": note,
            }
        )
        return value

    def n(self, step: int, text: str) -> None:
        self.steps[step]["notes"].append(text)

    def cite(self, key: str) -> None:
        if key not in self.refs:
            self.refs.append(key)

    def req(
        self,
        name: str,
        need: float,
        available: float,
        unit: str,
        basis: str,
        ref: str | None = None,
        cls: str | None = None,
    ) -> None:
        ratio = need / available if available > 0 and math.isfinite(need) else math.nan
        if ref:
            self.cite(ref)
        self.requirements.append(
            {
                "name": name,
                "need": _sig(need) if math.isfinite(need) else None,
                "available": _sig(available),
                "unit": unit,
                "ratio": _sig(ratio, 3) if math.isfinite(ratio) else None,
                "class": cls or classify_ratio(ratio),
                "reason": None
                if math.isfinite(ratio)
                else (
                    "not modelled"
                    if not math.isfinite(need)
                    else "excluded by physics"
                    if cls == "inconsistent"
                    else "no available technology"
                ),
                "basis": basis,
                "ref": ref,
            }
        )

    def opt(self, name: str, cls: str, summary: str) -> None:
        self.options.append(
            {"name": name, "class": cls, "label": CLASS_LABEL[cls], "summary": summary}
        )


# ---- principle models ---------------------------------------------------------------------


def _power_source(b: _B) -> dict[str, float]:
    p_e = b.p(4, "power_w", 1.0e6, "W", "Electrical output")
    vol_l = b.p(5, "volume_l", 0.5, "L", "Device volume (palm-sized)")
    budget = b.p(5, "mass_kg", 1.0, "kg", "Hand-held mass budget")
    hours = b.p(3, "runtime_h", 1.0, "h", "Runtime")
    eff = b.p(4, "efficiency", 0.3, "", "Fusion-to-electric conversion efficiency")
    t_kev = b.p(4, "plasma_keV", 15.0, "keV", "Plasma temperature")
    beta = b.p(4, "beta", 0.05, "", "Plasma beta (plasma / magnetic pressure)")
    t_surf = b.p(7, "surface_K", 600.0, "K", "Radiator surface temperature")
    b.n(
        1,
        "Deuterium-tritium fusion: D + T → He-4 (3.5 MeV) + n (14.1 MeV), 17.6 MeV per "
        "reaction; a reactor needs the Lawson condition (density × temperature × energy "
        "confinement time) for ignition.",
    )
    b.cite("lawson1957")
    b.n(
        2,
        "Fuel supply; plasma confinement (magnetic field); heating; neutron shield and "
        "blanket; power conversion; heat rejection; controls.",
    )
    e = b.v(3, "Energy delivered", p_e * hours * 3600, "J", "computed")
    e_react = 17.6 * MEV
    b.v(3, "Energy per D-T reaction", e_react, "J", "reference", "boschhale1992")
    fuel = e / eff / e_react * 5.03 * AMU
    b.v(5, "D-T fuel burned", fuel * 1e6, "mg", "computed")
    li = b.v(
        3,
        "Li-ion cell specific energy",
        250.0,
        "Wh/kg",
        "reference",
        "tarascon2001",
        "order of magnitude for current cells",
    )
    li_mass = b.v(5, "Li-ion mass for the same energy", e / (li * 3600), "kg", "computed")
    p_f = b.v(4, "Fusion power", p_e / eff, "W", "computed")
    vol = vol_l / 1000
    dens = b.v(4, "Required fusion power density", p_f / vol, "W/m³", "computed")
    iter_dens = b.v(
        4,
        "ITER fusion power density (500 MW in ~830 m³)",
        500e6 / 830,
        "W/m³",
        "reference",
        "iter1999",
    )
    sv = b.v(4, "D-T reactivity ⟨σv⟩ at 15 keV", 2.65e-22, "m³/s", "reference", "boschhale1992")
    n = b.v(
        4,
        "Required ion density",
        math.sqrt(4 * dens / (sv * e_react)),
        "m⁻³",
        "computed",
        note="P = n²⟨σv⟩E/4 for a 50:50 D-T mix",
    )
    press = b.v(4, "Plasma pressure 2nkT", 2 * n * t_kev * KEV, "Pa", "computed")
    bfield = b.v(4, "Confining magnetic field", math.sqrt(2 * MU0 * press / beta), "T", "computed")
    tau = b.v(
        4,
        "Required energy confinement time",
        3e21 / (n * t_kev),
        "s",
        "computed",
        note="ignition triple product ≈ 3×10²¹ keV·s/m³",
    )
    r = (3 * vol / (4 * math.pi)) ** (1 / 3)
    area = 4 * math.pi * r * r
    b.v(5, "Equivalent sphere radius", r * 100, "cm", "computed")
    tau_scaled = 3.7 * (r / 2.0) ** 2
    b.v(
        4,
        "Confinement time expected at this size (ITER 3.7 s at a = 2 m, τ ∝ a²)",
        tau_scaled,
        "s",
        "assumed",
        "iter1999",
        "size scaling assumed",
    )
    b.n(6, "Not applicable (no thrust).")
    waste = b.v(7, "Waste heat", p_f - p_e, "W", "computed")
    flux = b.v(7, "Heat flux through the device surface", waste / area, "W/m²", "computed")
    chf = b.v(
        7,
        "Critical heat flux, pool boiling water at 1 atm",
        1.26e6,
        "W/m²",
        "reference",
        "incropera",
    )
    b.v(
        7,
        "Radiator area at the surface temperature (ε = 0.9)",
        waste / (0.9 * SIGMA * t_surf**4),
        "m²",
        "computed",
    )
    wall = b.v(7, "Neutron wall load (80 % of fusion power)", 0.8 * p_f / area, "W/m²", "computed")
    b.v(7, "ITER average neutron wall load", 0.57e6, "W/m²", "reference", "iter1999")
    shield = b.v(
        5,
        "Neutron shield mass (1 m water-equivalent shell)",
        4 / 3 * math.pi * ((r + 1.0) ** 3 - r**3) * 1000,
        "kg",
        "computed",
        note="1 m thickness is an assumed order of magnitude for 14 MeV neutrons",
    )
    b.n(
        8,
        f"First wall at {_sig(wall / 1e6, 3)} MW/m² neutron load; magnets at "
        f"{_sig(bfield, 3)} T (ITER toroidal field 5.3 T); tritium-breeding blanket; "
        "heat exchanger far beyond boiling-water critical heat flux.",
    )
    b.n(
        9,
        "ITER (500 MW fusion, 830 m³ plasma, Q = 10 goal); NIF (target gain > 1 per laser "
        "shot, 2022); lithium-ion packs for compact storage.",
    )
    b.cite("nif2024")
    b.req("Fuel mass for the runtime", fuel, budget, "kg", "vs the mass budget", "boschhale1992")
    b.req("Fusion power density", dens, iter_dens, "W/m³", "vs ITER design", "iter1999")
    b.req("Confining field", bfield, 5.3, "T", "vs ITER toroidal field", "iter1999")
    b.req(
        "Energy confinement time at this size",
        tau,
        tau_scaled,
        "s",
        "vs ITER time scaled by size²",
        "iter1999",
    )
    b.req("Neutron wall load", wall, 0.57e6, "W/m²", "vs ITER average", "iter1999")
    b.req("Surface heat flux", flux, chf, "W/m²", "vs water critical heat flux", "incropera")
    b.req("Neutron shield mass", shield, budget, "kg", "vs the mass budget")
    b.opt(
        "Lithium-ion pack, same energy",
        classify_ratio(li_mass / budget),
        f"{_sig(li_mass, 3)} kg of cells for {_sig(e / 3.6e9, 3)} MWh; 1 kg stores "
        f"{li} Wh (established at that scale).",
    )
    b.opt(
        "Grid-scale fusion plant (ITER class)",
        "difficult",
        "Net-energy magnetic fusion is the subject of large experiments; physics allows it at "
        "metre scale.",
    )
    b.opt(
        "Lower power, longer runtime from batteries",
        "established",
        "A 1 kW, 1 h source is a 4 kg Li-ion pack today.",
    )
    b.n(
        11,
        "Compact confinement at multi-10 T fields; materials surviving > 10 MW/m² neutron "
        "loads; aneutronic fuels (p-B11 needs a much higher triple product); "
        "heat rejection at > 50 MW/m².",
    )
    return {"intensity": min(dens / iter_dens / 1e4, 1.0), "field_T": bfield}


def _flight(b: _B) -> dict[str, float]:
    m_p = b.p(5, "pilot_kg", 80.0, "kg", "Pilot mass")
    m_pack = b.p(5, "pack_kg", 40.0, "kg", "Flight-pack mass budget")
    d = b.p(6, "rotor_m", 0.3, "m", "Fan diameter")
    k = b.p(6, "rotors", 2.0, "", "Number of fans")
    minutes = b.p(3, "flight_min", 10.0, "min", "Flight time")
    fm = b.p(4, "figure_of_merit", 0.7, "", "Figure of merit")
    eta = b.p(4, "drive_efficiency", 0.85, "", "Motor and controller efficiency")
    cell = b.p(3, "battery_wh_kg", 250.0, "Wh/kg", "Battery cell specific energy")
    tsfc = b.p(3, "tsfc", 0.13, "kg/(N·h)", "Small turbojet thrust-specific fuel consumption")
    b.cite("tarascon2001")
    b.n(
        1,
        "Momentum theory: hovering thrust T = ṁ·Δv; ideal induced power P = T^1.5 / √(2ρA) "
        "for disk area A; electric or combustion energy supplies it.",
    )
    b.cite("leishman")
    b.n(
        2,
        "Thrusters (ducted fans or turbojets); energy store; power electronics or fuel system; "
        "attitude control; harness; safety systems.",
    )
    w = b.v(6, "Weight to lift", (m_p + m_pack) * G, "N", "computed")
    b.v(6, "Thrust with 20 % control margin", 1.2 * w, "N", "computed")
    a = b.v(6, "Total disk area", k * math.pi * d * d / 4, "m²", "computed")
    vi = b.v(6, "Induced (downwash) velocity", math.sqrt(w / (2 * RHO_AIR * a)), "m/s", "computed")
    p_ideal = b.v(4, "Ideal hover power", w * vi, "W", "computed", "leishman")
    p_el = b.v(4, "Electrical hover power", p_ideal / fm / eta, "W", "computed")
    e = b.v(3, "Electrical energy for the flight", p_el * minutes * 60, "J", "computed")
    batt = b.v(5, "Battery mass (pack = 0.7 × cell)", e / (cell * 0.7 * 3600), "kg", "computed")
    fuel = b.v(
        5,
        "Turbojet fuel mass",
        1.2 * w * tsfc * minutes / 60,
        "kg",
        "computed",
        note="at the 20 % margin thrust",
    )
    b.v(3, "Kerosene heating value", 43.0, "MJ/kg", "assumed", note="standard lower heating value")
    b.v(7, "Drive losses to dissipate (electric)", p_el * (1 - eta), "W", "computed")
    b.n(
        7,
        "Turbojets reject most of their fuel energy in a hot exhaust jet; the pilot needs "
        "thermal shielding from it.",
    )
    b.n(8, "Carbon-fibre structure, high-energy lithium cells or kerosene, heat-resistant nozzles.")
    b.n(
        9,
        "Turbojet jet packs have flown piloted flights of several minutes; electric "
        "multirotors carry people with large rotors.",
    )
    b.req(
        "Battery mass for the flight (electric, as described)",
        batt,
        m_pack,
        "kg",
        "vs the pack budget",
        "tarascon2001",
    )
    b.req("Turbojet fuel mass", fuel, m_pack, "kg", "vs the pack budget")
    big = 1.5
    a2 = 2 * math.pi * big * big / 4
    p2 = w * math.sqrt(w / (2 * RHO_AIR * a2)) / fm / eta
    batt2 = p2 * minutes * 60 / (cell * 0.7 * 3600)
    b.opt(
        "Small turbojets",
        classify_ratio(fuel / m_pack),
        f"{_sig(fuel, 3)} kg of fuel for {minutes:g} min.",
    )
    b.opt(
        "Electric, two 1.5 m rotors",
        classify_ratio(batt2 / m_pack),
        f"{_sig(p2 / 1000, 3)} kW, {_sig(batt2, 3)} kg of battery: larger disks cut power.",
    )
    b.opt(
        "Electric, as described",
        classify_ratio(batt / m_pack),
        f"{_sig(p_el / 1000, 3)} kW, {_sig(batt, 3)} kg of battery.",
    )
    b.n(
        11,
        "Battery specific energy (pack level); quiet low-downwash thrusters; redundancy for "
        "motor-out; flight controls certified for a person.",
    )
    return {"intensity": min(vi / 100, 1.0), "thrust_N": 1.2 * w}


def _protective(b: _B) -> dict[str, float]:
    m = b.p(3, "impact_kg", 1.0, "kg", "Impacting mass")
    v = b.p(3, "impact_m_s", 10.0, "m/s", "Impact speed")
    area = b.p(5, "area_m2", 0.5, "m²", "Covered area")
    ad = b.p(5, "areal_density", 10.0, "kg/m²", "Panel areal density")
    t_need = b.p(7, "heal_time_s", 60.0, "s", "Required healing time")
    cyc = b.p(8, "heal_cycles", 10.0, "", "Required healing cycles at one site")
    eff = b.p(8, "heal_efficiency", 0.9, "", "Required recovery of fracture toughness")
    b.n(
        1,
        "Energy absorption by fracture, fibre pull-out and plastic work; autonomic healing "
        "by a liquid healing agent released into cracks (microcapsules or microvascular "
        "networks) that polymerises in place.",
    )
    b.n(
        2,
        "Load-bearing laminate; healing agent store and delivery; catalyst; outer wear layer; "
        "attachment to the wearer.",
    )
    e = b.v(3, "Impact energy ½mv²", 0.5 * m * v * v, "J", "computed")
    b.n(4, "Passive material: no power supply (heat-triggered healing would need one).")
    mass = b.v(5, "Panel mass", area * ad, "kg", "computed")
    b.v(5, "Impact energy per kg of panel", e / mass, "J/kg", "computed")
    b.n(6, "Not applicable.")
    ref_eff = b.v(
        8, "Recovered fracture toughness, microcapsules", 0.75, "", "reference", "white2001"
    )
    ref_cyc = b.v(
        8, "Repeated healing cycles, microvascular network", 7.0, "", "reference", "toohey2007"
    )
    ref_t = b.v(
        7,
        "Healing time of room-temperature systems",
        3600.0,
        "s",
        "assumed",
        note="order of magnitude: hours in the cited systems",
    )
    b.n(7, "Healing chemistry is mildly exothermic; no heat problem at these energies.")
    b.n(9, "Laboratory self-healing epoxies; conventional replaceable protective panels.")
    b.req("Healing efficiency", eff, ref_eff, "", "vs microcapsule epoxy", "white2001")
    b.req("Healing cycles", cyc, ref_cyc, "", "vs microvascular network", "toohey2007")
    b.req(
        "Healing speed (1 / healing time)",
        3600 / t_need,
        3600 / ref_t,
        "per hour",
        "vs room-temperature systems",
    )
    b.opt("Replaceable modular panels", "established", "Swap the damaged panel; no healing.")
    b.opt(
        "Microvascular self-healing laminate",
        classify_ratio(cyc / ref_cyc),
        "Repeated healing at a site; hours per cycle.",
    )
    b.opt(
        "Heat-triggered reversible polymers",
        "difficult",
        "Healing on demand with a heater; needs power and time.",
    )
    b.n(
        11,
        "Healing in seconds; full recovery of impact performance; healing many times at "
        "the same site; agent shelf life.",
    )
    return {"intensity": min(e / 1000, 1.0)}


def _adhesive_fibre(b: _B) -> dict[str, float]:
    load = b.p(3, "load_n", 800.0, "N", "Load to hold")
    sf = b.p(8, "safety_factor", 3.0, "", "Safety factor")
    pad = b.p(5, "pad_area_m2", 0.01, "m²", "Available contact-pad area")
    b.n(
        1,
        "A fibre carries load in tension; dry adhesion by van der Waals forces between many "
        "fine contacts (gecko setae), switched on and off by the loading angle.",
    )
    b.cite("autumn2002")
    b.n(
        2,
        "Fibre; attachment pad with micro-structured contacts; release mechanism; spool. "
        "Projecting or launching the fibre is outside VECTOR's safety boundary: this "
        "analysis covers the material and the attachment only.",
    )
    sigma = b.v(8, "Dragline silk tensile strength", 1.1e9, "Pa", "reference", "gosline1999")
    a = b.v(8, "Fibre cross-section needed", load * sf / sigma, "m²", "computed")
    dia = b.v(8, "Single-fibre diameter", 2 * math.sqrt(a / math.pi) * 1000, "mm", "computed")
    b.v(
        5,
        "Fibre mass per metre (density 1300 kg/m³)",
        a * 1300 * 1000,
        "g/m",
        "computed",
        note="silk density assumed 1.3 g/cm³",
    )
    gecko = b.v(
        8, "Gecko whole-foot adhesive stress", 1.0e5, "Pa", "reference", "autumn2000", "≈ 10 N/cm²"
    )
    synth = b.v(
        8,
        "Synthetic dry adhesive stress",
        1.0e4,
        "Pa",
        "assumed",
        note="typical laboratory value on smooth surfaces",
    )
    need_g = b.v(5, "Contact area at gecko adhesion", load * sf / gecko, "m²", "computed")
    need_s = b.v(5, "Contact area at synthetic adhesion", load * sf / synth, "m²", "computed")
    b.n(
        3,
        "Energy: none stored; the fibre's work of fracture limits shock loads (silk toughness "
        "is very high).",
    )
    b.n(4, "Passive; switching adhesion by peel angle needs no power.")
    b.n(6, "Not applicable.")
    b.n(7, "Not significant.")
    b.n(9, "Climbing robots with gecko-inspired pads; high-strength fibres (silk, UHMWPE).")
    b.req("Fibre strength", dia, 2.0, "mm", "vs a 2 mm handleable fibre", "gosline1999")
    b.req("Adhesion with gecko-level contacts", need_g, pad, "m²", "vs the pad area", "autumn2000")
    b.req("Adhesion with today's synthetic contacts", need_s, pad, "m²", "vs the pad area")
    b.opt(
        "Mechanical anchors with a high-strength fibre",
        "established",
        "Proven attachment; no adhesion research.",
    )
    b.opt(
        "Gecko-level synthetic dry adhesive",
        classify_ratio(need_g / pad),
        "Requires synthetic contacts that reach biological adhesion over large areas.",
    )
    b.n(
        11,
        "Large-area synthetic adhesives at gecko stress; durability and contamination; "
        "controlled release.",
    )
    return {"intensity": min(need_s / pad / 30, 1.0), "fibre_mm": dia}


def _display(b: _B) -> dict[str, float]:
    w = b.p(5, "width_m", 0.3, "m", "Image width")
    fov = b.p(8, "view_angle_deg", 90.0, "°", "Full viewing angle")
    lam = b.p(8, "wavelength_nm", 532.0, "nm", "Wavelength")
    fps = b.p(4, "fps", 60.0, "Hz", "Frame rate")
    free = b.p(1, "free_space", 1.0, "", "Image in empty air with no medium (1 = yes)")
    b.n(
        1,
        "Light is seen only where it enters the eye; a point in mid-air glows for every "
        "viewer only if something there scatters or emits light. A hologram reconstructs a "
        "wavefront from a surface; its viewing angle is set by the pixel pitch (grating "
        "equation).",
    )
    b.cite("goodman")
    b.n(
        2,
        "Light modulator or scattering medium; light source; tracking camera for gestures; "
        "renderer; controls.",
    )
    pitch = b.v(
        8,
        "Pixel pitch for the viewing angle",
        lam * 1e-9 / (2 * math.sin(math.radians(fov / 2))) * 1e9,
        "nm",
        "computed",
        "goodman",
    )
    pix = b.v(5, "Pixel count", (w / (pitch * 1e-9)) ** 2, "", "computed")
    b.v(4, "Data rate at 8 bit", pix * fps * 8, "bit/s", "computed")
    slm = b.v(
        8, "Commercial LCOS modulator pitch", 3740.0, "nm", "assumed", note="typical 4K device"
    )
    b.n(3, "Small: the power of a projector-class source.")
    b.n(6, "Not applicable.")
    b.n(7, "Light source and modulator heat, as in a projector.")
    b.n(
        9,
        "Photophoretic-trap volumetric displays; acoustic-trap displays; head-mounted AR; "
        "camera hand tracking (in VECTOR today).",
    )
    b.cite("smalley2018")
    b.cite("hirayama2019")
    b.req(
        "Hologram spatial frequency (1 / pixel pitch)",
        1e6 / pitch,
        1e6 / slm,
        "lines/mm",
        "vs a commercial modulator",
        "goodman",
    )
    if free >= 0.5:
        b.req(
            "Visible image in empty air",
            1.0,
            0.0,
            "",
            "no scatterer or emitter at the image point: the light cannot reach viewers from there",
            None,
            "inconsistent",
        )
    b.req("Gesture control", 1.0, 1.0, "", "camera hand tracking", None, "established")
    b.opt(
        "Head-mounted AR display",
        "established",
        "Image drawn into each eye; gestures by hand tracking.",
    )
    b.opt(
        "Photophoretic-trap volumetric display",
        "difficult",
        "A trapped particle drawn by lasers: real mid-air images, centimetre scale today.",
    )
    b.opt(
        "Acoustic-trap display",
        "difficult",
        "Levitated bead scanned fast: visual, tactile and audio, small volume.",
    )
    b.n(
        11,
        "Sub-micron pitch modulators with ~10¹¹ pixels; fast large-volume trapped-particle "
        "displays.",
    )
    return {"intensity": 0.6, "pitch_nm": pitch}


_MODELS: dict[str, Callable[[_B], dict[str, float]]] = {
    "power_source": _power_source,
    "flight": _flight,
    "protective": _protective,
    "adhesive_fibre": _adhesive_fibre,
    "display": _display,
}


def detect_category(concept: str) -> str | None:
    text = concept.lower()
    best, hits = None, 0
    for cat, words in _KEYWORDS.items():
        h = sum(1 for w in words if w in text)
        if h > hits:
            best, hits = cat, h
    return best


def _worst(classes: list[str]) -> str:
    return max(classes, key=lambda c: _RANK[c]) if classes else "unknown"


def analyze(
    concept: str, category: str | None = None, params: dict[str, float] | None = None
) -> dict[str, Any]:
    """Run the 13 steps on a concept; ``category`` overrides keyword detection."""
    params = dict(params or {})
    cat = category or detect_category(concept)
    b = _B(params)
    render: dict[str, float] = {}
    if cat in _MODELS:
        render = _MODELS[cat](b)
    else:
        cat = None
        b.n(
            1,
            "The analyzer has no principle model for this concept yet; name the category "
            f"({', '.join(CATEGORIES)}) or give the key numbers.",
        )
        b.req("Principle model", math.nan, 1.0, "", "no model for this concept", None, "unknown")
    as_described = _worst([r["class"] for r in b.requirements])
    worst = max(b.requirements, key=lambda r: _RANK[r["class"]]) if b.requirements else None
    best = min([as_described] + [o["class"] for o in b.options], key=lambda c: _RANK[c])
    best_opt = next((o for o in b.options if o["class"] == best), None)
    b.n(
        10,
        f"As described: {CLASS_LABEL[as_described]}"
        + (f", set by '{worst['name']}' ({worst['basis']})." if worst else "."),
    )
    b.n(
        10,
        f"Best known path: {CLASS_LABEL[best]}" + (f" — {best_opt['name']}." if best_opt else "."),
    )
    for r in b.requirements:
        if r["class"] in ("breakthrough", "inconsistent", "unknown"):
            b.n(
                11,
                f"{r['name']}: need {r['need']} {r['unit']}, available {r['available']} "
                f"({r['basis']}).",
            )
    for o in b.options:
        b.n(12, f"{o['name']} — {o['label']}: {o['summary']}")
    refs: list[dict[str, Any]] = []
    for k in b.refs:
        citation, doi = REFERENCES[k]
        refs.append({"key": k, "citation": citation, "doi": doi})
        b.n(13, citation + (f", doi:{doi}" if doi else ""))
    counts: dict[str, int] = {}
    for i in range(1, 14):
        for v in b.steps[i]["values"]:
            counts[v["evidence"]] = counts.get(v["evidence"], 0) + 1
    steps = [{"n": i, "title": STEPS[i - 1], **b.steps[i]} for i in range(1, 14)]
    unused = sorted(set(params) - b.used)
    return {
        "concept": concept,
        "category": cat,
        "category_label": CATEGORIES.get(cat or "", "Unclassified"),
        "steps": steps,
        "requirements": b.requirements,
        "classification": {"class": as_described, "label": CLASS_LABEL[as_described]},
        "best_path": {
            "class": best,
            "label": CLASS_LABEL[best],
            "option": best_opt["name"] if best_opt else None,
        },
        "options": b.options,
        "references": refs,
        "evidence_counts": counts,
        "ignored_params": unused,
        "render": {
            "category": cat,
            "class": as_described,
            **{k: _sig(v, 3) for k, v in render.items()},
        },
        "disclaimer": "Feasibility estimate from first-principles models and cited data; "
        "assumed values are labelled. Concept renders are illustrations, not "
        "validated engineering models.",
    }
