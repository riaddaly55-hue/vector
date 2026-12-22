"""Principle models for large or far-reaching concepts: star-scale structures, planets, antimatter,
wormholes, copied minds and tube trains. Each computes the one number that decides the concept."""

from __future__ import annotations

import math
from typing import Any

G0 = 9.80665
C0 = 299792458.0
GRAV = 6.6743e-11

REFERENCES: dict[str, tuple[str, str | None]] = {
    "dyson1960": (
        "F. J. Dyson, Search for artificial stellar sources of infrared radiation, "
        "Science 131, 1667 (1960)",
        "10.1126/science.131.3414.1667",
    ),
    "jakosky2018": (
        "B. M. Jakosky, C. S. Edwards, Inventory of CO2 available for terraforming Mars, "
        "Nature Astronomy 2, 634 (2018)",
        "10.1038/s41550-018-0529-6",
    ),
    "andresen2010": (
        "G. B. Andresen et al. (ALPHA), Trapped antihydrogen, Nature 468, 673 (2010)",
        "10.1038/nature09610",
    ),
    "morris1988": (
        "M. S. Morris, K. S. Thorne, Wormholes in spacetime and their use for interstellar "
        "travel, Am. J. Phys. 56, 395 (1988)",
        "10.1119/1.15620",
    ),
    "azevedo2009": (
        "F. A. C. Azevedo et al., Equal numbers of neuronal and nonneuronal cells make the human "
        "brain an isometrically scaled-up primate brain, J. Comp. Neurol. 513, 532 (2009)",
        "10.1002/cne.21974",
    ),
    "opgenoord2018": (
        "M. M. J. Opgenoord, P. C. Caplan, Aerodynamic design of the Hyperloop concept, "
        "AIAA Journal 56, 4261 (2018)",
        "10.2514/1.J057103",
    ),
}


def dyson(b: Any) -> None:
    r = b.p(5, "radius_au", 1.0, "AU", "Orbit radius") * 1.496e11
    dens = b.p(5, "areal_density", 0.1, "kg/m²", "Collector mass per area (thin film)")
    b.n(
        1,
        "A star's whole output can be collected only by surrounding it. A solid shell feels no net "
        "pull that would keep it centred, and its own weight would crush it; a swarm of separate "
        "collectors in orbit avoids both.",
    )
    b.cite("dyson1960")
    power = b.v(4, "Power collected (the Sun's luminosity)", 3.828e26, "W", "reference")
    b.v(3, "Energy per year", power * 3.156e7, "J", "computed")
    area = 4 * math.pi * r * r
    m = b.v(5, "Mass of the collectors", area * dens, "kg", "computed")
    b.v(5, "The same in masses of Mercury (3.3×10²³ kg)", m / 3.3e23, "", "computed")
    b.v(
        8,
        "Compressive stress in a rigid shell of density 2700 kg/m³",
        2700 * GRAV * 1.989e30 / (2 * r) / 1e9,
        "GPa",
        "computed",
    )
    b.v(
        7,
        "Temperature of the outer face (all heat re-radiated outwards)",
        (power / (area * 5.670374e-8)) ** 0.25,
        "K",
        "computed",
    )
    b.v(6, "Light push on the whole swarm", power / C0, "N", "computed")
    b.n(2, "Collectors, orbit control, power beaming to users, mining and factories in space.")
    b.n(9, "Solar arrays of space stations, about 100 kW.")
    b.req(
        "Material processed",
        m,
        2e12 * 100,
        "kg",
        "vs a century of world steel output, about 2×10¹² kg a year (assumed comparison)",
    )
    b.opt(
        "Orbital solar power satellites", "difficult", "The same idea at gigawatt scale, near Earth"
    )
    b.opt("Solar farms on the ground", "established", "Collects sunlight today at low cost.")
    b.n(11, "Self-replicating industry in space; collision avoidance; use for that much power.")


def terraform(b: Any) -> None:
    p = b.p(1, "pressure_pa", 30000.0, "Pa", "Surface pressure wanted (breathing with oxygen)")
    yrs = b.p(3, "years", 100.0, "years", "Time allowed")
    b.n(
        1,
        "Air weighs on a planet: mass = pressure × area / gravity. Warming needs greenhouse gas, "
        "and a thin atmosphere keeps escaping where no magnetic field shields it, slowly.",
    )
    b.cite("jakosky2018")
    area = 1.444e14
    m = b.v(5, "Gas needed on Mars", p * area / 3.71, "kg", "computed")
    e = b.v(3, "Heat to release it as CO₂ from ice (0.59 MJ/kg)", m * 5.9e5, "J", "computed")
    b.v(4, "Power over the time allowed", e / (yrs * 3.156e7), "W", "computed")
    b.v(7, "Sunlight Mars absorbs, for comparison", 589 / 4 * 0.75 * area, "W", "computed")
    b.n(6, "Thrust: none, unless ice is moved in from elsewhere.")
    b.n(2, "Gas source, orbital mirrors or greenhouse gases, water, soil life, monitoring.")
    b.n(8, "Local ice and minerals; imported nitrogen; engineered plants and microbes.")
    b.n(9, "Greenhouses and closed life-support tests on Earth.")
    b.req(
        "Surface pressure from the planet's own CO₂",
        p,
        2000.0,
        "Pa",
        "vs about 20 mbar that known accessible reserves could give",
        "jakosky2018",
    )
    b.opt("Pressurised habitats", "difficult", "A liveable volume instead of a whole planet.")
    b.opt(
        "Greenhouse shelters made of thin insulating sheets",
        "difficult",
        "Warms small areas of ground without changing the atmosphere.",
    )
    b.n(11, "A source of nitrogen; whether any life there would be harmed; keeping the air.")


def antimatter(b: Any) -> None:
    m = b.p(5, "mass_kg", 1e4, "kg", "Payload mass")
    beta = b.p(1, "speed_c", 0.1, "of c", "Speed wanted")
    eff = b.p(4, "efficiency", 0.3, "", "Share of the released energy that becomes thrust")
    b.n(
        1,
        "Matter and antimatter turn into energy completely, 2mc²; nothing stores more per "
        "kilogram. Antimatter does not occur in useful amounts, so it is a store, not a source: "
        "making it costs far more than it returns.",
    )
    b.cite("andresen2010")
    gamma = 1 / math.sqrt(1 - beta**2)
    ke = b.v(3, "Kinetic energy of the payload", (gamma - 1) * m * C0**2, "J", "computed")
    amount = b.v(5, "Antimatter needed", ke / eff / (2 * C0**2), "kg", "computed")
    b.v(4, "Power to reach that speed in a year", ke / 3.156e7, "W", "computed")
    b.v(6, "Mean thrust over that year", gamma * m * beta * C0 / 3.156e7, "N", "computed")
    b.v(7, "Heat and radiation not used for thrust", ke / eff - ke, "J", "computed")
    b.v(
        3,
        "Energy to make the antimatter at one part in a billion",
        amount * 2 * C0**2 / 1e-9,
        "J",
        "assumed",
    )
    b.n(2, "Antimatter factory, traps, magnetic nozzle, gamma-ray shield, radiators.")
    b.n(8, "Superconducting traps and nozzles; tungsten shielding.")
    b.n(9, "Laboratories have held a few hundred to thousands of antihydrogen atoms in traps.")
    b.req(
        "Antimatter needed",
        amount,
        1e-11,
        "kg",
        "vs all antiprotons made so far, of the order of 10 ng (assumed)",
    )
    b.opt("Ion propulsion", "established", "Efficient, low thrust, tens of km/s.")
    b.opt("Nuclear fission propulsion", "difficult", "Reactor ground tests were done.")
    b.n(11, "Production efficiency; storage of macroscopic amounts; gamma-ray shielding.")


def wormhole(b: Any) -> None:
    r = b.p(5, "radius_m", 1.0, "m", "Throat radius")
    b.n(
        1,
        "General relativity has solutions that join two places by a short throat. Keeping the "
        "throat open needs matter with negative energy density, which is not known in bulk.",
    )
    b.cite("morris1988")
    m = b.v(5, "Size of the negative mass, r c²/G", r * C0**2 / GRAV, "kg", "computed")
    b.v(3, "The same as energy", m * C0**2, "J", "computed")
    b.v(5, "In masses of Jupiter (1.9×10²⁷ kg)", m / 1.898e27, "", "computed")
    b.n(4, "No process is known that would supply it, so no power can be given.")
    b.n(6, "Thrust: none; a traveller would fall through.")
    b.n(7, "Not known: quantum effects near the throat may heat or close it.")
    b.n(2, "Two mouths, exotic matter to hold them, transport of one mouth to its place.")
    b.n(8, "None known.")
    b.n(9, "None. The Casimir effect gives tiny negative energy density between close plates.")
    b.req(
        "Bulk matter with negative energy density",
        math.nan,
        1.0,
        "",
        "not known to exist; no accepted theory rules it in or out at this scale",
        "morris1988",
        "unknown",
        reason="open question",
    )
    b.opt("Fast probes with ion or sail propulsion", "difficult", "Real travel, slow by comparison")
    b.n(11, "Quantum gravity; quantum limits on negative energy; stability of a throat.")


def mind_upload(b: Any) -> None:
    syn = b.p(1, "synapses_per_neuron", 2000.0, "", "Synapses per neuron")
    vox = b.p(1, "voxel_nm", 10.0, "nm", "Resolution needed to trace the wiring")
    b.n(
        1,
        "A mind depends at least on the wiring and strengths of synapses. Reading them needs "
        "imaging at nanometres through the whole brain, which today means slicing fixed tissue.",
    )
    b.cite("azevedo2009")
    n = b.v(1, "Neurons", 86e9, "", "reference", "azevedo2009")
    s = b.v(1, "Total synapses", n * syn, "", "computed")
    b.v(3, "Data for 10 bytes per synapse", s * 10, "B", "computed")
    raw = b.v(3, "Raw image data at 1 byte per voxel", 1.2e-3 / (vox * 1e-9) ** 3, "B", "computed")
    b.v(4, "Data rate to image a brain in a year", raw / 3.156e7, "B/s", "computed")
    b.v(4, "Power a living brain uses", 20.0, "W", "reference")
    b.v(4, "Power of an exascale computer", 2e7, "W", "assumed")
    b.v(7, "Heat of that computer", 2e7, "W", "assumed")
    b.v(5, "Brain mass", 1.4, "kg", "reference")
    b.n(2, "Preservation, sectioning and imaging, tracing software, neuron models, computer.")
    b.n(6, "Thrust: none.")
    b.n(8, "Fixatives and resins; electron or X-ray microscopes.")
    b.n(9, "Wiring maps of a whole fly brain and of about one cubic millimetre of human cortex.")
    b.req(
        "Brain volume mapped at synapse resolution",
        1.2e6,
        1.0,
        "mm³",
        "vs about 1 mm³ of human cortex mapped so far (assumed)",
    )
    b.req(
        "The copy being the same person",
        math.nan,
        1.0,
        "",
        "no accepted test exists",
        cls="unknown",
        reason="open question",
    )
    b.opt("Implants that restore one function", "difficult", "Hearing works; speech is in trials.")
    b.opt("Records of a person's words and choices", "established", "A likeness, not a mind.")
    b.n(11, "Which details matter besides wiring; dynamics; ethics and consent.")


def tube_train(b: Any) -> None:
    v = b.p(1, "speed_m_s", 300.0, "m/s", "Speed")
    p = b.p(1, "pressure_pa", 100.0, "Pa", "Tube pressure")
    a = b.p(5, "area_m2", 3.0, "m²", "Pod frontal area")
    m = b.p(5, "mass_kg", 15000.0, "kg", "Pod mass")
    b.n(
        1,
        "Air drag grows with speed squared, so removing the air saves most of the power. A pod "
        "that fills too much of the tube pushes the remaining air ahead of it (Kantrowitz limit).",
    )
    b.cite("opgenoord2018")
    rho = b.v(1, "Air density in the tube", p / (287 * 293), "kg/m³", "computed")
    drag = b.v(6, "Air drag (Cd 1)", 0.5 * rho * v * v * a, "N", "computed")
    b.v(4, "Power against drag", drag * v, "W", "computed")
    b.v(3, "Kinetic energy", 0.5 * m * v * v, "J", "computed")
    b.v(6, "Thrust to accelerate at 0.1 g", 0.1 * m * G0, "N", "computed")
    b.v(7, "Heat in the tube per pod", drag * v, "W", "computed")
    b.v(1, "Curve radius at 0.1 g sideways", v * v / (0.1 * G0) / 1000, "km", "computed")
    b.n(2, "Tube, pumps, pods, levitation, linear motor, airlocks, emergency exits.")
    b.n(8, "Steel or concrete tube; permanent or superconducting magnets.")
    b.n(9, "Maglev trains, 603 km/h in a test; short vacuum-tube test tracks with small pods.")
    b.req("Speed with passengers", v, 167.5, "m/s", "vs the maglev test record, 603 km/h")
    b.req(
        "Hundreds of kilometres of evacuated tube",
        math.nan,
        1.0,
        "",
        "leaks, thermal expansion and rescue at that length are not demonstrated (judgement)",
        cls="difficult",
        reason="judgement",
    )
    b.opt("High-speed rail or maglev", "established", "Up to about 430 km/h in service.")
    b.n(11, "Cost per kilometre; safety of passengers after a loss of vacuum.")
