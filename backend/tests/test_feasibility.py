"""Fiction-to-feasibility analyzer (Directive #6 M9): the 13 steps, five classes, the five
benchmark concepts against hand-computed references, and the Guardian-gated tool."""

from __future__ import annotations

import asyncio
import math
from pathlib import Path
from typing import Any

import pytest

from vector.feasibility import CLASSES, analyze, classify_ratio
from vector.feasibility.analyze import (
    REFERENCES,
    STEPS,
    detect_category,
    dt_reactivity,
    lawson_triple,
)
from vector.guardian import AuditLog, Guardian
from vector.guardian.models import CAPABILITIES, Risk
from vector.kernel.events import EventBus
from vector.persistence import Database
from vector.tools import ToolRegistry, ToolService, builtin_tools

BENCHMARKS = {
    "Palm-sized fusion power source": ("power_source", "breakthrough"),
    "Personal flight pack": ("flight", "difficult"),
    "Self-healing armour": ("protective", "breakthrough"),
    "Smart adhesive fibre": ("adhesive_fibre", "established"),
    "Gesture-controlled holographic display": ("display", "inconsistent"),
}


def _value(a: dict[str, Any], name: str) -> float:
    for s in a["steps"]:
        for v in s["values"]:
            if v["name"].startswith(name):
                return float(v["value"])
    raise KeyError(name)


def _req(a: dict[str, Any], name: str) -> dict[str, Any]:
    return next(r for r in a["requirements"] if r["name"].startswith(name))


def test_ratio_classes_and_ordering() -> None:
    assert CLASSES == ("established", "difficult", "breakthrough", "unknown", "inconsistent")
    assert classify_ratio(0.5) == "established" and classify_ratio(1.0) == "established"
    assert classify_ratio(2.9) == "difficult" and classify_ratio(3.1) == "breakthrough"
    assert classify_ratio(math.nan) == "unknown" and classify_ratio(-1) == "unknown"


@pytest.mark.parametrize(("concept", "expected"), list(BENCHMARKS.items()))
def test_benchmarks_have_13_steps_labelled_values_and_real_references(
    concept: str, expected: tuple[str, str]
) -> None:
    a = analyze(concept)
    assert (a["category"], a["classification"]["class"]) == expected
    assert [s["title"] for s in a["steps"]] == list(STEPS) and len(a["steps"]) == 13
    assert all(s["values"] or s["notes"] for s in a["steps"])  # no empty step
    for s in a["steps"]:
        for v in s["values"]:
            assert v["evidence"] in ("computed", "reference", "assumed", "input")
            assert math.isfinite(v["value"])
            if v["evidence"] == "reference":
                assert v["ref"] in REFERENCES  # reference data always cites its source
    assert a["references"] and all(r["key"] in REFERENCES for r in a["references"])
    assert a["evidence_counts"]["computed"] >= 3
    assert a["options"] and a["best_path"]["class"] in CLASSES
    assert "not validated engineering models" in a["disclaimer"]


def test_fusion_numbers_match_hand_calculation() -> None:
    a = analyze("palm-sized fusion reactor")
    # 1 MW for 1 h at 30 % conversion: 1.2e10 J of fusion / 17.6 MeV × 5.03 u of D+T
    fuel_mg = 3.6e9 / 0.3 / (17.6 * 1.602176634e-13) * 5.03 * 1.66053906660e-27 * 1e6
    assert _value(a, "D-T fuel burned") == pytest.approx(fuel_mg, rel=1e-3)
    assert fuel_mg == pytest.approx(35.5, abs=0.1)
    dens = 1e6 / 0.3 / 5e-4
    n = math.sqrt(4 * dens / (dt_reactivity(15) * 17.6 * 1.602176634e-13))
    assert _value(a, "Required ion density") == pytest.approx(n, rel=1e-3)
    b = math.sqrt(2 * 1.25663706212e-6 * 2 * n * 15 * 1.602176634e-16 / 0.05)
    assert _value(a, "Confining magnetic field") == pytest.approx(b, rel=1e-3)
    assert _req(a, "Fuel mass")["class"] == "established"  # fuel itself is no problem
    assert _req(a, "Neutron wall load")["ratio"] > 100
    assert _value(a, "Li-ion mass") == pytest.approx(3.6e9 / (250 * 3600), rel=1e-3)


def test_flight_closes_the_mass_loop_and_treats_energy_stores_as_alternatives() -> None:
    a = analyze("personal jetpack")
    m_dry = 80 + 25
    area = 2 * math.pi * 0.3**2 / 4
    # electric with small fans: m_b = c (m_dry + m_b)^1.5 has no solution
    c = 600 * 9.80665**1.5 / (math.sqrt(2 * 1.225 * area) * 0.7 * 0.85 * 250 * 0.7 * 3600)
    assert c == pytest.approx(0.0835, rel=1e-2)
    assert 1.5 * c * (m_dry) ** 0.5 > 1  # f(m) = c(m_dry+m)^1.5 - m rises from f(0) > 0
    batt = _req(a, "Battery mass")
    assert batt["need"] is None and batt["reason"] == "mass does not close"
    # turbojet: dm/dt = -g · TSFC · m, so m_f = m_dry (e^k - 1)
    k = 9.80665 * 0.157 / 6
    assert _value(a, "Turbojet fuel mass") == pytest.approx(m_dry * math.expm1(k), rel=1e-3)
    assert _req(a, "Turbojet fuel mass")["ratio"] == pytest.approx(30.72 / 15, rel=1e-2)
    # the verdict takes the better of the two energy stores, not the worse
    assert a["classification"]["class"] == "difficult"
    assert a["best_path"]["option"] == "Small turbojets"
    opts = {o["name"]: o["class"] for o in a["options"]}
    assert opts["Electric, two 1.5 m rotors"] == "difficult"  # 24.7 kg of battery closes


def test_inputs_override_assumptions_and_are_labelled() -> None:
    a = analyze("flight pack", params={"energy_budget_kg": 60.0, "rotor_m": 1.0})
    assert a["classification"]["class"] == "established"
    vals = [v for s in a["steps"] for v in s["values"] if v["note"] == "parameter energy_budget_kg"]
    assert vals and vals[0]["evidence"] == "input" and vals[0]["value"] == 60.0
    assert analyze("flight pack", params={"warp": 1.0})["ignored_params"] == ["warp"]


def test_display_free_space_is_inconsistent_unless_a_medium_is_used() -> None:
    a = analyze("floating hologram display")
    assert _req(a, "Image visible from all directions")["class"] == "inconsistent"
    pitch = 532e-9 / (2 * math.sin(math.radians(45))) * 1e9
    assert _value(a, "Pixel pitch") == pytest.approx(pitch, rel=1e-3)
    names = {o["name"] for o in a["options"]}
    assert "Photophoretic-trap volumetric display" in names
    assert any(n.startswith("Aerial real-image display") for n in names)
    b = analyze("floating hologram display", params={"free_space": 0.0})
    assert b["classification"]["class"] == "breakthrough"


def test_adhesive_fibre_stays_inside_the_safety_boundary() -> None:
    a = analyze("smart adhesive fibre")
    text = " ".join(n for s in a["steps"] for n in s["notes"])
    assert "outside VECTOR's safety boundary" in text
    d = 2 * math.sqrt(800 * 3 / 1.1e9 / math.pi) * 1000
    assert _value(a, "Single-fibre diameter") == pytest.approx(d, rel=1e-3)
    # adhesion rows are alternatives: Bartlett 2012 synthetic adhesive (3e5 Pa) closes the pad
    assert _req(a, "Contact area at synthetic adhesion")["ratio"] == pytest.approx(0.8, rel=1e-3)
    assert _req(a, "Contact area at gecko adhesion")["class"] == "difficult"
    assert a["classification"]["class"] == "established"


def test_unknown_concept_is_unknown_and_arabic_is_detected() -> None:
    a = analyze("a device that polishes moonlight")
    assert a["category"] is None and a["classification"]["class"] == "unknown"
    assert a["model"]["name"] == "general screen" and a["caveats"]
    assert _req(a, "The claimed effect itself")["reason"] == "not modelled"
    assert all(s["values"] or s["notes"] for s in a["steps"])  # 13 non-empty steps here too
    assert detect_category("مفاعل اندماج بحجم الكف") == "power_source"
    assert detect_category("حقيبة طيران شخصية") == "flight"


def test_tool_is_r0_and_runs_through_guardian(tmp_path: Path) -> None:
    assert CAPABILITIES["feasibility.model"].min_risk == Risk.R0
    ws = tmp_path / "ws"
    ws.mkdir()
    db = Database.open(tmp_path / "tools.db")
    try:
        reg = ToolRegistry(db)
        for t in builtin_tools():
            reg.register(t)
        d = next(t.definition for t in builtin_tools() if t.definition.id == "feasibility.analyze")
        assert d.risk == 0 and d.required_capabilities == ("feasibility.model",)
        svc = ToolService(db, reg, Guardian(AuditLog(tmp_path / "audit.db"), EventBus(), [ws]))
        rec = asyncio.run(
            svc.submit(
                "feasibility.analyze", {"concept": "Personal flight pack"}, actor="user:owner"
            )
        )
        assert rec.status == "completed", rec.error
        out = rec.result["output"]
        assert out["data"]["classification"]["class"] == "difficult"
        assert "Difficult but feasible" in out["text"] and "Small turbojets" in out["text"]
        bad = asyncio.run(
            svc.submit("feasibility.analyze", {"concept": "x" * 500}, actor="user:owner")
        )
        assert bad.status != "completed"
    finally:
        db.close()


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("efficiency", 0.0),
        ("efficiency", 2.0),
        ("volume_l", 0.0),
        ("rotor_m", -1.0),
        ("view_angle_deg", 180.0),
        ("heal_time_s", 0.0),
        ("pad_area_m2", 0.0),
        ("beta", 0.0),
    ],
)
def test_out_of_range_parameters_are_rejected_with_a_reason(key: str, value: float) -> None:
    from vector.feasibility.analyze import ParameterError

    concept = {
        "efficiency": "fusion reactor",
        "volume_l": "fusion reactor",
        "beta": "fusion reactor",
        "rotor_m": "jetpack",
        "view_angle_deg": "holographic display",
        "heal_time_s": "self-healing armour",
        "pad_area_m2": "adhesive fibre",
    }[key]
    with pytest.raises(ParameterError, match=key):
        analyze(concept, params={key: value})


@pytest.mark.parametrize("concept", [*BENCHMARKS, "a time machine", "a lamp"])
def test_output_is_strict_json_without_nan_or_infinity(concept: str) -> None:
    import json

    a = analyze(concept)
    json.dumps(a, allow_nan=False)
    for r in a["requirements"]:
        assert (r["ratio"] is None) == (r["reason"] is not None)


@pytest.mark.parametrize(
    "concept",
    [
        "Perpetual motion generator",
        "Free energy magnet motor",
        "Reactionless EmDrive thruster",
        "Antigravity levitation belt",
        "Warp drive starship",
        "جهاز حركة دائمة",
    ],
)
def test_physics_violations_are_screened_before_any_model(concept: str) -> None:
    a = analyze(concept)
    assert a["classification"]["class"] == "inconsistent"
    assert a["model"]["routing"] == "physics screen" and a["category"] is None
    assert a["references"] and all(s["values"] or s["notes"] for s in a["steps"])
    assert a["options"]  # nearest real alternatives


@pytest.mark.parametrize(
    "concept",
    [
        "Solar battery charger",
        "Carbon fibre bicycle frame",
        "Fiber optic display cable",
        "Diesel generator",
        "Self-healing concrete",
    ],
)
def test_unrelated_concepts_are_not_forced_into_a_benchmark_model(concept: str) -> None:
    a = analyze(concept)
    assert a["category"] is None and a["classification"]["class"] == "unknown"


def test_general_screen_uses_the_given_numbers_and_stays_unknown() -> None:
    p = {"power_w": 500.0, "duration_s": 3600.0, "mass_kg": 10.0}
    a = analyze("a cordless tool", params=p)
    # 500 W / 0.8 for an hour from 30 % of 10 kg
    assert _value(a, "Specific energy needed") == pytest.approx(500 / 0.8 / 3.0, rel=1e-3)
    assert _req(a, "Battery for the run time")["class"] == "difficult"
    assert a["classification"]["class"] == "unknown"  # an energy budget does not prove the claim


# (concept, model, class, a value it must compute, that value worked out by hand)
LIBRARY = [
    ("Invisibility cloak", "cloak", "breakthrough", "Extra delay to hide", 1 / 299792458),
    ("Teleporter", "teleport", "breakthrough", "Atoms (as water)", 80 / 0.018 * 3 * 6.02214e23),
    ("Space elevator", "space_elevator", "breakthrough", "Taper ratio, power of ten", 11.31),
    ("Force field", "force_field", "breakthrough", "Magnetic field with the same pressure", 0.5046),
    (
        "Tractor beam",
        "tractor_beam",
        "breakthrough",
        "Light power to hold it (perfect mirror)",
        9.80665 * 299792458 / 2,
    ),
    ("Flying car", "flying_car", "difficult", "Hover thrust", 14710),
    (
        "Brain-computer interface",
        "brain_interface",
        "difficult",
        "Information rate at 10 bit per word",
        25,
    ),
    ("Medical nanobots", "nanobots", "breakthrough", "Reynolds number", 2e-5),
    ("A time machine", "time_machine", "unknown", "Speed needed", math.sqrt(0.75)),
    ("Artificial gravity", "artificial_gravity", "difficult", "Radius", 223.6),
    (
        "Wireless power transmission",
        "wireless_power",
        "breakthrough",
        "Beam efficiency by diffraction",
        0.07208,
    ),
    ("Weather control machine", "weather", "breakthrough", "Water", 1e9),
    ("Matter replicator", "assembler", "breakthrough", "Atoms to place (as carbon)", 1.5055e25),
    ("Cryosleep pod", "cryosleep", "breakthrough", "Conduction time constant, r²/(5.78 α)", 17796),
    ("Hoverboard", "hoverboard", "difficult", "Field at the magnet face", 0.1447),
    ("A humanoid robot butler", "humanoid", "difficult", "Locomotion power", 70 * 9.80665 * 1.3),
    # 4π(1.496e11)² × 0.1 kg/m²
    ("Dyson sphere", "star_collector", "breakthrough", "Mass of the collectors", 2.8124e22),
    # 30 kPa × 1.444e14 m² / 3.71 m/s²
    ("Terraforming Mars", "terraforming", "breakthrough", "Gas needed on Mars", 1.16765e18),
    # (γ − 1) m c² / 0.3 / 2c² at 0.1 c with 10 t
    ("Antimatter rocket engine", "antimatter", "breakthrough", "Antimatter needed", 83.97),
    ("Wormhole portal", "wormhole", "unknown", "Size of the negative mass, r c²/G", 1.34659e27),
    ("Mind uploading", "mind_upload", "breakthrough", "Total synapses", 1.72e14),
    # ½ (100/(287·293)) 300² · 3
    ("Hyperloop", "tube_train", "difficult", "Air drag (Cd 1)", 160.54),
]


@pytest.mark.parametrize(("concept", "key", "cls", "name", "value"), LIBRARY)
def test_library_concepts_get_their_own_physics(
    concept: str, key: str, cls: str, name: str, value: float
) -> None:
    a = analyze(concept)
    assert a["category"] == key and a["classification"]["class"] == cls, a["requirements"]
    assert _value(a, name) == pytest.approx(value, rel=2e-3)
    assert all(s["values"] or s["notes"] for s in a["steps"])
    for step in (3, 4, 5, 7):  # energy, power, mass and heat are numbers or a stated reason
        assert a["steps"][step - 1]["values"] or a["steps"][step - 1]["notes"]
    assert a["references"] and a["options"] and a["steps"][10]["notes"]


def test_every_library_model_is_covered_and_offered_by_the_tool() -> None:
    from typing import get_args

    from vector.feasibility.analyze import CATEGORIES
    from vector.feasibility.concepts import MODELS
    from vector.tools.feasibility import Category

    assert {row[1] for row in LIBRARY} == set(MODELS)
    assert set(get_args(Category)) == set(CATEGORIES) | set(MODELS)


def test_extreme_parameters_never_give_nan_or_a_crash() -> None:
    import json

    from vector.feasibility.analyze import _BOUNDS, _POSITIVE, LABELS, ParameterError

    for cat in [*LABELS, None]:
        base = analyze("wearable widget that lifts", cat)
        keys = [
            v["note"].removeprefix("parameter ")
            for s in base["steps"]
            for v in s["values"]
            if v["note"].startswith("parameter ")
        ]
        assert keys
        for k in keys:
            lo, hi, _ = _BOUNDS.get(k, _POSITIVE)
            for x in (max(lo, 1e-9), hi * 0.999):
                try:
                    a = analyze("wearable widget that lifts", cat, {k: x})
                except ParameterError:
                    continue
                json.dumps(a, allow_nan=False)


@pytest.mark.parametrize("minutes", [30, 45, 47, 60, 90, 240])
def test_long_flights_get_a_fuel_mass_and_never_a_softer_class(minutes: float) -> None:
    a = analyze("Personal flight pack", params={"flight_min": minutes})
    # Breguet: the fuel burn follows the falling weight
    fuel = 105 * math.expm1(9.80665 * 0.157 * minutes / 60)
    assert _req(a, "Turbojet fuel mass")["need"] == pytest.approx(fuel, rel=1e-3)
    assert "nan" not in str(a).lower()
    assert a["classification"]["class"] == "breakthrough"


def test_fusion_battery_option_follows_the_inputs() -> None:
    a = analyze("palm-sized fusion reactor", params={"mass_kg": 2.0, "runtime_h": 5.0})
    text = next(o["summary"] for o in a["options"] if "batter" in o["name"])
    assert "500 Wh" in text and "100 W for 5 h" in text


@pytest.mark.parametrize(
    "concept",
    [
        "Anti-gravity",
        "Perpetuum mobile",
        "Quantum entanglement communicator",
        "100 % efficient heat engine",
        "A water-powered car",
        "Instant communication across light-years",
    ],
)
def test_more_wordings_of_impossible_claims_are_screened(concept: str) -> None:
    assert analyze(concept)["classification"]["class"] == "inconsistent"


@pytest.mark.parametrize(
    "concept",
    [
        "Quantum key distribution with entanglement",
        "AMBER force field for proteins",
        "Water-powered mill",
        "Wireless power bank",
        "Android phone app",
        "Hoverboard charger",
        "Time machine novel",
        "Anti-gravity treadmill",
    ],
)
def test_real_things_do_not_trigger_the_library_or_the_screen(concept: str) -> None:
    a = analyze(concept)
    assert a["category"] is None and a["classification"]["class"] == "unknown", a["model"]


def test_adhesive_verdict_carries_the_smooth_glass_caveat() -> None:
    assert "smooth glass" in " ".join(analyze("smart adhesive fibre")["caveats"])


def test_dt_reactivity_matches_the_published_table() -> None:
    # Bosch & Hale 1992, table VIII: 1.136e-16 and 4.330e-16 cm3/s at 10 and 20 keV
    assert dt_reactivity(10) == pytest.approx(1.136e-22, rel=0.005)
    assert dt_reactivity(20) == pytest.approx(4.330e-22, rel=0.005)
    # the ignition triple product has its well-known minimum of about 3e21 near 14 keV
    best = min(range(5, 41), key=lawson_triple)
    assert 12 <= best <= 16 and lawson_triple(best) == pytest.approx(3e21, rel=0.1)
    cold = analyze("fusion reactor", params={"plasma_keV": 5.0})
    assert _value(cold, "Required ion density") > _value(
        analyze("fusion reactor"), "Required ion density"
    )


# From the independent review of 2026-12-22: every one of these got a wrong verdict.
NOT_CLAIMS = """A robot hand that moves softly|Drone that lands swiftly|Conveyor system drive
Gibbs free energy calculator|Free energy perturbation software for drug binding
Propellantless solar sail|Holographic security sticker|Holographic data storage
Holographic microscope|Fusion 360 plugin for parametric parts|Fusion cuisine cooking robot
Chemical batch reactor for biodiesel|Bioreactor for algae|Hydrogen fuel cell power source
Portable power source for camping|Low-power core memory|Gecko terrarium heater|Armoured cable
Not a fusion device, just a battery charger|مفاعل كيميائي|Butterfly-shaped hover toy
Endless energy drink|Antigravity yoga hammock|Warp drive board game|FTL flash memory controller
Fusion splicer power supply|Personal flight insurance|Head-up holographic display for a car
Free energy from my solar panels at noon|A lift that is not reactionless
Gecko-print phone case|Fibre optic lamp|Hovercraft ferry|Web server"""


@pytest.mark.parametrize("concept", NOT_CLAIMS.replace("\n", "|").split("|"))
def test_ordinary_things_get_no_forced_verdict(concept: str) -> None:
    a = analyze(concept)
    assert a["category"] is None and a["classification"]["class"] == "unknown", a["model"]


@pytest.mark.parametrize(
    ("concept", "category"),
    [
        ("A pocket reactor powered by nuclear fusion", "power_source"),
        ("Jet-pack for commuters", "flight"),
        ("A backpack that lets a person fly", "flight"),
        ("Armour that heals itself after an impact", "protective"),
        ("Gecko-inspired thread for climbing", "adhesive_fibre"),
        ("Holographic interface controlled by hand", "display"),
        ("A hologram floating above my desk", "display"),
        ("درع ذاتي الإصلاح", "protective"),
        ("شاشة هولوغرافية", "display"),
    ],
)
def test_clear_descriptions_are_routed(concept: str, category: str) -> None:
    a = analyze(concept)
    assert a["category"] == category and a["model"]["matched"]


@pytest.mark.parametrize(
    "concept",
    [
        "Machine that creates energy from nothing",
        "Engine that needs no fuel and runs forever",
        "A motor that delivers more power than it consumes",
        "Propellantless thruster for satellites",
        "Boots that switch off gravity",
        "Radio that sends messages faster than light",
    ],
)
def test_claims_against_a_law_are_caught_in_other_words(concept: str) -> None:
    a = analyze(concept)
    assert a["classification"]["class"] == "inconsistent" and a["model"]["matched"]


def test_thin_or_mixed_evidence_only_suggests_models() -> None:
    a = analyze("Plasma lamp")
    assert a["category"] is None
    assert [s["category"] for s in a["model"]["suggestions"]] == ["power_source"]
    both = analyze("Fusion-powered jetpack")
    assert both["category"] is None
    assert {"power_source", "flight"} <= {s["category"] for s in both["model"]["suggestions"]}
    chosen = analyze("Plasma lamp", category="power_source")
    assert chosen["model"]["routing"] == "chosen" and chosen["category"] == "power_source"


# ---- the second review's strings


@pytest.mark.parametrize(
    "concept", ["asdf qwerty zxcv", "Memory erasing device", "سيف ليزر", "Ansible", "the thing"]
)
def test_an_unrecognised_concept_yields_no_invented_numbers(concept: str) -> None:
    a = analyze(concept)
    assert a["classification"]["class"] == "unknown" and a["category"] is None
    values = [v for s in a["steps"] for v in s["values"]]
    assert values == [], values
    assert [r["class"] for r in a["requirements"]] == ["unknown"]
    assert {x["key"] for x in a["asks"]} == {"mass_kg", "power_w", "runtime_h"}
    assert "No numbers are shown" in a["caveats"][0]
    assert all(s["values"] or s["notes"] for s in a["steps"])
    given = analyze(concept, params={"power_w": 100.0, "runtime_h": 2.0})
    assert _value(given, "Energy for the run time") == pytest.approx(100 / 0.8 * 7200, rel=1e-3)
    assert given["ignored_params"] == []


def test_flying_things_and_small_things_are_sized_from_their_words() -> None:
    for concept in ("Drone for deliveries", "Ornithopter", "A helicopter with six seats"):
        assert _value(analyze(concept), "Thrust to hover") > 0
    masses = {
        "Smart contact lens": 0.01,
        "A pill that reads your thoughts": 0.01,
        "Exoskeleton that lets a person lift a car": 10.0,
    }
    for concept, kg in masses.items():
        a = analyze(concept)
        mass = next(v for v in a["steps"][4]["values"] if v["name"].startswith("Device mass"))
        assert mass["value"] == kg, concept
        assert not any("ground" in v["name"] for v in a["steps"][3]["values"])


@pytest.mark.parametrize(
    "concept",
    [
        "water-powered engine in a mill",
        "heat pump with COP 4 gives more energy than it uses",
        "solar powered lamp that runs forever without fuel",
        "reactionless valve",
        "electric fence energy shield",
    ],
)
def test_real_things_are_not_called_impossible_or_breakthroughs(concept: str) -> None:
    assert analyze(concept)["classification"]["class"] == "unknown"


@pytest.mark.parametrize(
    ("concept", "cls"),
    [
        ("teleportation of quantum states over fibre", "established"),
        ("Weather modification by cloud seeding", "difficult"),
        ("Cryonics storage of embryos", "established"),
        ("Cochlear implant neural interface", "established"),
        ("deep brain stimulator neural implant", "established"),
        ("Wireless power transfer for electric cars", "established"),
        ("Wireless power transfer for electric toothbrush", "established"),
        ("ITER fusion reactor", "difficult"),
    ],
)
def test_versions_that_exist_get_their_own_verdict(concept: str, cls: str) -> None:
    a = analyze(concept)
    assert a["classification"]["class"] == cls, a["requirements"]


@pytest.mark.parametrize(
    "concept",
    [
        "Quantum teleporter",
        "Quantum teleportation of a car",
        "Quantum teleportation of a whole city",
        "Teleporter that sends astronauts to Mars with quantum teleportation",
        "Teleportation of my dog using photons",
        "Particle tractor beam for spaceships",
        "Artificial gravity without a centrifuge",
        "Cryosleep for astronauts that protects stem cells",
        "Hibernation pod for embryos and adults",
        "Neural implant like a cochlear one that reads thoughts",
        "Wireless power transfer to a car from a satellite",
        "Power beaming from orbit to electric cars",
        "Wireless power transfer to phones anywhere in a city",
        "Wireless power transfer to a phone across the room",
        "wireless power transfer through 5 m to an implant",
        "Wireless power transfer to a truck 2 km away",
    ],
)
def test_a_word_of_the_real_thing_does_not_make_fiction_established(concept: str) -> None:
    a = analyze(concept)
    assert a["classification"]["class"] != "established", a["requirements"]


def test_wireless_verdict_names_its_distance_and_checks_the_coil_power() -> None:
    a = analyze("Wireless power transfer for electric cars")
    assert any("0.15 m (assumed)" in c for c in a["caveats"])
    big = analyze("wireless power transfer", params={
        "distance_m": 0.5, "aperture_m": 0.6, "power_w": 1e7, "frequency_hz": 1e5})  # fmt: skip
    assert big["classification"]["class"] != "established"


def test_wireless_power_across_a_room_is_the_2007_experiment() -> None:
    a = analyze("Wireless power for a lamp 2 m away")
    assert a["model"]["name"].startswith("Wireless power")
    link = next(v for s in a["steps"] for v in s["values"] if v["name"].startswith("Best link"))
    assert link["value"] == pytest.approx(0.40, abs=0.05)
    assert a["classification"]["class"] == "difficult"
    for text, ours in (("wirelessly charging a phone", True), ("Wireless power bank", False)):
        assert analyze(text)["model"]["name"].startswith("Wireless power") is ours


def test_time_travel_reads_the_direction() -> None:
    assert analyze("Time travel to the future")["classification"]["class"] == "breakthrough"
    assert analyze("Time travel to the past")["classification"]["class"] == "unknown"


def test_a_given_run_time_is_used_and_not_asked_again() -> None:
    a = analyze("Lightsaber", params={"runtime_h": 5})
    assert not a["ignored_params"]


@pytest.mark.parametrize(
    "concept",
    [
        "engine that drives itself onto the ferry",
        "car engine with perfectly efficient cooling",
        "Turning off gravity compensation in a robot arm",
        "محرك يعمل بالماء المضغوط",
        "Solar cell with 130% quantum efficiency",
        "Heat pump with 300% efficiency",
        "Motor with efficiency improved by 120%",
        "A nuclear power plant that delivers more power than it consumes",
        "Electric fan thruster that needs no propellant",
        "Light above the speed of light in water",
    ],
)
def test_ordinary_things_are_not_called_impossible(concept: str) -> None:
    assert analyze(concept)["classification"]["class"] != "inconsistent"


@pytest.mark.parametrize(
    "concept",
    [
        "Generator with 120% efficiency",
        "Solar panel with 150% efficiency",
        "Magnet motor that runs forever",
        "Self-powered generator",
        "Spaceship at twice the speed of light",
        "Thruster that needs no propellant",
        "Refrigerator that needs no energy",
        "Overbalanced wheel that turns forever",
        "Engine that extracts all heat from the ocean and turns it into work",
        "A nuclear motor that delivers more power than it consumes",
        "مولد يشغل نفسه بنفسه",
        "آلة تولد طاقة أكثر مما تستهلك",
        "اتصال فوري مع المريخ",
    ],
)
def test_more_impossible_claims_are_caught(concept: str) -> None:
    assert analyze(concept)["classification"]["class"] == "inconsistent"


def test_wireless_power_uses_the_near_field_when_the_coils_are_close() -> None:
    # Kurs 2007: 60 W over 2 m at 9.9 MHz between coils of 0.3 m radius, about 40 % of it arrives
    a = analyze(
        "wireless power transfer",
        params={"distance_m": 2, "aperture_m": 0.6, "power_w": 60, "frequency_hz": 9.9e6},
    )
    eta = _value(a, "Best link efficiency, U²/(1+√(1+U²))², U = kQ")
    assert eta == pytest.approx(0.40, abs=0.05)
    # shown once in a laboratory, below the 50 % asked of a useful system
    assert a["classification"]["class"] == "difficult"
    far = analyze("wireless power transfer", params={"distance_m": 20, "frequency_hz": 5.8e9})
    assert far["classification"]["class"] == "breakthrough"


def test_time_travel_to_the_future_is_not_established() -> None:
    a = analyze("A time machine")
    assert _req(a, "Speed for travel to the future")["class"] == "breakthrough"
    assert _req(a, "Speed for travel to the future")["ratio"] > 1000


@pytest.mark.parametrize(
    "concept",
    [
        "a heat engine that is 100% efficient",
        "Generator that powers itself",
        "generator powering itself forever",
        "motor that runs without any energy source",
        "levitation by blocking gravity",
        "space drive without propellant",
        "instant communication with Mars",
        "محرك يعمل بالماء",
        "إنتاج طاقة من لا شيء",
        "ماكينة أبدية الحركة",
        "محرك بكفاءة 100%",
    ],
)
def test_paraphrased_impossible_claims_are_caught(concept: str) -> None:
    a = analyze(concept)
    assert a["classification"]["class"] == "inconsistent"


def test_an_entanglement_radio_is_offered_real_links() -> None:
    names = [o["name"] for o in analyze("Quantum entanglement communicator")["options"]]
    assert names == ["Radio or laser link", "Quantum key distribution"]
    assert "propulsion" in analyze("Warp drive starship")["options"][0]["name"]


@pytest.mark.parametrize(
    ("concept", "key"),
    [
        ("Invisibility cloak like in the Harry Potter films", "cloak"),
        ("A time machine based on the novel by Wells", "time_machine"),
        ("A flying car with four wheels", "flying_car"),
        ("جهاز قراءة الأفكار", "brain_interface"),
    ],
)
def test_naming_the_source_work_does_not_block_the_model(concept: str, key: str) -> None:
    assert analyze(concept)["category"] == key


@pytest.mark.parametrize(
    ("concept", "metres"),
    [
        ("Wireless charging pad for a phone at home", 0.005),
        ("Wireless charging for an electric car in my home garage", 0.15),
        ("Wireless charging of electric cars in the city", 0.15),
        ("Wireless charging for a 5 m long bus", 0.15),
        ("Wireless charging of a phone from a charging pad", 0.005),
        ("Wireless charging of phones across the room", 5),
        ("Wireless power to a phone from a Wi-Fi router", 5),
        ("Wireless charging of phones from a radio tower", 1000),
        ("Wireless power for a car battery from the Sun", 1.5e11),
        ("Wireless electricity for flying vehicles", 50),
        ("Wireless power for a lamp over two metres", 2),
    ],
)
def test_the_distance_of_wireless_power_is_read_from_the_words(concept: str, metres: float) -> None:
    a = analyze(concept)
    assert _value(a, "Distance") == pytest.approx(metres)
    assert (a["classification"]["class"] == "breakthrough") == (metres >= 5)


@pytest.mark.parametrize(
    "concept",
    [
        "Cryosleep of a human with stem cells",
        "Cryosleep of a human using frozen blood cells",
        "Cryonics for a human and embryos",
        "Teleportation machine using photons",
    ],
)
def test_a_real_means_does_not_make_the_object_real(concept: str) -> None:
    assert analyze(concept)["classification"]["class"] != "established"


@pytest.mark.parametrize(
    ("concept", "claim"),
    [
        ("A water wheel that turns forever", False),
        ("The wheel turns forever thanks to a river", False),
        ("Motor running forever on grid power", False),
        ("Passive house heater needs no energy in summer", False),
        ("Freezer uses zero energy at night with phase change", False),
        ("Engine 150% efficiency improvement", False),
        ("Reversing gravity conveyor", False),
        ("A battery with infinite energy", True),
        ("Generator that produces more than it uses", True),
        ("Engine whose output is double its input", True),
        ("A probe reaching 1.5 c", True),
        ("سفينة بضعف سرعة الضوء", True),
        ("جهاز يلغي الجاذبية", True),
        ("محرك أبدي", True),
    ],
)
def test_law_claims_after_the_fifth_review(concept: str, claim: bool) -> None:
    assert (analyze(concept)["classification"]["class"] == "inconsistent") is claim


def test_freezing_human_embryos_exists() -> None:
    for text in ("Cryonics storage of human embryos", "Cryonics storage of human stem cells"):
        assert analyze(text)["classification"]["class"] == "established"
