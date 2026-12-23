"""Principle models beyond the five benchmark categories, and the general first-principles screen.

``MODELS`` holds one short model per well-known concept: each computes the number that decides the
concept and compares it with a cited or labelled state of the art. ``general`` covers everything
else: it reads what the concept must *do* from its description, applies the matching textbook
relation to each function, sums power, energy, mass and heat, and says plainly that the claim
itself has not been modelled.
"""

from __future__ import annotations

import math
import re
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from vector.feasibility import grand
from vector.feasibility.routing import named

G0 = 9.80665
C0 = 299792458.0
KB = 1.380649e-23
NA = 6.02214076e23
PACK_WH_KG = 175.0

REFERENCES: dict[str, tuple[str, str | None]] = {
    "pendry2006": (
        "J. B. Pendry, D. Schurig, D. R. Smith, Controlling electromagnetic fields, "
        "Science 312, 1780 (2006)",
        "10.1126/science.1125907",
    ),
    "schurig2006": (
        "D. Schurig et al., Metamaterial electromagnetic cloak at microwave frequencies, "
        "Science 314, 977 (2006)",
        "10.1126/science.1133628",
    ),
    "bennett1993": (
        "C. H. Bennett et al., Teleporting an unknown quantum state via dual classical and "
        "Einstein-Podolsky-Rosen channels, Phys. Rev. Lett. 70, 1895 (1993)",
        "10.1103/PhysRevLett.70.1895",
    ),
    "bouwmeester1997": (
        "D. Bouwmeester et al., Experimental quantum teleportation, Nature 390, 575 (1997)",
        "10.1038/37539",
    ),
    "wootters1982": (
        "W. K. Wootters, W. H. Zurek, A single quantum cannot be cloned, Nature 299, 802 (1982)",
        "10.1038/299802a0",
    ),
    "pearson1975": (
        "J. Pearson, The orbital tower: a spacecraft launcher using the Earth's rotational "
        "energy, Acta Astronautica 2, 785 (1975)",
        "10.1016/0094-5765(75)90021-1",
    ),
    "edwards2000": (
        "B. C. Edwards, Design and deployment of a space elevator, Acta Astronautica 47, 735 "
        "(2000)",
        "10.1016/S0094-5765(00)00111-9",
    ),
    "ashkin1986": (
        "A. Ashkin et al., Observation of a single-beam gradient force optical trap for "
        "dielectric particles, Opt. Lett. 11, 288 (1986)",
        "10.1364/OL.11.000288",
    ),
    "marzo2015": (
        "A. Marzo et al., Holographic acoustic elements for manipulation of levitated objects, "
        "Nature Communications 6, 8661 (2015)",
        "10.1038/ncomms9661",
    ),
    "willett2023": (
        "F. R. Willett et al., A high-performance speech neuroprosthesis, Nature 620, 1031 (2023)",
        "10.1038/s41586-023-06377-x",
    ),
    "purcell1977": (
        "E. M. Purcell, Life at low Reynolds number, Am. J. Phys. 45, 3 (1977)",
        "10.1119/1.10903",
    ),
    "nelson2010": (
        "B. J. Nelson et al., Microrobots for minimally invasive medicine, Annu. Rev. Biomed. "
        "Eng. 12, 55 (2010)",
        "10.1146/annurev-bioeng-010510-103409",
    ),
    "hawking1992": (
        "S. W. Hawking, Chronology protection conjecture, Phys. Rev. D 46, 603 (1992)",
        "10.1103/PhysRevD.46.603",
    ),
    "kurs2007": (
        "A. Kurs et al., Wireless power transfer via strongly coupled magnetic resonances, "
        "Science 317, 83 (2007)",
        "10.1126/science.1143254",
    ),
    "brown1984": (
        "W. C. Brown, The history of power transmission by radio waves, IEEE Trans. Microw. "
        "Theory Tech. 32, 1230 (1984)",
        "10.1109/TMTT.1984.1132833",
    ),
    "bruintjes1999": (
        "R. T. Bruintjes, A review of cloud seeding experiments to enhance precipitation and "
        "some new prospects, Bull. Am. Meteorol. Soc. 80, 805 (1999)",
        "10.1175/1520-0477(1999)080<0805:AROCSE>2.0.CO;2",
    ),
    "eigler1990": (
        "D. M. Eigler, E. K. Schweizer, Positioning single atoms with a scanning tunnelling "
        "microscope, Nature 344, 524 (1990)",
        "10.1038/344524a0",
    ),
    "fahy2009": (
        "G. M. Fahy et al., Physical and biological aspects of renal vitrification, "
        "Organogenesis 5, 167 (2009)",
        "10.4161/org.5.3.9974",
    ),
    "brandt1989": (
        "E. H. Brandt, Levitation in physics, Science 243, 349 (1989)",
        "10.1126/science.243.4889.349",
    ),
    "collins2005": (
        "S. Collins et al., Efficient bipedal robots based on passive-dynamic walkers, "
        "Science 307, 1082 (2005)",
        "10.1126/science.1107799",
    ),
    "shannon1948": (
        "C. E. Shannon, A mathematical theory of communication, Bell Syst. Tech. J. 27, 379 (1948)",
        "10.1002/j.1538-7305.1948.tb01338.x",
    ),
    "griffiths": (
        "D. J. Griffiths, Introduction to Electrodynamics, 4th ed., Pearson (2013) (radiation "
        "and magnetic pressure)",
        None,
    ),
    "gillespie": (
        "T. D. Gillespie, Fundamentals of Vehicle Dynamics, SAE (1992) (rolling resistance, "
        "road loads)",
        None,
    ),
    "ma2012": (
        "X.-S. Ma et al., Quantum teleportation over 143 kilometres using active feed-forward, "
        "Nature 489, 269 (2012)",
        "10.1038/nature11472",
    ),
    "riebe2004": (
        "M. Riebe et al., Deterministic quantum teleportation with atoms, Nature 429, 734 (2004)",
        "10.1038/nature02570",
    ),
    **grand.REFERENCES,
}


def _cloak(b: Any) -> None:
    r = b.p(5, "object_m", 1.0, "m", "Size of the hidden object")
    b.n(
        1,
        "Light must be guided round the object and leave as if it had crossed empty space. The "
        "detour needs a delay of about the size divided by c, over the whole visible band.",
    )
    b.cite("pendry2006")
    b.n(2, "Shell that guides light, or cameras plus an emitting skin; viewpoint tracking; power.")
    delay = b.v(1, "Extra delay to hide", r / C0, "s", "computed")
    band = b.v(1, "Visible bandwidth (400-700 nm)", C0 / 400e-9 - C0 / 700e-9, "Hz", "computed")
    need = b.v(1, "Delay-bandwidth product needed", delay * band, "", "computed")
    area = 3 * r * r
    b.v(3, "A passive shell needs no energy", 0.0, "J", "computed")
    p = b.v(4, "Active display skin at 500 cd/m² (about 200 W/m²)", 200 * area, "W", "assumed")
    b.v(5, "Skin mass at 3 kg/m²", 3 * area, "kg", "assumed")
    b.v(7, "Heat of an active skin", 0.8 * p, "W", "computed")
    b.n(6, "Thrust: none.")
    b.n(
        8,
        "Metamaterials with structure far below the wavelength; low-loss dielectrics; flexible "
        "displays.",
    )
    b.n(
        9,
        "A 2006 microwave cloak hid a centimetre-scale cylinder at one frequency in two "
        "dimensions.",
    )
    b.req(
        "Delay × bandwidth in a passive shell",
        need,
        100.0,
        "",
        "vs about 100 (assumed, optimistic for compact optical delay)",
    )
    b.cite("schurig2006")
    b.opt(
        "Camouflage from one viewpoint: camera and display",
        "established",
        "Works for one observer position; brightness and angle give it away elsewhere.",
    )
    b.opt("Adaptive colour-changing skin", "difficult", "Matches the background, does not hide.")
    b.n(11, "Broadband low-loss guidance; a causality limit ties cloak bandwidth to thickness.")


def _teleport(b: Any) -> None:
    m = b.p(5, "mass_kg", 80.0, "kg", "Mass to transfer")
    rate = b.p(4, "link_gbit_s", 1e6, "Gbit/s", "Data link") * 1e9
    n = b.v(1, "Atoms (as water)", m / 0.018 * 3 * NA, "", "computed")
    b.n(
        1,
        "Quantum teleportation moves a state, not matter: it needs a prepared copy of the "
        "matter, shared entanglement and an ordinary signal, so it is never faster than light.",
    )
    b.cite("bennett1993")
    b.cite("wootters1982")
    bits = b.v(3, "Position data at 100 bits per atom", 100 * n, "bit", "computed")
    b.v(3, "Landauer energy to record it at 300 K", bits * KB * 300 * math.log(2), "J", "computed")
    b.v(3, "Rest energy if the matter were converted", m * C0 * C0, "J", "computed")
    t = b.v(4, "Time to send it", bits / rate, "s", "computed")
    b.n(2, "Atom-resolved scanner; data link; receiver that assembles atoms; entanglement source.")
    b.n(6, "Thrust: none.")
    b.n(
        7,
        "Even at the Landauer limit the scan releases the heat above; real electronics use many "
        "orders of magnitude more.",
    )
    b.n(8, "Feedstock of the same elements at the receiver.")
    b.n(9, "Quantum states of photons have been teleported since 1997 and of atoms since 2004.")
    b.cite("bouwmeester1997")
    b.cite("riebe2004")
    b.req("Transfer time for one object", t, 86400.0, "s", "vs one day (chosen target)")
    b.opt(
        "Send the design, make the object there",
        "established",
        "Scan, transmit and 3D-print; the copy matches in shape, not in atoms.",
    )
    b.n(
        11,
        "Reading every atom without destroying the pattern; atom-by-atom assembly at scale; the "
        "no-cloning theorem excludes copying the quantum state.",
    )


def _elevator(b: Any) -> None:
    s = b.p(8, "strength_gpa", 5.8, "GPa", "Tether strength (Zylon-class fibre)") * 1e9
    rho = b.p(8, "density", 1560.0, "kg/m³", "Tether density")
    sf = b.p(8, "safety", 2.0, "", "Safety factor")
    load = b.p(5, "mass_kg", 10000.0, "kg", "Climber mass")
    b.n(
        1,
        "A tether through geostationary orbit hangs in balance; its own weight sets the stress, "
        "so its section grows exponentially towards geostationary height.",
    )
    b.cite("pearson1975")
    phi = b.v(
        1,
        "Specific work from ground to geostationary height",
        4.842e7,
        "J/kg",
        "computed",
        note="g0 R² (1/R − 1/Rs) − ω² (Rs² − R²)/2",
    )
    expo = rho * phi * sf / s
    area0 = load * G0 * sf / s
    b.v(8, "Section at the ground", area0 * 1e6, "mm²", "computed")
    log10 = b.v(8, "Taper ratio, power of ten", expo / math.log(10), "", "computed")
    e = b.v(3, "Energy to lift the climber", load * phi, "J", "computed")
    b.v(4, "Climber power at 200 km/h near the ground", load * G0 * 55.6, "W", "computed")
    b.v(7, "Climber heat at 85 % drive efficiency", 0.15 * load * G0 * 55.6, "W", "computed")
    b.v(3, "The same energy in electricity", e / 3.6e6, "kWh", "computed")
    b.n(2, "Tether, counterweight, anchor, climbers, beamed or on-board power, debris avoidance.")
    b.v(6, "Pull on the tether at the ground", load * G0, "N", "computed")
    b.n(9, "Suspension bridges and deep-sea moorings; tethers of about 20 km have flown in orbit.")
    b.req(
        "Specific strength for a taper of e³ (about 20)",
        phi * sf / 3 / 1e6,
        s / rho / 1e6,
        "MN·m/kg",
        "vs the tether material above",
        "edwards2000",
    )
    b.n(5, f"Taper ratio about 10^{log10:.1f}: the tether mass follows it.")
    b.opt("Reusable rockets", "established", "Works today at a higher energy cost per kilogram.")
    b.opt("Lunar elevator with today's fibres", "difficult", "The Moon's weaker gravity allows it.")
    b.n(
        11,
        "Kilometre-long fibres near carbon-nanotube strength; atomic oxygen, lightning and debris.",
    )


def _force_field(b: Any) -> None:
    p = b.p(4, "pressure_pa", 101325.0, "Pa", "Pressure the barrier must hold")
    a = b.p(5, "area_m2", 1.0, "m²", "Barrier area")
    b.n(
        1,
        "A field carries momentum: light pushes with I/c, a magnetic field with B²/2μ0, but the "
        "magnetic push acts only on conductors, plasmas and magnets, not on ordinary neutral "
        "matter.",
    )
    b.cite("griffiths")
    i = b.v(4, "Light intensity to hold it (absorbed)", p * C0, "W/m²", "computed")
    b.v(4, "Power over the area", i * a, "W", "computed")
    field = b.v(
        1,
        "Magnetic field with the same pressure",
        math.sqrt(2 * 4e-7 * math.pi * p),
        "T",
        "computed",
    )
    b.v(3, "Magnetic energy per metre of depth", p * a, "J", "computed")
    b.v(7, "Heat if the light is absorbed", i * a, "W", "computed")
    b.v(6, "Force held", p * a, "N", "computed")
    b.v(
        5,
        "Coil steel for that field energy (virial, 100 kJ/kg)",
        max(p * a / 1e5, 1e-3),
        "kg",
        "computed",
    )
    b.n(2, "Field source, power supply, cooling, sensing of the incoming body.")
    b.n(8, "Superconducting coils; for plasma windows, arc-resistant cooled channels.")
    b.n(
        9,
        "Plasma windows hold atmospheric pressure against vacuum over millimetre openings; "
        "magnetic fields confine plasma.",
    )
    b.req(
        "Light intensity against neutral matter",
        i,
        1e10,
        "W/m²",
        "vs 1 MW/cm², a strong continuous industrial laser focus (assumed)",
    )
    b.opt("Air curtain or transparent solid panel", "established", "Stops air, dust or impacts.")
    b.opt(
        "Magnetic barrier for charged particles",
        "difficult",
        f"About {field:.2g} T balances one atmosphere of plasma.",
    )
    b.n(11, "No long-range force of this size on neutral matter is known besides contact forces.")


def _tractor(b: Any) -> None:
    m = b.p(5, "mass_kg", 1.0, "kg", "Object mass")
    d = b.p(5, "distance_m", 10.0, "m", "Distance")
    b.n(
        1,
        "Light and sound carry momentum. Shaped beams can pull small objects towards a focus, "
        "but the force is at most about 2P/c for light, and pressure amplitude squared for sound.",
    )
    b.cite("ashkin1986")
    w = b.v(6, "Weight to hold", m * G0, "N", "computed")
    p = b.v(4, "Light power to hold it (perfect mirror)", w * C0 / 2, "W", "computed")
    b.v(3, "Energy per second of holding", p, "J", "computed")
    b.v(3, "Work to bring it here", w * d, "J", "computed")
    b.v(7, "Heat in the object at 1 % absorption", 0.01 * p, "W", "computed")
    b.n(2, "Beam source, focusing array, tracking, power and cooling.")
    b.n(8, "High-reflectivity objects; ultrasonic transducer arrays.")
    b.n(
        9,
        "Optical tweezers hold particles of micrometres; acoustic arrays move beads of "
        "millimetres.",
    )
    b.req("Light power", p, 1e5, "W", "vs a 100 kW continuous industrial laser (assumed)")
    b.cite("marzo2015")
    b.opt("Acoustic holding of small beads", "established", "Millimetre objects at centimetres.")
    b.opt("Magnetic gripping or a tether", "established", "For metal parts, or with contact.")
    b.n(11, "Range and mass scaling of acoustic traps; no pull is known that scales to kilograms.")


def _flying_car(b: Any) -> None:
    m = b.p(5, "mass_kg", 1500.0, "kg", "Take-off mass")
    d = b.p(6, "disk_m2", 12.0, "m²", "Total rotor disk area")
    km = b.p(3, "range_km", 50.0, "km", "Range")
    ld = b.p(3, "lift_drag", 10.0, "", "Lift-to-drag ratio in cruise")
    share = b.p(5, "battery_share", 0.3, "", "Battery share of the mass")
    b.n(
        1,
        "Hover needs T^1.5/√(2ρA); a wing in cruise needs only the weight divided by the lift-to-"
        "drag ratio.",
    )
    b.cite("leishman")
    w = b.v(6, "Hover thrust", m * G0, "N", "computed")
    ph = b.v(
        4,
        "Hover power (figure of merit 0.7, drive 0.85)",
        w**1.5 / math.sqrt(2 * 1.225 * d) / 0.7 / 0.85,
        "W",
        "computed",
    )
    e_hover = ph * 120
    e_cruise = w / ld * km * 1000 / 0.7
    e = b.v(
        3,
        "Energy: 2 min hover plus cruise, 30 % reserve",
        1.3 * (e_hover + e_cruise),
        "J",
        "computed",
    )
    b.v(7, "Heat in hover", 0.15 * ph, "W", "computed")
    b.n(2, "Rotors, wing, battery, drives, flight control, road drive, crash structure, parachute.")
    b.n(8, "Carbon-fibre structure, lithium-ion cells, permanent-magnet motors.")
    b.n(
        9,
        "Piloted electric vertical take-off aircraft fly in certification programmes; driveable "
        "aircraft have flown from runways.",
    )
    need = b.v(5, "Battery mass (pack)", e / 3600 / PACK_WH_KG, "kg", "computed")
    b.req("Battery mass", need, share * m, "kg", "vs the share allowed for the battery")
    b.req(
        "Pack discharge rate in hover",
        ph / (share * m * PACK_WH_KG),
        5.0,
        "1/h",
        "vs 5C for energy-type packs (assumed)",
    )
    b.req(
        "Certified road-and-air vehicle",
        math.nan,
        1.0,
        "",
        "crash structure and flight certification together have no routine precedent",
        cls="difficult",
        reason="judgement",
    )
    b.opt("Separate car and electric aircraft", "established", "Each stays light for its own job.")
    b.n(11, "Pack energy and power together; noise; certification of loss-of-power cases.")


def _bci(b: Any) -> None:
    wpm = b.p(4, "words_per_min", 150.0, "words/min", "Rate wanted (conversation)")
    b.n(
        1,
        "Neurons signal with spikes of about 0.1 mV near an electrode; skull and distance blur "
        "them. The usable information rate follows from channel count and signal-to-noise ratio.",
    )
    b.cite("shannon1948")
    b.v(4, "Information rate at 10 bit per word", wpm * 10 / 60, "bit/s", "computed")
    p = b.v(4, "Implant power (assumed)", 0.03, "W", "assumed")
    b.v(3, "Energy per day", p * 86400, "J", "computed")
    b.v(
        7, "Heat into tissue", p, "W", "computed", note="tissue warming should stay below about 1 K"
    )
    b.v(5, "Implant mass (assumed)", 0.01, "kg", "assumed")
    b.n(2, "Electrodes, amplifiers, wireless link, decoder, hermetic package, charging.")
    b.n(6, "Thrust: none.")
    b.n(8, "Platinum or iridium-oxide electrodes, silicon or polymer shanks, titanium package.")
    b.n(9, "An implant decoded attempted speech at 62 words per minute in one participant (2023).")
    b.req("Word rate", wpm, 62.0, "words/min", "vs the 2023 speech implant", "willett2023")
    b.opt("Non-invasive EEG", "established", "Simple choices and slow spelling, no surgery.")
    b.opt("Muscle signals at the wrist", "established", "Reads intended movement, not thought.")
    b.n(
        11,
        "Electrode life over years; decoding without per-person training; surgery risk. Reading "
        "free thought is not demonstrated.",
    )


def _nanobot(b: Any) -> None:
    r = b.p(5, "radius_um", 0.5, "µm", "Robot radius") * 1e-6
    v = b.p(4, "speed_um_s", 20.0, "µm/s", "Speed") * 1e-6
    b.n(
        1,
        "At this size water acts like honey: inertia vanishes, motion stops at once, and "
        "swimming needs a non-reciprocal stroke (scallop theorem).",
    )
    b.cite("purcell1977")
    mu = 1e-3
    f = b.v(6, "Drag to overcome, 6πμrv", 6 * math.pi * mu * r * v, "N", "computed")
    b.v(1, "Reynolds number", 1000 * v * 2 * r / mu, "", "computed")
    p = b.v(4, "Power at 1 % propulsive efficiency", f * v / 0.01, "W", "computed")
    b.v(3, "Energy for one hour", p * 3600, "J", "computed")
    vol = 4 / 3 * math.pi * r**3
    b.v(5, "Mass", vol * 1500, "kg", "computed")
    diff = b.v(
        1,
        "Brownian displacement in 1 s",
        math.sqrt(6 * KB * 310 / (6 * math.pi * mu * r)),
        "m",
        "computed",
    )
    b.v(7, "Heat released", p, "W", "computed", note="spreads into the blood without warming it")
    b.n(2, "Propulsion, power, sensing, computing, communication, payload, safe removal.")
    b.n(8, "Biocompatible polymers, magnetic oxides, DNA structures.")
    b.n(9, "Magnetically driven microswimmers steered from outside the body.")
    b.req(
        "Room for an on-board battery (volume)",
        p * 3600 / 1e9,
        0.3 * vol,
        "m³",
        "energy for 1 h at 1 GJ/m³ (assumed cell) vs 30 % of the robot",
    )
    b.cite("nelson2010")
    bits = 1e4 * (50e-9) ** 3
    b.req(
        "Room for a 10 000-element controller",
        bits,
        0.3 * vol,
        "m³",
        "at (50 nm)³ per logic element with wiring (assumed) vs 30 % of the robot",
    )
    b.req(
        "Autonomous sensing, control and drive in one body",
        math.nan,
        1.0,
        "",
        "no such integrated device has been shown",
        cls="breakthrough",
        reason="no available technology",
    )
    b.opt("Externally steered magnetic microrobots", "difficult", "Power and control stay outside.")
    b.opt("Targeted nanoparticles", "established", "Carry drugs; they do not steer themselves.")
    b.n(
        11,
        f"Imaging and steering against Brownian motion ({diff * 1e6:.2g} µm in 1 s) and blood "
        "flow; immune clearance; power.",
    )


def _time(b: Any) -> None:
    gamma = b.p(1, "dilation", 2.0, "", "Time dilation factor wanted (to the future)")
    m = b.p(5, "mass_kg", 1000.0, "kg", "Vehicle mass")
    b.n(
        1,
        "Travel to the future is real: moving clocks run slow by the factor γ. Travel to the "
        "past needs closed time-like curves, which general relativity allows on paper only with "
        "negative energy density on a scale never seen; Hawking conjectured that physics forbids "
        "them.",
    )
    b.cite("einstein1905")
    b.cite("hawking1992")
    beta = b.v(1, "Speed needed", math.sqrt(1 - 1 / gamma**2), "of c", "computed")
    e = b.v(3, "Kinetic energy", max(0.0, gamma - 1) * m * C0 * C0, "J", "computed")
    b.v(4, "Power to reach it in one year", e / 3.156e7, "W", "computed")
    b.v(
        6,
        "Mean thrust over that year (γβmc/t)",
        m * C0 * math.sqrt(max(0.0, gamma**2 - 1)) / 3.156e7,
        "N",
        "computed",
    )
    b.v(7, "Heat at 1 % loss", 0.01 * e / 3.156e7, "W", "computed")
    b.n(2, "Propulsion or a strong gravity source; shielding from interstellar gas; navigation.")
    b.n(8, "None known for negative energy density.")
    b.n(
        9, "Astronauts and satellite clocks shift by microseconds per day to milliseconds in total."
    )
    text = b.text.lower()
    past = bool(re.search(r"\b(?:past|back(?:wards?)?)\b|الماضي", text))
    future = bool(re.search(r"\b(?:future|forwards?)\b|المستقبل", text))
    if past or not future:
        b.req(
            "Travel to the past",
            math.nan,
            1.0,
            "",
            "no accepted theory decides it",
            cls="unknown",
            group="direction" if past == future else None,
            reason="open question",
        )
    b.v(3, "The same in years of world energy use (600 EJ)", e / 6e20, "", "computed")
    if future or not past:
        b.req(
            "Speed for travel to the future",
            beta,
            6.4e-4,
            "of c",
            "vs the fastest spacecraft so far, about 192 km/s near the Sun",
            group="direction" if past == future else None,
        )
    b.opt("Fast particles as clocks", "established", "Muon lifetimes stretch as predicted.")
    b.n(11, "Quantum gravity: whether closed time-like curves can form at all.")


def _spin_gravity(b: Any) -> None:
    g = b.p(1, "gravity_g", 1.0, "g", "Gravity wanted")
    rpm = b.p(1, "rpm", 2.0, "rpm", "Rotation rate (comfortable for most people)")
    w = rpm * math.pi / 30
    r = b.v(1, "Radius", g * G0 / w**2, "m", "computed")
    b.n(
        1,
        "A rotating habitat presses its crew outwards with ω²r. No device makes gravity without "
        "mass or acceleration.",
    )
    b.cite("goldstein")
    b.v(1, "Rim speed", w * r, "m/s", "computed")
    b.v(8, "Hoop stress in an aluminium rim, ρ(ωr)²", 2700 * (w * r) ** 2 / 1e6, "MPa", "computed")
    m = b.p(5, "mass_kg", 5e5, "kg", "Rotating mass")
    e = b.v(3, "Rotational energy (ring)", 0.5 * m * (w * r) ** 2, "J", "computed")
    b.v(4, "Power to spin up in a day", e / 86400, "W", "computed")
    b.v(6, "Tangential thrust for that", m * w * r / 86400, "N", "computed")
    b.n(7, "Only the drives and life support release heat; rotation itself needs no power.")
    b.n(2, "Rotating ring or tethered modules, spin-up thrusters, balancing, docking hub.")
    b.n(9, "Short-radius centrifuges and crewed stations without rotation.")
    b.req(
        "Structure diameter in orbit",
        2 * r,
        109.0,
        "m",
        "vs the longest crewed station, 109 m; up to ten times that is taken as a matter of "
        "assembly, not of new physics (judgement)",
        cls="difficult" if 3 * 109 < 2 * r <= 10 * 109 else None,
    )
    b.opt("Two modules on a tether", "difficult", "Gives the radius at a small mass.")
    b.n(11, "Human adaptation to rotation; spin-up and docking with a large rotating structure.")


def _wireless_power(b: Any) -> None:
    text = b.text.lower()
    # (distance, coil size, power, frequency) of the everyday kinds, when the words name one
    if re.search(r"\b(?:cars?|evs?|vehicles?|bus(?:es)?|trucks?)\b", text):
        kind = (0.15, 0.5, 7000.0, 85e3)
    elif re.search(r"brush|phones?|\bpads?\b|watch|earbuds?|implants?|\bcontact\b", text):
        kind = (0.005, 0.05, 10.0, 130e3)
    else:
        kind = (5.0, 0.3, 60.0, 5.8e9)
    # a stated distance, or a word for one, beats the distance the device word suggests
    said = _distance(text, everyday=kind[0] < 1)
    orbit = said is not None and said >= 1e5
    everyday = kind[0] < 1
    if said is not None and everyday and said <= 4 * kind[0]:
        kind = (said, *kind[1:])
    elif said is not None and said <= 5:  # across a room: tuned coils, as in the 2007 experiment
        kind = (said, 0.6, kind[2], 6.78e6)
    elif said is not None:
        size = 1000.0 if orbit else max(kind[1], 0.3)
        kind = (said, size, kind[2], 2.45e9 if orbit else 5.8e9)
    d = b.p(1, "distance_m", kind[0], "m", "Distance")
    a = b.p(5, "aperture_m", kind[1], "m", "Diameter of each antenna or coil")
    pw = b.p(4, "power_w", kind[2], "W", "Power delivered")
    f = b.p(1, "frequency_hz", kind[3], "Hz", "Frequency")
    lam = C0 / f
    near = d < lam / (2 * math.pi)
    b.n(
        1,
        "Closer than λ/2π two coils share a magnetic field: tuned coils of high quality factor "
        "still pass power over several coil radii. Farther away the power must be beamed, and "
        "diffraction sets the share caught.",
    )
    b.cite("kurs2007")
    b.cite("brown1984")
    b.v(1, "Edge of the near field, λ/2π", lam / (2 * math.pi), "m", "computed")
    if near:
        q = b.p(1, "coil_q", 950.0, "", "Quality factor of the coils (2007 experiment)")
        r = a / 2
        k = b.v(
            1,
            "Coupling of the coils",
            0.7 * (r * r / (r * r + d * d)) ** 1.5,
            "",
            "computed",
            note="dipole law for facing coils; 0.7 assumed for coils in contact",
        )
        u2 = (k * q) ** 2
        eta = b.v(
            1,
            "Best link efficiency, U²/(1+√(1+U²))², U = kQ",
            _link(u2),
            "",
            "computed",
            "kurs2007",
        )
        electronics = 0.85
    else:
        tau = math.pi * a * a / (4 * lam * d)
        eta = b.v(
            1,
            "Beam efficiency by diffraction",
            -math.expm1(-tau * tau),
            "",
            "computed",
            note="1 − exp(−τ²), τ = πD²/(4λd)",
        )
        electronics = 0.5
    src = b.v(
        4,
        "Transmitted power",
        pw / max(eta, 1e-12) / electronics,
        "W",
        "computed",
        note=f"{electronics:.0%} electronics at both ends together (assumed)",
    )
    b.v(3, "Energy sent per hour", src * 3600, "J", "computed")
    b.v(7, "Power not delivered", src - pw, "W", "computed")
    face = math.pi * a * a / 4
    b.v(5, "Antenna or coil mass at 5 kg/m²", 2 * 5 * face, "kg", "assumed")
    b.n(2, "Transmitter, antenna or coil, rectifier, tracking, safety shut-off.")
    b.n(6, "Thrust: none.")
    b.n(8, "Copper litz coils and ferrites; phased arrays; rectifying diodes.")
    b.n(9, "60 W crossed about 2 m between resonant coils at about 40 % efficiency (2007).")
    b.req(
        "Transmitted power per watt delivered",
        src / pw,
        2.0,
        "",
        f"vs an end-to-end efficiency of 50 % (chosen target), over {d:g} m",
    )
    if "distance_m" not in b.params:
        origin = "read from the description" if said is not None else "assumed"
        b.caveats.append(
            f"The verdict holds for a distance of {d:g} m ({origin}) and antennas of {a:g} m: "
            "change them if you mean something else."
        )
    if near:
        b.req(
            "Power per coil area",
            pw / face,
            2e5,
            "W/m²",
            "vs about 200 kW/m² as an upper end for vehicle charging pads (assumed)",
        )
        b.caveats.append(
            "Magnetic exposure limits near the coils and the heating of metal objects between "
            "them are not modelled."
        )
    else:
        if orbit:
            b.req(
                "Antenna diameter in orbit",
                a,
                100.0,
                "m",
                "vs tens of metres to about 100 m for the largest deployed so far (assumed)",
            )
        dens = b.v(4, "Beam intensity at the receiver", pw / face, "W/m²", "computed")
        b.req(
            "Intensity in a space with people",
            dens,
            10.0,
            "W/m²",
            "vs the usual public exposure limit of 10 W/m² at microwave frequencies",
        )
    b.opt("Charging pad", "established", "Millimetres of distance, above 80 % efficiency.")
    b.opt("Resonant coils", "difficult", "A few coil radii of distance at reduced efficiency.")
    b.opt(
        "Laser to a photovoltaic cell, with interlock", "difficult", "Narrow beam, line of sight."
    )
    b.n(11, "Exposure limits against useful power; tracking; efficiency at range.")


_COUNT = {"a": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "ten": 10, "hundred": 100}
# "at home", "in the city": where a charger stands, not how far it reaches
_WHERE = re.compile(r"\b(?:at|in|inside)(?: (?!across|from|to)\w+){0,3} $")
_ACROSS = re.compile(
    r"\b(?:across|through|throughout|over|around|anywhere|everywhere|whole|entire)\b"
)
# what a phone or car lies on when it is charged "from" something
_TOUCH = (
    r"pads?|mats?|coils?|chargers?|docks?|stands?|cradles?|tables?|desks?|cases?|phones?|plates?|"
    r"bases?|roads?|floors?|grid|mains|batter(?:y|ies)|laptops?|power ?banks?"
)


def _distance(text: str, everyday: bool = False) -> float | None:
    """Metres between the two ends, from a number with a unit or from a word for a place.
    ``everyday``: the words name a device that normally lies on its charger."""
    text = re.sub(
        rf"\b({'|'.join(_COUNT)}) (?=met(?:re|er)|kilomet|feet|miles?\b)",
        lambda w: f"{_COUNT[w[1]]} ",
        text,
    )
    m = re.search(
        r"(\d+(?:\.\d+)?)\s*(mm|cm|km|m|millimet\w+|centimet\w+|kilomet\w+|met(?:re|er)s?|"
        r"ft|feet|foot|miles?)\b(?![- ](?:long|wide|tall|high|deep)\b)",
        text,
    )
    if m:
        unit = m.group(2)
        scale = next(
            v
            for k, v in (("mm", 1e-3), ("milli", 1e-3), ("cm", 0.01), ("centi", 0.01), ("k", 1e3),
                         ("mi", 1609.0), ("f", 0.3048), ("m", 1.0))
            if unit.startswith(k)
        )  # fmt: skip
        return max(1e-3, float(m.group(1)) * scale)
    for words, metres in (
        (r"satellites?|orbit\w*|space|moon|lunar|قمر\s+(?:ال)?صناعي", 3.6e7),
        (r"(?:from|to) (?:the )?(?:mars|venus|sun)", 1.5e11),
        (r"cit(?:y|ies)|towns?|countr\w+|worldwide|anywhere|everywhere|global\w*|long[- ]range|"
         r"continents?|towers?|masts?|(?:ال)?مدينة", 1e3),
        (r"streets?|buildings?|stadiums?|drones?|aircraft|flying|beam\w*|far|remote\w*|"
         r"(?:long|large|great) distances?", 50.0),
        (r"rooms?|houses?|homes?|offices?|over the air|through (?:the )?(?:air|walls?)|"
         r"wi-?fi|routers?|(?:ال)?غرفة", 5.0),
    ):  # fmt: skip
        for hit in re.finditer(rf"\b(?:{words})\b", text):
            before = text[: hit.start()]
            if everyday and _WHERE.search(before) and not _ACROSS.search(before + hit.group()):
                continue
            return metres
    # charged "from" something that is not known to touch the device
    source = re.search(r"\bfrom (?:an? |the |its |my )?(.{0,40})", text)
    if everyday and source and not re.search(rf"\b(?:{_TOUCH})\b", source[1]):
        return 5.0
    return None


def _link(u2: float) -> float:
    """Best efficiency of two tuned coils for the squared figure of merit U²."""
    return u2 / (1 + math.sqrt(1 + u2)) ** 2


def _weather(b: Any) -> None:
    area = b.p(5, "area_km2", 100.0, "km²", "Area") * 1e6
    mm = b.p(5, "rain_mm", 10.0, "mm", "Rain to make")
    m = b.v(5, "Water", area * mm, "kg", "computed")
    e = b.v(3, "Latent heat released or needed", m * 2.45e6, "J", "computed")
    p = b.v(4, "Power over three hours", e / 10800, "W", "computed")
    b.n(
        1,
        "Weather runs on the latent heat of water and on sunlight; a storm moves far more energy "
        "than any machine. Only an instability already present can be triggered.",
    )
    b.n(2, "Forecast model, sensors, seeding aircraft or generators, verification statistics.")
    b.v(7, "The same energy ends up as heat in the air", e, "J", "computed")
    b.n(6, "Thrust: none.")
    b.n(8, "Silver iodide or salt particles as nuclei.")
    b.n(9, "Cloud seeding: small, disputed gains, only in clouds that already hold water.")
    b.req(
        "Power to make the rain directly",
        p,
        2.25e10,
        "W",
        "vs the largest power station, about 22.5 GW",
    )
    b.cite("bruintjes1999")
    b.opt("Cloud seeding", "difficult", "Needs suitable clouds; the effect is hard to prove.")
    b.opt("Desalination and storage", "established", "Water without weather, about 3 kWh/m³.")
    b.n(11, "Statistical proof of seeding; prediction limits of chaotic flow; effects downwind.")


def _assembler(b: Any) -> None:
    m = b.p(5, "mass_kg", 0.3, "kg", "Object to make")
    tips = b.p(4, "sites", 1e6, "", "Assembly sites working in parallel")
    rate = b.p(4, "ops_per_s", 1e3, "1/s", "Atoms placed per site and second")
    n = b.v(1, "Atoms to place (as carbon)", m / 0.012 * NA, "", "computed")
    b.n(
        1,
        "Matter is rearranged, not created: the object needs feedstock of the same elements and "
        "the energy of its bonds. Making it from energy alone needs mc².",
    )
    b.v(3, "Bond energy at 7 eV per atom", n * 7 * 1.602e-19, "J", "computed")
    b.v(3, "Rest energy if made from energy alone", m * C0 * C0, "J", "computed")
    t = b.v(4, "Time to assemble", n / (tips * rate), "s", "computed")
    b.v(4, "Bond power if done in one hour", n * 7 * 1.602e-19 / 3600, "W", "computed")
    b.v(
        7,
        "Heat if half the bond energy is lost, in one hour",
        n * 3.5 * 1.602e-19 / 3600,
        "W",
        "computed",
    )
    b.n(
        2, "Feedstock, sorting, positioning tips, bonding chemistry, error correction, design data."
    )
    b.n(6, "Thrust: none.")
    b.n(8, "Purified feedstock; vacuum or controlled chemistry.")
    b.n(
        9,
        "Scanning tunnelling microscopes place single atoms; ribosomes and 3D printers build "
        "larger things.",
    )
    b.cite("eigler1990")
    b.req("Assembly time", t, 86400.0, "s", "vs one day (chosen target)")
    b.opt("3D printing with several materials", "established", "Shapes, not arbitrary matter.")
    b.opt(
        "Programmable chemistry and biosynthesis", "difficult", "Molecules, one family at a time."
    )
    b.n(11, "Massively parallel placement; chemistry for arbitrary bonds; heat removal.")


def _cryosleep(b: Any) -> None:
    r = b.p(5, "radius_m", 0.12, "m", "Smallest half-thickness of the torso")
    m = b.p(5, "mass_kg", 80.0, "kg", "Body mass")
    crit = b.p(
        1, "critical_k_min", 1.0, "K/min", "Cooling rate that avoids ice (strong protectant)"
    )
    b.n(
        1,
        "Ice crystals destroy cells. Vitrification turns tissue to glass instead, but heat leaves "
        "only by conduction, so thick bodies cool slowly.",
    )
    alpha = 1.4e-7
    tau = b.v(1, "Conduction time constant, r²/(5.78 α)", r * r / (5.78 * alpha), "s", "computed")
    rate = b.v(
        1, "Core cooling rate with 100 K driving difference", 100 / (tau / 60), "K/min", "computed"
    )
    e = b.v(3, "Heat to remove from 37 to −130 °C", m * 3000 * 167, "J", "computed")
    b.v(
        4,
        "Refrigeration work at 10 % of Carnot, over a day",
        e * (310 / 143 - 1) / 0.1 / 86400,
        "W",
        "computed",
    )
    b.v(7, "Heat rejected per second over a day", e / 86400, "W", "computed")
    b.n(
        2,
        "Perfusion with protectant, controlled cooling, storage, uniform rewarming, life support.",
    )
    b.n(6, "Thrust: none.")
    b.n(
        8,
        "Cryoprotectants (toxic at the dose needed), liquid nitrogen, magnetic nanoparticles for "
        "rewarming.",
    )
    b.n(
        9,
        "Embryos are stored for years; a vitrified rabbit kidney worked after transplant. "
        "Clinical cooling to about 33 °C lasts days.",
    )
    b.req("Core cooling rate", crit, rate, "K/min", "vs what conduction allows", "fahy2009")
    b.req(
        "Revival of a whole large mammal",
        math.nan,
        1.0,
        "",
        "never shown",
        cls="breakthrough",
        reason="no available technology",
    )
    b.opt("Torpor-like cooling for days or weeks", "difficult", "Lowers metabolism, no freezing.")
    b.opt("Cryopreservation of cells and embryos", "established", "Small enough to cool evenly.")
    b.n(11, "Toxicity of protectants; cracking; uniform rewarming; the brain.")


def _hoverboard(b: Any) -> None:
    m = b.p(5, "mass_kg", 85.0, "kg", "Rider and board")
    a = b.p(5, "area_m2", 0.1, "m²", "Magnet area")
    b.n(
        1,
        "A magnet or superconductor is pushed up by B²/2μ0, but only over a prepared magnetic or "
        "conducting track. Over plain ground a board must push air down.",
    )
    b.cite("griffiths")
    w = b.v(6, "Weight to hold", m * G0, "N", "computed")
    field = b.v(
        1, "Field at the magnet face", math.sqrt(2 * 4e-7 * math.pi * w / a), "T", "computed"
    )
    air = b.v(
        4,
        "Power to hover on air instead (0.3 m² of fans)",
        w**1.5 / math.sqrt(2 * 1.225 * 0.3) / 0.6,
        "W",
        "computed",
    )
    b.v(3, "Battery energy for 10 min on air", air * 600, "J", "computed")
    b.v(5, "Battery for that", air / 6 / PACK_WH_KG, "kg", "computed")
    b.n(
        7,
        "A superconductor needs liquid nitrogen, or cooling power; fans turn their power into "
        "wind and heat.",
    )
    b.n(2, "Levitation magnets, track or fans, cooling, stability control, brakes.")
    b.n(8, "NdFeB magnets; YBCO superconductors; copper or aluminium track.")
    b.n(
        9,
        "Superconducting boards have carried riders on magnetic tracks; maglev trains run "
        "commercially.",
    )
    b.req(
        "Field at the magnet face",
        field,
        0.5,
        "T",
        "vs about 0.5 T at an NdFeB magnet",
        "brandt1989",
    )
    b.req(
        "Riding on any ground",
        math.nan,
        1.0,
        "",
        "only air support works without a track; that is a small multirotor (judgement)",
        cls="difficult",
        reason="needs a track or fans",
    )
    b.opt("Board on a magnetic track", "established", "Demonstrated with riders.")
    b.opt("Fan-lifted platform", "difficult", "Loud, short flights; see personal flight.")
    b.n(11, "Superconductors without cryogens; affordable tracks.")


def _humanoid(b: Any) -> None:
    m = b.p(5, "mass_kg", 70.0, "kg", "Robot mass")
    v = b.p(4, "speed_m_s", 1.3, "m/s", "Walking speed")
    cot = b.p(4, "cost_of_transport", 1.0, "", "Cost of transport (powered humanoid)")
    h = b.p(3, "runtime_h", 8.0, "h", "Working time")
    b.n(
        1,
        "Walking costs energy per weight and distance (cost of transport): about 0.2 for people "
        "and passive-dynamic walkers, ten times more for early humanoids.",
    )
    b.cite("collins2005")
    p = b.v(4, "Locomotion power", cot * m * G0 * v, "W", "computed")
    pt = b.v(4, "With 200 W of computing and sensors", p + 200, "W", "assumed")
    e = b.v(
        3,
        "Energy for the working time, walking a quarter of it",
        (p / 4 + 200) * h * 3600,
        "J",
        "computed",
    )
    bat = b.v(5, "Battery", e / 3600 / PACK_WH_KG, "kg", "computed")
    b.v(7, "Heat", pt, "W", "computed")
    b.v(6, "Ground force, one leg", m * G0, "N", "computed")
    b.n(2, "Actuators, hands, battery, sensing, computing, balance control, safety stop.")
    b.n(8, "Aluminium and composite links, geared permanent-magnet motors, tactile skin.")
    b.n(9, "Humanoid robots walk, climb and handle boxes in pilot projects.")
    b.req("Battery for the working time", bat, 0.15 * m, "kg", "vs 15 % of the robot's mass")
    b.req(
        "Human-level hands and general skill",
        math.nan,
        1.0,
        "",
        "shown for single tasks, not in general",
        cls="difficult",
        reason="judgement",
    )
    b.opt(
        "Wheeled base with two arms", "established", "Most indoor work, a fraction of the energy."
    )
    b.n(11, "Dexterous hands; reliable general control; safe contact with people; run time.")


@dataclass(frozen=True)
class Concept:
    label: str
    pattern: str
    run: Callable[[Any], None]


MODELS: dict[str, Concept] = {
    "cloak": Concept(
        "Invisibility cloak",
        r"invisib\w+ (?:cloak|suit|shield|cape|device|coat|skin)s?|cloaking (?:device|field|suit|system)s?|عباءة\s+(?:ال)?(?:إخفاء|اخفاء)|جهاز\s+(?:ال)?(?:إخفاء|اخفاء)",
        _cloak,
    ),
    "teleport": Concept(
        "Matter teleporter",
        r"teleport(?:er|ers|ation|ing)?|transporter beam|انتقال\s+(?:ال)?آني|(?:ال)?نقل\s+(?:ال)?آني",
        _teleport,
    ),
    "space_elevator": Concept(
        "Space elevator",
        r"space elevators?|orbital (?:tower|tether elevator)s?|مصعد\s+(?:ال)?فضا(?:ء|ئي)",
        _elevator,
    ),
    "force_field": Concept(
        "Force-field barrier",
        r"force[- ]?fields?|(?:energy|deflector) shields?|(?:حقل|مجال)\s+(?:ال)?قوة",
        _force_field,
    ),
    "tractor_beam": Concept("Tractor beam", r"tractor beams?|شعاع\s+(?:ال)?جاذب", _tractor),
    "flying_car": Concept(
        "Flying car",
        r"flying (?:car|taxi|automobile)s?|roadable aircraft|(?:ال)?سيارة\s+(?:ال)?طائرة",
        _flying_car,
    ),
    "brain_interface": Concept(
        "Brain-computer interface",
        r"brain[- ](?:computer|machine) (?:interface|link|implant)s?|neural (?:link|interface|implant)s?|mind[- ]reading (?:device|machine|helmet|headset)s?|(?:cochlear|retinal) implants?|deep brain stimulat\w+|(?:ال)?قراءة\s+(?:ال)?(?:أفكار|افكار)|واجهة\s+(?:ال)?دماغ",
        _bci,
    ),
    "nanobots": Concept(
        "Medical nanorobot",
        r"nano-?(?:ro)?bots?|(?:ال)?روبوتات\s+(?:ال)?نانوية|روبوت\s+نانوي",
        _nanobot,
    ),
    "time_machine": Concept(
        "Time travel",
        r"time (?:machine|travel(?:l?er|l?ing)?(?: device| machine)?)s?|(?:آلة|الة)\s+(?:ال)?زمن|(?:ال)?سفر\s+عبر\s+(?:ال)?زمن",
        _time,
    ),
    "artificial_gravity": Concept(
        "Artificial gravity by rotation",
        r"artificial gravity|rotating space (?:habitat|station)s?|جاذبية\s+(?:ال)?(?:اصطناعية|صناعية)",
        _spin_gravity,
    ),
    "wireless_power": Concept(
        "Wireless power at a distance",
        r"wireless (?:electricity|(?:power|energy) (?:transfer|transmission|beams?|beaming|delivery|grid|across|through|over|at a distance|for|to|from|between|without))|"
        r"wireless(?:ly)? (?:charg\w*|power(?:ed|ing)|recharg\w*)|power beaming|(?:ال)?كهرباء\s+(?:ال)?لاسلكية|(?:ال)?طاقة\s+(?:ال)?لاسلكية",
        _wireless_power,
    ),
    "weather": Concept(
        "Weather control",
        r"weather (?:control|machine|modification)(?:ler|ling)?s?|rain[- ]?making machines?|(?:ال)?تحكم\s+(?:في|ب)\s*(?:ال)?طقس",
        _weather,
    ),
    "assembler": Concept(
        "Matter replicator",
        r"(?:matter|food|molecular) (?:replicator|assembler|compiler)s?|universal (?:replicator|assembler)s?|(?:ناسخ|مستنسخ)\s+(?:ال)?مادة",
        _assembler,
    ),
    "cryosleep": Concept(
        "Suspended animation",
        r"cryo-?sleep|suspended animation|hibernation (?:pod|chamber)s?|cryonics?|سبات\s+(?:ال)?بشري|(?:ال)?تجميد\s+(?:ال)?بشري",
        _cryosleep,
    ),
    "hoverboard": Concept(
        "Levitating board",
        r"hover-?boards?|maglev (?:board|shoe|boot|skateboard)s?|لوح\s+(?:ال)?تزلج\s+(?:ال)?طائر",
        _hoverboard,
    ),
    "humanoid": Concept(
        "Humanoid robot",
        r"humanoids?(?: robots?)?|androids? (?:robot|servant|helper|worker)s?|robot butlers?|روبوت\s+(?:ال)?بشري",
        _humanoid,
    ),
    "star_collector": Concept(
        "Star-scale energy collector",
        r"dyson (?:sphere|swarm|shell|ring|bubble)s?|(?:كرة|غلاف)\s+دايسون",
        grand.dyson,
    ),
    "terraforming": Concept(
        "Terraforming Mars",
        r"terraform\w*|(?:ال)?استصلاح\s+(?:ال)?مريخ",
        grand.terraform,
    ),
    "antimatter": Concept(
        "Antimatter propulsion",
        r"anti-?matter (?:\w+ )?(?:rocket|engine|drive|propulsion|thruster|reactor|ship|starship|fuel|battery|power)\w*|(?:صاروخ|محرك|وقود)\s+(?:ال)?(?:مادة\s+(?:ال)?مضادة|مادة\s+مضادة)",
        grand.antimatter,
    ),
    "wormhole": Concept(
        "Wormhole passage",
        r"worm-? ?holes?|star-? ?gates?|einstein[- ]rosen bridges?|(?:ال)?ثقب\s+(?:ال)?دودي",
        grand.wormhole,
    ),
    "mind_upload": Concept(
        "Copying a mind to a computer",
        r"(?:mind|brain|consciousness) (?:upload|transfer|emulation|cop(?:y|ying))\w*|upload\w* (?:\w+ )?(?:\w+ )?(?:minds?|consciousness|brains?)|(?:نقل|رفع|تحميل)\s+(?:ال)?(?:وعي|عقل)",
        grand.mind_upload,
    ),
    "tube_train": Concept(
        "Vacuum-tube train",
        r"hyper-?loops?|vac(?:uum)?[- ]?(?:tube )?trains?|vactrains?|(?:ال)?هايبرلوب",
        grand.tube_train,
    ),
}
_RX = {
    k: re.compile(rf"(?<!\w)(?:[وفبلك]?ال|[وفبلك])?(?:{m.pattern})(?!\w)", re.IGNORECASE)
    for k, m in MODELS.items()
}
# words that give a concept's phrase an ordinary meaning, for that concept alone
_ORDINARY: dict[str, str] = {
    "force_field": r"molecular|amber|charmm|proteins?|fenc(?:e|es|ing)",
    "hoverboard": r"chargers?|wheels?|insurance",
    "cloak": r"paint|insurance",
    "humanoid": r"phones?",
    "wormhole": r"compost\w*|soil|gardens?",
    "tube_train": r"kids|toys?|cleaner",
    "antimatter": r"hospital|scanner|tomography",
}
# A version which exists: (words that name it, every other word its description may hold, class,
# what exists, reference). One unknown word ("of a car", "without a") and the general model decides:
# the vocabulary is closed, so a new object can never inherit the verdict of the real thing.
_FILLER = (
    r"an?|the|of|for|in|on|with|to|by|using|via|over|between|across|and|two|one|single|from|as|"
    r"device|machine|system|experiment|demonstration|laboratory|lab|km|m|"
    r"small|tiny|microscopic|fib(?:re|er)|optical|laser|sound|acoustic|ultrasonic"
)
_VARIANTS: dict[str, tuple[str, str, str, str, str | None]] = {
    "teleport": (
        r"quantum (?:states?|information|bits?)|qubits?|(?:(?<!using )(?<!with )(?<!by )photons?)|"
        r"(?:photon|qubit) states?",
        r"teleport\w*|quantum|entangle\w*|state|link|network|satellite",
        "established",
        "Quantum states of photons were teleported over 143 km in 2012",
        "ma2012",
    ),
    "weather": (
        r"cloud[- ]seeding|seeding(?: of)? clouds?",
        r"weather|modif\w+|control\w*|rain|snow|hail|making|enhance\w*|aircraft|silver|iodide|"
        r"drones?|suppression|increase",
        "difficult",
        "Cloud seeding is practised; its gain is small and hard to prove",
        "bruintjes1999",
    ),
    "cryosleep": (
        r"(?:(?:human|animal) )?(?:embryos?|sperm|oocytes?|eggs?|(?:blood|stem) cells?|cell lines?|"
        r"tissue samples?)",
        r"cryo\w*|cryonics?|storage|stor(?:e|es|ing)|freez\w*|frozen|preserv\w*|"
        r"liquid|nitrogen|bank|samples?|tank",
        "established",
        "Cells and embryos are stored in liquid nitrogen routinely",
        None,
    ),
    "brain_interface": (
        r"cochlear|deep brain stimulat\w*",
        r"brain|neural|implants?|interfaces?|hearing|deaf\w*|patients?|people|parkinson\W?s?|"
        r"tremor|electrodes?|stimulat\w*|medical|treat\w*",
        "established",
        "Approved implants of this kind are in clinical use; they send signals in, and the word "
        "rate modelled here does not apply",
        None,
    ),
    "tractor_beam": (
        r"beads?|cells?|(?:micro|nano)?particles?|droplets?|microscop\w+",
        r"tractor|beams?|tweezers?|trap\w*|mov(?:e|es|ing)|pull\w*|hold\w*|plastic|glass|living|"
        r"water|that|micron|sized?|micro|levitat\w*",
        "established",
        "Optical tweezers and acoustic traps move small objects",
        "ashkin1986",
    ),
    "artificial_gravity": (
        r"centrifuges?",
        r"artificial|gravity|human|short|arm|radius|ground|based|astronauts?|training|spinning|"
        r"rotating|research|people|crew",
        "established",
        "Short-arm human centrifuges are in use on the ground",
        None,
    ),
}


def variant(key: str, concept: str) -> tuple[bool, str, str, str | None] | None:
    """(the text describes exactly this version, class, what exists, reference) when it names a
    version that exists today."""
    row = _VARIANTS.get(key)
    if not row or not re.search(rf"\b(?:{row[0]})\b", concept, re.IGNORECASE):
        return None
    known = re.compile(rf"(?:{row[0]}|{row[1]}|{_FILLER})", re.IGNORECASE)
    rest = re.sub(rf"\b(?:{row[0]})\b", " ", concept, flags=re.IGNORECASE)
    exact = all(known.fullmatch(w) for w in re.findall(r"[^\W\d_]+(?:'s)?", rest))
    return exact, row[2], row[3], row[4]


def find(concept: str) -> list[tuple[str, str]]:
    """(key, matched words) of every library concept named in the text."""
    out = []
    for k, rx in _RX.items():
        if k in _ORDINARY and re.search(rf"\b(?:{_ORDINARY[k]})\b", concept, re.IGNORECASE):
            continue
        if hit := named(rx, concept):
            out.append((k, hit))
    return out


# ---- the general screen

SIZES: list[tuple[str, float, str]] = [
    (
        r"contact lens(?:es)?|pills?|capsules?|chips?|tattoos?|patch(?:es)?|عدسة|حبة|كبسولة",
        0.01,
        "tiny",
    ),
    (r"palm|pocket|finger|ring|wrist|watch|pen|coin|كف|جيب|إصبع", 0.2, "hand-held"),
    (r"kettles?|toasters?|غلاية", 1.5, "table-top"),
    (r"bi?cycles?|bikes?|scooters?|دراجة", 15.0, "personal vehicle"),
    (r"glove|helmet|glasses|shoe|boot|belt|wearable|headset|قفاز|خوذة|نظارة|حذاء", 1.0, "worn"),
    (r"drones?|(?:quad|multi)-?(?:copters?|rotors?)|ornithopters?|درون", 2.0, "small aircraft"),
    (r"(?:air|aero)planes?|helicopters?|gliders?|طائرة\s+مروحية", 1000.0, "light aircraft"),
    (r"suit|exo-?skeletons?|backpack|jacket|portable|بدلة|حقيبة|سترة|محمول", 10.0, "carried"),
    (
        r"cars?|vehicles?|motorcycles?|boats?|submarines?|robots?|سيارة|مركبة|غواصة|روبوت",
        500.0,
        "vehicle",
    ),
    (
        r"house|building|city|bridge|station|ship|tower|منزل|مبنى|مدينة|جسر|محطة|سفينة|برج",
        1e5,
        "structure",
    ),
]


@dataclass(frozen=True)
class Function:
    name: str
    words: str
    power: Callable[[float], float] | None  # W from the mass in kg; None: no honest estimate
    principle: str
    parts: str
    materials: str
    nearest: str
    gap: str
    other: str
    ref: str | None


def _ground(m: float) -> float:  # rolling at 1.4 m/s (small) to 15 m/s (vehicle), Crr 0.015
    v = 1.4 if m < 200 else 15.0
    return 0.015 * m * G0 * v / 0.7 + (0.5 * 1.225 * 0.6 * v**3 / 0.7 if m >= 200 else 0)


FUNCTIONS: list[Function] = [
    Function(
        "travels in space",
        r"rockets?|space-?(?:ships?|crafts?)|starships?|interstellar|satellites?|orbit\w*|صاروخ|(?:ال)?سفينة\s+(?:ال)?فضا\w+|قمر\s+صناعي",
        None,
        "Rocket equation: Δv = vₑ·ln(m₀/m₁); the propellant share grows exponentially with Δv",
        "engine, propellant, guidance, thermal protection",
        "aluminium-lithium or steel tanks, ceramic heat shields",
        "launch vehicles and ion-propelled probes",
        "the Δv wanted against the exhaust speed available",
        "a smaller payload or a longer trip",
        "goldstein",
    ),
    Function(
        "supplies energy",
        r"generat\w*|power (?:plants?|stations?|source|core)|turbines?|reactors?|harvest\w*|energy source|يولد|مولد|محطة\s+طاقة|توليد",
        None,
        "A generator converts a source; it never creates energy, so the source sets the limit",
        "source, converter, storage, control",
        "copper, steel and semiconductors",
        "generators, solar panels and batteries",
        "the size of the source: name it to get a number",
        "a proven source with storage",
        "callen1985",
    ),
    Function(
        "flies or hovers",
        r"fl(?:y|ies|ying|oats?|oating)|(?:air|aero)planes?|hovercrafts?|hover\w*|levitat\w*|airborne|drones?|helicopters?|(?:quad|multi)-?(?:copters?|rotors?)|ornithopters?|aircraft|يطير|طائر\w*|يحلق|تحليق",
        lambda m: (m * G0) ** 1.5 / math.sqrt(2 * 1.225 * max(0.02, m / 20)) / 0.6,
        "Flight: air is pushed down; hover power is T^1.5/√(2ρA) over the figure of merit",
        "rotors or wing, drives, flight control",
        "carbon-fibre rotors and arms",
        "multirotors and small aircraft",
        "energy per mass for useful flight times",
        "a fixed wing for longer flights",
        "leishman",
    ),
    Function(
        "moves on the ground",
        r"bi?cycles?|bikes?|scooters?|trains?|trucks?|mov(?:e|es|ing)|driv(?:e|es|ing)|walk\w*|crawl\w*|roll\w*|climb\w*|vehicle|car|يتحرك|يمشي|يسير|سيارة|مركبة",
        _ground,
        "Rolling: force = Crr·m·g plus drag at speed",
        "drive motors, wheels or legs, steering",
        "aluminium frame, rubber tyres",
        "electric vehicles and mobile robots",
        "range and rough ground",
        "wheels instead of legs where floors allow",
        "gillespie",
    ),
    Function(
        "lifts or applies force",
        r"lift\w*|carr(?:y|ies|ying)|grip\w*|push\w*|pull\w*|strength|strong|exo\w*|يرفع|يحمل|يدفع|قوة",
        lambda m: max(5.0, 0.5 * m * G0 * 0.5 / 0.5),
        "Work: m·g·h per lift; holding a load still needs motor current or a brake",
        "actuators, gears, force sensing, brake",
        "steel gears, aluminium links",
        "industrial manipulators, lift assists and commercial wearable supports",
        "torque per mass of small actuators",
        "a counterbalance or spring to carry the static load",
        "goldstein",
    ),
    Function(
        "heats or cools",
        r"kettles?|ovens?|stoves?|fridges?|refrigerat\w*|مضخة\s+حرارية|غلاية|ثلاجة|heat\w*|warm\w*|cool\w*|freez\w*|temperature|thermal|يسخن|يبرد|تبريد|تسخين|حرارة",
        lambda m: max(10.0, 50 * m**0.5),
        "Heat pumping: work ≥ Q·(Th/Tc − 1); every watt used must leave through a surface",
        "heater or heat pump, heat sink, insulation",
        "copper, aluminium, aerogel",
        "heat pumps and thermoelectric coolers",
        "heat rejection from small surfaces",
        "phase-change storage for short use",
        "incropera",
    ),
    Function(
        "shows or emits light",
        r"light\w*|glow\w*|display\w*|project\w*|illuminat\w*|lamp|screen|laser|ضوء|يضيء|شاشة|مصباح",
        lambda m: max(1.0, 5 * m**0.5),
        "Light: at most 683 lm/W; real white LEDs give 100-200 lm/W",
        "LEDs or laser diodes, optics, driver",
        "GaN LEDs, optical polymers",
        "LED lighting and displays",
        "brightness against daylight",
        "reflective displays, which need little power",
        None,
    ),
    Function(
        "senses or recognises",
        r"sens(?:e|es|ing|or|ors)|detect\w*|read(?:s|ing)?|recogni[sz]\w*|monitor\w*|scan\w*|see(?:s|ing)?|camera|يستشعر|يكشف|يقرأ|مراقبة",
        lambda _m: 2.0,
        "Sensing: signal against noise in the bandwidth used",
        "sensors, amplifiers, processor",
        "silicon sensors, printed circuits",
        "phone-class cameras, radar and inertial sensors",
        "false alarms in real conditions",
        "several cheap sensors fused together",
        "shannon1948",
    ),
    Function(
        "thinks, talks or connects",
        r"think\w*|talk\w*|speak\w*|ai|intelligen\w*|smart|comput\w*|communicat\w*|wireless|translat\w*|ذكي|يتحدث|يترجم|ذكاء",
        lambda m: 10.0 if m < 200 else 200.0,
        "Information: capacity B·log2(1 + S/N); computing costs energy per operation",
        "processor, memory, radio, software",
        "silicon, printed circuits",
        "phones and edge computers running neural networks",
        "reliability of the decisions",
        "computing off the device over a link",
        "shannon1948",
    ),
    Function(
        "makes or changes matter",
        r"mak(?:e|es|ing)|print\w*|build\w*|clean\w*|purif\w*|filter\w*|cut\w*|weld\w*|recycl\w*|convert\w*|turn\w*|extract\w*|يصنع|ينظف|يحول|يطبع|تنقية",
        lambda m: max(50.0, 30 * m**0.7),
        "Transformation: at least the change in free energy, in practice many times more",
        "process chamber, feed, separation, control",
        "corrosion-resistant steel, ceramics",
        "3D printers, chemical reactors and membranes",
        "throughput and purity together",
        "a central plant instead of a small device",
        "callen1985",
    ),
    Function(
        "treats or helps the body",
        r"heal\w*|medic\w*|therap\w*|diagnos\w*|patient|body|health|sleep|يعالج|علاج|طبي|صحة|جسم",
        lambda _m: 5.0,
        "Dose and response: energy or drug delivered to tissue within safe limits",
        "applicator, dosing, monitoring, safety cut-off",
        "biocompatible polymers, titanium",
        "approved medical devices of the same kind",
        "clinical evidence",
        "established treatment with better monitoring",
        None,
    ),
]


# "lifts a car", "carries people": the object is not the device
_OBJECT = re.compile(
    r"\b((?:lift|carr|pull|push|mov|tow|throw|grab|hold)\w*)\s+(?:an? |the |up |whole )*\w+",
    re.IGNORECASE,
)


def functions_of(text: str) -> list[Function]:
    """Functions named in the text; Arabic verbs match with either third-person prefix."""
    text = _OBJECT.sub(r"\1", text)
    out = []
    for f in FUNCTIONS:
        words = f.words.replace("|ي", "|[يت]")
        if re.search(rf"(?<!\w)(?:و?ال|و)?(?:{words})(?!\w)", text, re.I):
            out.append(f)
    return out


def general(b: Any, concept: str) -> None:
    """Functional decomposition with textbook relations; the claim itself stays unmodelled.
    A number appears only for a function named in the text or from a value the user gave."""
    found = functions_of(concept)
    own = _OBJECT.sub(r"\1", concept)
    sized = next(
        ((m, n) for rx, m, n in SIZES if re.search(rf"(?<!\w)(?:ال)?(?:{rx})(?!\w)", own, re.I)),
        None,
    )
    # the estimates scale with mass, so without a size in the text there is nothing to scale
    timed = [(f, f.power) for f in found if f.power and (sized or "mass_kg" in b.params)]
    powered = "power_w" in b.params or bool(timed)
    b.n(
        1,
        "Read from the description: "
        + (
            "it " + "; ".join(f.name for f in found) + "."
            if found
            else "no function VECTOR recognises, so only general limits are stated."
        ),
    )
    b.n(
        1,
        "Energy, momentum and charge are conserved, and entropy does not fall: whatever it does, "
        "the energy comes from a store or a gradient, and the losses leave as heat.",
    )
    b.cite("callen1985")
    for f in found:
        b.n(1, f.principle + ".")
        if f.ref:
            b.cite(f.ref)
    m = None
    if timed or "mass_kg" in b.params:
        size, label = sized or (5.0, "size not stated")
        m = b.p(5, "mass_kg", size, "kg", f"Device mass ({label})")
    if powered:
        _budget(b, timed, m, found)
    else:
        if "runtime_h" in b.params:
            b.p(3, "runtime_h", 1.0, "h", "Run time")
        wanted = [
            ("mass_kg", "Device mass", "kg"),
            ("power_w", "Average useful power", "W"),
            ("runtime_h", "Run time", "h"),
        ]
        b.asks = [w for w in wanted if w[0] not in b.params]
        why = (
            "the description gives no size or power to scale from"
            if found
            else "the description names no function VECTOR recognises"
        )
        b.n(3, f"Not estimated: {why}. Give power_w and runtime_h, and it is power × time.")
        b.n(4, "Not estimated: give power_w, or say what the device does and how much of it.")
        if m is None:
            b.n(5, "Not estimated: give mass_kg.")
        b.n(6, "Thrust matters only if it must fly or accelerate: then at least its weight.")
        b.n(7, "Every watt drawn ends as heat; without a power figure the heat is open too.")
    parts = [f.parts for f in found] or ["the part that does the claimed job (not identified)"]
    b.n(2, "Energy store and power conversion; " + "; ".join(parts) + "; structure; safety.")
    if found:
        b.n(8, "; ".join(dict.fromkeys(f.materials for f in found)) + ".")
        b.n(9, "Nearest by function: " + "; ".join(f.nearest for f in found) + ".")
    else:
        b.n(8, "Open: materials follow from what the device must do.")
        b.n(9, "None could be named from the description.")
    b.req(
        "The claimed effect itself",
        math.nan,
        1.0,
        "",
        "whether the claimed combination works is not modelled",
        None,
        "unknown",
        reason="not modelled",
    )
    b.caveats.append(
        "No specific model exists for this concept. "
        + (
            "The numbers are order-of-magnitude estimates from its functions and mass; give "
            "power_w, mass_kg and runtime_h to sharpen them."
            if powered
            else "No numbers are shown, because nothing in the description supports one; say what "
            "it does, or give mass_kg, power_w and runtime_h."
        )
    )
    for f in found:
        b.n(11, f"To close: {f.gap} ({f.name}).")
        b.n(12, f"Consider {f.other}.")
    if not found:
        b.n(11, "Say what it does (moves, lifts, heats, senses, shows, makes) and how much of it.")
        b.n(12, "Split it into parts with one function each and analyse them separately.")
    b.n(12, "Build the smallest demonstrator of the least certain function first.")


def _budget(b: Any, timed: list[Any], m: float | None, found: list[Function]) -> None:
    """Energy, battery, fuel and heat for the power given or estimated from the functions."""
    if "duration_s" in b.params:
        secs = b.p(3, "duration_s", 3600.0, "s", "Run time")
    else:
        secs = 3600 * b.p(3, "runtime_h", 1.0, "h", "Run time")
    eff = b.p(7, "efficiency", 0.8, "", "Efficiency from store to function")
    if "power_w" in b.params:
        total = b.p(4, "power_w", 1.0, "W", "Average useful power")
    else:
        assert m is not None
        watts = [(f, power(m)) for f, power in timed]
        for f, w in watts:
            b.v(
                4,
                f"Power: {f.name}",
                w,
                "W",
                "assumed",
                None,
                "order-of-magnitude estimate from the mass",
            )
        total = b.v(4, "Total useful power", sum(w for _, w in watts), "W", "computed")
    skipped = [f.name for f in found if f.power is None]
    if skipped and "power_w" not in b.params:
        b.n(4, "Not included, no honest estimate: " + "; ".join(skipped) + ".")
    draw = b.v(4, "Power drawn from the store", total / eff, "W", "computed")
    e = b.v(3, "Energy for the run time", draw * secs, "J", "computed")
    pack = b.v(5, "Battery at 175 Wh/kg", e / 3600 / PACK_WH_KG, "kg", "computed")
    b.v(7, "Heat to reject (losses)", draw - total, "W", "computed")
    if m is None:
        b.n(6, "Give mass_kg to size the thrust and to check the battery against the mass.")
        return
    share = b.p(5, "battery_share", 0.3, "", "Battery share of the mass")
    store = share * m
    b.v(
        3,
        "Specific energy needed",
        e / 3600 / store,
        "Wh/kg",
        "computed",
        note="for the store's share of the mass",
    )
    b.v(
        7,
        "Surface temperature rise at 10 W/(m²·K)",
        (draw - total) / (10 * 0.06 * m ** (2 / 3)),
        "K",
        "computed",
        "incropera",
        "surface scaled from the mass",
    )
    if any(f.name.startswith("flies") for f in found):
        b.v(6, "Thrust to hover", m * G0, "N", "computed")
    else:
        b.v(6, "Support force", m * G0, "N", "computed", note="nothing in the text needs thrust")
    for name, need in (
        ("Battery for the run time", pack),
        ("Fuel at 30 % conversion for the run time", e / (43e6 * 0.3)),
    ):
        b.req(name, need, store, "kg", "vs the store's share of the mass", group="energy store")
