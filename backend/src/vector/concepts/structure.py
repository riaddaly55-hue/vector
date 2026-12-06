"""Engineering structure of a candidate architecture (Day 19.1).

A candidate architecture lists technology *classes*. This module turns it into a structured
engineering candidate (``concept.architecture.v1``):

* **subsystems**: energy, one per functional requirement, information and control, thermal
  management (when a component produces heat that must be rejected) and structure/enclosure;
* **components** with their function, operating principle, status (``established``,
  ``emerging``, ``research`` or ``hypothetical``), input and output flows, required parameters
  and failure modes;
* **interfaces** between components (an energy, material or information flow with the
  interface parameters that are still unknown), and **boundary flows** to the environment;
* energy, material and information **flows**; engineering **constraints** from the
  specification's targets, mapped to the subsystem they bind; **unresolved questions**.

Flows are qualitative (what kind of energy, material or information crosses the interface).
Every interface parameter (voltage, data rate, mass flow, heat load…) is ``unknown`` unless the
user supplied a parameter of that name. No commercial specification, part number, material
property or performance figure is produced. Supporting components (power conditioning, an
enclosure) are generic engineering conventions, labelled as such.
"""

from __future__ import annotations

from typing import Any

from vector.concepts import catalogue as cat
from vector.concepts import units

SCHEMA = "concept.architecture.v1"

# function key -> (inputs, outputs); each flow is (kind, what)
Flow = tuple[str, str]
FUNCTION_FLOWS: dict[str, tuple[tuple[Flow, ...], tuple[Flow, ...]]] = {
    "generate_electricity": ((("energy", "primary energy"),), (("energy", "electrical power"),)),
    "harvest_energy": ((("energy", "ambient energy flow"),), (("energy", "electrical power"),)),
    "store_energy": ((("energy", "electrical power"),), (("energy", "electrical power"),)),
    "cool": (
        (("energy", "electrical power"), ("energy", "heat from the cooled space")),
        (("energy", "rejected heat"),),
    ),
    "heat": ((("energy", "electrical power"),), (("energy", "delivered heat"),)),
    "propel": ((("energy", "mechanical or electrical power"),), (("energy", "thrust"),)),
    "fly": ((("energy", "electrical power"),), (("energy", "lift and thrust"),)),
    "lift": ((("energy", "mechanical power"),), (("energy", "lifting force"),)),
    "produce_motion": ((("energy", "electrical power"),), (("energy", "mechanical power"),)),
    "sense": (
        (("information", "measurand (physical quantity)"), ("energy", "electrical power")),
        (("information", "measurement signal"),),
    ),
    "compute": (
        (("information", "data"), ("energy", "electrical power")),
        (("information", "processed data"), ("energy", "waste heat")),
    ),
    "control": (
        (("information", "measurement signal"), ("energy", "electrical power")),
        (("information", "commands"),),
    ),
    "communicate": (
        (("information", "data"), ("energy", "electrical power")),
        (("information", "transmitted data"),),
    ),
    "purify": (
        (("material", "feed stream"), ("energy", "electrical or mechanical power")),
        (("material", "purified stream"), ("material", "reject stream")),
    ),
    "produce_chemical": (
        (("material", "feedstock"), ("energy", "electrical power")),
        (("material", "product"),),
    ),
}
# technology-specific inputs/outputs where they differ from the function's generic ones
TECH_FLOWS: dict[str, tuple[tuple[Flow, ...], tuple[Flow, ...]]] = {
    "photovoltaic cell": (
        (("energy", "sunlight (irradiance)"),),
        (("energy", "DC electrical power"),),
    ),
    "thermoelectric generator": (
        (("energy", "heat across a temperature difference"),),
        (("energy", "DC electrical power"), ("energy", "rejected heat")),
    ),
    "vibration energy harvester": (
        (("energy", "ambient vibration"),),
        (("energy", "electrical power"),),
    ),
    "wave energy converter": (
        (("energy", "ocean wave motion"),),
        (("energy", "electrical power"),),
    ),
    "wind turbine": ((("energy", "wind flow"),), (("energy", "electrical power"),)),
    "tidal turbine": ((("energy", "tidal current"),), (("energy", "electrical power"),)),
    "fuel cell": (
        (("material", "fuel"), ("material", "oxidant (e.g. air)")),
        (
            ("energy", "DC electrical power"),
            ("material", "reaction products"),
            ("energy", "waste heat"),
        ),
    ),
    "heat engine": (
        (("energy", "heat from a hot source"),),
        (("energy", "mechanical or electrical power"), ("energy", "rejected heat")),
    ),
    "evaporative cooling": (
        (("material", "water"), ("energy", "heat from the cooled space")),
        (("material", "water vapour"),),
    ),
    "phase-change material": (
        (("energy", "heat from the cooled space"),),
        (("energy", "stored latent heat (released later)"),),
    ),
    "heat exchanger": (
        (("energy", "heat from a hot stream"),),
        (("energy", "heat to a cold stream"),),
    ),
    "membrane filtration": (
        (("material", "feed stream"), ("energy", "pressure (pumping power)")),
        (("material", "permeate"), ("material", "concentrate")),
    ),
    "electrolyser": (
        (("material", "water"), ("energy", "DC electrical power")),
        (("material", "hydrogen"), ("material", "oxygen"), ("energy", "waste heat")),
    ),
    "radio link": (
        (("information", "data"), ("energy", "electrical power")),
        (("information", "radio signal"),),
    ),
    "camera": (
        (("information", "light from the scene"), ("energy", "electrical power")),
        (("information", "image data"),),
    ),
    "solar sail": ((("energy", "radiation pressure of sunlight"),), (("energy", "thrust"),)),
}
# interface parameters (names; values unknown unless the user supplied them)
INTERFACE_PARAMS = {
    "energy": ("voltage", "power_rating"),
    "material": ("mass_flow_rate", "composition"),
    "information": ("data_rate", "protocol"),
}
_HEAT = {"cool", "heat", "compute", "generate_electricity"}
_INFO = {"sense", "compute", "control", "communicate"}
_ENERGY = {"generate_electricity", "harvest_energy", "store_energy"}
_HEAT_TECH = {
    "thermoelectric generator",
    "fuel cell",
    "heat engine",
    "heat pump",
    "thermoelectric cooler",
    "electrolyser",
    "cryocooler",
    "edge computing",
}


def _status(c: dict[str, Any]) -> str:
    if c.get("placeholder"):
        return "to_be_selected"
    if c.get("hypothetical"):
        return "hypothetical"
    m = c.get("maturity", "unspecified")
    return m if m in ("established", "emerging", "research") else "hypothetical"


def _flows(c: dict[str, Any]) -> tuple[list[dict[str, str]], list[dict[str, str]]]:
    if c["name"] in TECH_FLOWS:
        ins, outs = TECH_FLOWS[c["name"]]
    elif c.get("function") in FUNCTION_FLOWS:
        ins, outs = FUNCTION_FLOWS[c["function"]]
    else:
        return [], []
    outs_l = [{"kind": k, "what": w} for k, w in outs]
    if c["name"] in _HEAT_TECH and not any("heat" in w for _, w in outs):
        outs_l.append({"kind": "energy", "what": "waste heat"})
    return [{"kind": k, "what": w} for k, w in ins], outs_l


def _subsystem_of(c: dict[str, Any]) -> str:
    f = c.get("function")
    if c["serves"] == "control":
        return "information_and_control"
    if f in _ENERGY or c["serves"] == "energy":
        return "energy"
    if f in _INFO:
        return "information_and_control"
    return f"function:{c['serves']}"


def _param_value(spec: dict[str, Any], name: str) -> dict[str, Any]:
    p = next((x for x in spec.get("parameters", []) if x["name"] == name), None)
    if p and p.get("value") is not None:
        return {"name": name, "value": p["value"], "unit": p.get("unit"), "status": "known"}
    return {"name": name, "value": None, "unit": None, "status": "unknown"}


def build(spec: dict[str, Any], arch: dict[str, Any]) -> dict[str, Any]:
    """The structured engineering view of one architecture (added under ``structure``)."""
    comps: list[dict[str, Any]] = []
    for n, c in enumerate(arch["components"], 1):
        ins, outs = _flows(c)
        status = _status(c)
        comps.append(
            {
                "id": f"{arch['id']}.C{n}",
                "name": c["name"],
                "function": c.get("function"),
                "serves": c["serves"],
                "principle": c.get("principle"),
                "status": status,
                "established": status == "established",
                "basis": c.get("basis")
                or (
                    "catalogue (maturity is orientation; verify with research)"
                    if c["name"] in cat.BY_NAME
                    else "not in the catalogue"
                ),
                "inputs": ins,
                "outputs": outs,
                "parameters": [_param_value(spec, p) for p in c.get("parameters", [])],
                "failure_modes": list(c.get("failure_modes", [])),
                "subsystem": _subsystem_of(c),
            }
        )
    consumers = [
        c
        for c in comps
        if any(
            i["what"].endswith("electrical power") or i["what"] == "electrical or mechanical power"
            for i in c["inputs"]
        )
        and c["subsystem"] != "energy"
    ]
    sources = [c for c in comps if c["subsystem"] == "energy"]
    supporting: list[dict[str, Any]] = []
    k = len(comps)
    if sources and consumers:
        k += 1
        supporting.append(
            {
                "id": f"{arch['id']}.C{k}",
                "name": "power conditioning and distribution",
                "function": "condition_power",
                "serves": "energy",
                "principle": "power electronics (conversion, regulation, protection)",
                "status": "established",
                "established": True,
                "basis": "engineering convention (generic; no specific part)",
                "inputs": [{"kind": "energy", "what": "electrical power"}],
                "outputs": [
                    {"kind": "energy", "what": "regulated electrical power"},
                    {"kind": "energy", "what": "conversion losses (heat)"},
                ],
                "parameters": [
                    _param_value(spec, "conversion_efficiency"),
                    _param_value(spec, "bus_voltage"),
                ],
                "failure_modes": ["overcurrent", "converter failure"],
                "subsystem": "energy",
            }
        )
    heat_makers = [
        c
        for c in comps
        if any("heat" in o["what"] and o["what"] != "delivered heat" for o in c["outputs"])
    ]
    if heat_makers:
        k += 1
        supporting.append(
            {
                "id": f"{arch['id']}.C{k}",
                "name": "heat rejection path",
                "function": "reject_heat",
                "serves": "thermal",
                "principle": "conduction, convection and radiation to the environment",
                "status": "established",
                "established": True,
                "basis": "engineering convention (generic; no specific part)",
                "inputs": [{"kind": "energy", "what": "waste or rejected heat"}],
                "outputs": [{"kind": "energy", "what": "heat to the environment"}],
                "parameters": [
                    _param_value(spec, "heat_load"),
                    _param_value(spec, "ambient_temperature"),
                ],
                "failure_modes": ["overheating", "blocked airflow"],
                "subsystem": "thermal_management",
            }
        )
    k += 1
    supporting.append(
        {
            "id": f"{arch['id']}.C{k}",
            "name": "structure and enclosure",
            "function": "contain_and_protect",
            "serves": "structure",
            "principle": "mechanical support and environmental protection",
            "status": "established",
            "established": True,
            "basis": "engineering convention (generic; materials not selected)",
            "inputs": [],
            "outputs": [],
            "parameters": [
                _param_value(spec, "mass"),
                _param_value(spec, "volume"),
                _param_value(spec, "ingress_protection"),
            ],
            "failure_modes": ["ingress of water or dust", "mechanical damage"],
            "subsystem": "structure",
        }
    )
    allc = comps + supporting
    conditioner = next((c for c in supporting if c["function"] == "condition_power"), None)
    heatpath = next((c for c in supporting if c["function"] == "reject_heat"), None)
    interfaces: list[dict[str, Any]] = []

    def link(a: dict[str, Any], b: dict[str, Any], kind: str, what: str) -> None:
        interfaces.append(
            {
                "id": f"{arch['id']}.I{len(interfaces) + 1}",
                "from": a["id"],
                "to": b["id"],
                "kind": kind,
                "what": what,
                "parameters": [_param_value(spec, p) for p in INTERFACE_PARAMS[kind]],
                "status": "specification unknown",
            }
        )

    if conditioner:
        for s in sources:
            link(s, conditioner, "energy", "electrical power")
        for c in consumers:
            link(conditioner, c, "energy", "regulated electrical power")
    sensors = [c for c in comps if c.get("function") == "sense"]
    brains = [c for c in comps if c.get("function") in ("compute", "control")]
    radios = [c for c in comps if c.get("function") == "communicate"]
    for s in sensors:
        for b in brains[:1] or radios[:1]:
            link(s, b, "information", "measurement signal")
    for b in brains[:1]:
        for r in radios:
            link(b, r, "information", "processed data")
    if heatpath:
        for h in heat_makers:
            link(h, heatpath, "energy", "waste or rejected heat")
    boundary: list[dict[str, Any]] = []
    for c in allc:
        for f in c["inputs"]:
            w = f["what"]
            ambient = c["subsystem"] == "energy" and f["kind"] == "energy"
            ambient = ambient and w != "electrical power"
            external = f["kind"] == "material" or w.startswith(("measurand", "light", "heat from"))
            if ambient or external:
                boundary.append({"component": c["id"], "direction": "in", **f})
        for f in c["outputs"]:
            w = f["what"]
            if f["kind"] == "material" or w in (
                "transmitted data",
                "radio signal",
                "thrust",
                "heat to the environment",
                "lift and thrust",
            ):
                boundary.append({"component": c["id"], "direction": "out", **f})
    subsystems: dict[str, list[str]] = {}
    for c in allc:
        subsystems.setdefault(c["subsystem"], []).append(c["id"])
    flows: dict[str, list[dict[str, Any]]] = {"energy": [], "material": [], "information": []}
    for i in interfaces:
        flows[i["kind"]].append({"from": i["from"], "to": i["to"], "what": i["what"]})
    for b in boundary:
        end = "environment"
        flows[b["kind"]].append(
            {
                "from": end if b["direction"] == "in" else b["component"],
                "to": b["component"] if b["direction"] == "in" else end,
                "what": b["what"],
            }
        )
    constraints = _constraints(spec, subsystems)
    failure = sorted({f"{c['name']}: {m}" for c in allc for m in c["failure_modes"]})
    failure += [
        f"loss of {i['what']} between {i['from']} and {i['to']}"
        for i in interfaces
        if i["kind"] == "energy"
    ][:6]
    questions: list[str] = []
    for c in allc:
        unknown = [p["name"] for p in c["parameters"] if p["status"] == "unknown"]
        if unknown:
            questions.append(f"{c['id']} {c['name']}: values for {', '.join(unknown[:5])}")
        if c["status"] == "hypothetical":
            questions.append(f"{c['id']} {c['name']} is hypothetical: does such a component exist?")
        elif c["status"] == "research":
            questions.append(f"{c['id']} {c['name']} is research-stage: is it available at scale?")
    if interfaces:
        questions.append(
            f"{len(interfaces)} interface(s) have no specification (voltage, data rate, mass "
            "flow…): to be defined"
        )
    if any(b["direction"] == "in" and b["kind"] == "energy" for b in boundary):
        questions.append("how much ambient or primary energy is available at the site? (not given)")
    return {
        "schema_version": SCHEMA,
        "subsystems": [{"id": k, "components": v} for k, v in subsystems.items()],
        "components": allc,
        "interfaces": interfaces,
        "boundary_flows": boundary,
        "flows": flows,
        "engineering_constraints": constraints,
        "failure_modes": failure,
        "unresolved_questions": questions[:30],
        "established_components": [c["id"] for c in allc if c["established"]],
        "hypothetical_components": [c["id"] for c in allc if c["status"] == "hypothetical"],
        "note": "Qualitative structure: no commercial specification, material property or "
        "performance figure is given; every unknown stays unknown.",
    }


def _constraints(spec: dict[str, Any], subsystems: dict[str, list[str]]) -> list[dict[str, Any]]:
    out = []
    for r in [*spec.get("requirements", []), *spec.get("constraints", [])]:
        t = r.get("target")
        if not t:
            continue
        dim = units.dimension_name(t.get("unit")) if t.get("unit") else None
        if dim in ("mass", "volume", "length", "area"):
            binds = ["structure", *(k for k in subsystems if k != "structure")]
            where = "whole system (every subsystem contributes)"
        elif dim in ("energy", "power", "time"):
            binds = [k for k in subsystems if k == "energy"] or list(subsystems)
            where = "energy budget (sources, storage and every consumer)"
        elif dim == "temperature":
            binds = [k for k in subsystems if k in ("thermal_management", "structure")]
            where = "thermal design and enclosure"
        else:
            binds = list(subsystems)
            where = "to be allocated"
        out.append(
            {
                "id": r["id"],
                "target": " ".join(
                    x for x in (t["quantity"], t["operator"], f"{t['value']:g}", t.get("unit")) if x
                ),
                "dimension": dim or "unknown",
                "binds": binds,
                "allocation": where,
                "origin": r.get("origin", "user"),
            }
        )
    return out
