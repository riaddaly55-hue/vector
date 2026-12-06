"""Alternative architectures: several competing candidates, none selected.

Generated candidates combine technology classes from the catalogue for each functional
requirement (a baseline of established classes, an alternative and an exploratory option),
plus one reframed architecture per way of preserving the intended function without an
assumption that conflicts with an established principle. User architectures are kept as
given. Parameters are listed by name with the value only when the user or a cited source
supplied one: nothing is filled in. Advantages and limitations are qualitative (maturity,
dependencies); no performance figures, prices or material properties are invented.
"""

from __future__ import annotations

from typing import Any

from vector.concepts import assess as asm
from vector.concepts import catalogue as cat
from vector.concepts import parameters as prm
from vector.concepts import structure as struct

MAX = 8
_CONSUMES = {
    "cool",
    "heat",
    "propel",
    "fly",
    "lift",
    "produce_motion",
    "compute",
    "communicate",
    "sense",
    "control",
    "purify",
    "produce_chemical",
}
_SOURCES = {"generate_electricity", "harvest_energy", "store_energy"}


def _component(tech: cat.Technology, req: str, fkey: str) -> dict[str, Any]:
    return {
        "name": tech.name,
        "serves": req,
        "function": fkey,
        "principle": tech.principle,
        "maturity": tech.maturity,
        "maturity_source": cat.CATALOGUE_REF,
        "failure_modes": list(tech.failure_modes),
        "parameters": list(tech.parameters),
    }


def _param_status(spec: dict[str, Any], names: list[str]) -> list[dict[str, Any]]:
    params = {p["name"]: p for p in spec.get("parameters", [])}
    out = []
    for n in dict.fromkeys(names):
        p = params.get(n)
        if p and (p.get("value") is not None or p.get("expression")):
            out.append(
                {
                    "name": n,
                    "value": p.get("value"),
                    "unit": p.get("unit"),
                    "kind": p.get("kind"),
                    "status": "known",
                }
            )
        else:
            out.append(
                {
                    "name": n,
                    "value": None,
                    "unit": p.get("unit") if p else None,
                    "kind": "unknown",
                    "status": "unknown (needed; not assumed)",
                }
            )
    return out


def _finish(spec: dict[str, Any], a: dict[str, Any]) -> dict[str, Any]:
    comps = a["components"]
    names = [n for c in comps for n in c.get("parameters", [])]
    a["parameters"] = _param_status(spec, names)
    mats = {c.get("maturity") for c in comps}
    doms = {d for c in comps for t in [cat.BY_NAME.get(c["name"])] if t for d in t.domains}
    a["scientific_dependencies"] = sorted(
        {cat.BY_ID[i].name for d in doms for i in cat.RELEVANT_BY_DOMAIN.get(d, ())}
        | {c["principle"] for c in comps}
    )
    fkeys = {c.get("function") for c in comps}
    eng = []
    if fkeys & _CONSUMES:
        eng.append("energy supply sized to the consuming functions (capacity unknown)")
    if fkeys & {"cool", "heat", "compute", "generate_electricity"}:
        eng.append("heat rejection / thermal management")
    if len(comps) > 1:
        eng.append("interfaces between " + ", ".join(dict.fromkeys(c["name"] for c in comps)))
    if any(c.get("maturity") == "research" for c in comps):
        eng.append("research-stage component: availability and scale are unresolved")
    a["engineering_dependencies"] = eng
    a["failure_modes"] = sorted({f for c in comps for f in c.get("failure_modes", [])})
    adv, lim = [], []
    if mats == {"established"}:
        adv.append("relies only on established technology classes")
    if "research" in mats or "emerging" in mats:
        lim.append(
            "depends on emerging or research-stage technology (maturity from the "
            "catalogue; verify with research)"
        )
    if a.get("origin") == "reframe":
        adv.append("avoids the assumption that conflicts with an established principle")
        lim.append("changes how the function is delivered; the user must accept the change")
    unknown = [p["name"] for p in a["parameters"] if p["status"] != "known"]
    if unknown:
        lim.append(f"{len(unknown)} parameter(s) unknown: performance cannot be computed yet")
    a["advantages"] = a.get("advantages", []) + adv
    a["limitations"] = a.get("limitations", []) + lim
    a["uncertainties"] = [f"{n} unknown" for n in unknown[:12]] + [
        f"{c['name']} performance at the stated targets is not evidenced"
        for c in comps
        if c.get("maturity") != "unspecified"
    ][:6]
    targets = [
        r for r in spec.get("requirements", []) + spec.get("constraints", []) if r.get("target")
    ]
    a["verification_requirements"] = [
        f"verify {r['id']}: {r['target']['quantity']} {r['target']['operator']} "
        f"{r['target']['value']:g} {r['target'].get('unit') or ''}".strip()
        for r in targets
    ] + [
        f"characterise {c['name']} failure modes: {', '.join(c['failure_modes'][:3])}"
        for c in comps
        if c.get("failure_modes")
    ][:6]
    a["models"] = [m["id"] for m in spec.get("models", []) if m.get("architecture") == a["id"]]
    a["selected"] = False
    a["status"] = "proposed"
    fk = {c.get("function") for c in comps}
    a["energy_topology"] = (
        "harvesting with storage buffer"
        if "harvest_energy" in fk and "store_energy" in fk
        else "generation"
        if fk & {"generate_electricity", "harvest_energy"}
        else "stored energy only"
        if "store_energy" in fk and not any(c.get("placeholder") for c in comps)
        else "not selected"
        if fk & _CONSUMES
        else "none required"
    )
    a["structure"] = struct.build(spec, a)
    return a


_AMBIENT = (
    ("photovoltaic cell", r"sun|solar|outdoor|daylight|شمس|خارجي"),
    ("vibration energy harvester", r"vibrat|machine|bridge|اهتزاز"),
    ("thermoelectric generator", r"hot surface|pipe|temperature difference|body heat|حرارة"),
    ("wind turbine", r"\bwind|رياح"),
    ("wave energy converter", r"wave|أمواج"),
)


def _storage_only(a: dict[str, Any]) -> bool:
    """No generating or harvesting component, but something consumes energy."""
    fk = {c.get("function") for c in a["components"]}
    return bool(fk & _CONSUMES) and not fk & {"generate_electricity", "harvest_energy"}


def _harvester(spec: dict[str, Any]) -> tuple[str, str]:
    """The harvester class suggested by the stated environment, with the reason; when the
    environment says nothing, the choice is explicitly open."""
    import re

    text = " ".join(
        [spec.get("original_idea", "")] + [e["text"] for e in spec.get("environment", [])]
    )
    for name, rx in _AMBIENT:
        m = re.search(rx, text, re.I)
        if m:
            return name, (
                f"the idea or environment mentions '{m.group(0)}'; how much ambient energy is "
                "available is not stated"
            )
    return (
        "photovoltaic cell",
        "the site's ambient energy is not stated: the harvester class is an open choice "
        "(photovoltaic, thermoelectric, vibration, wind…)",
    )


def generate(spec: dict[str, Any]) -> list[dict[str, Any]]:
    techs = asm.technologies(spec)
    conf = asm.conflicts(spec)
    out: list[dict[str, Any]] = []
    for u in spec.get("architectures", []):
        comps = []
        for rid, names in (u.get("components") or {}).items():
            for n in names:
                t = cat.BY_NAME.get(n)
                comps.append(
                    _component(t, rid, t.functions[0])
                    if t
                    else {
                        "name": n,
                        "serves": rid,
                        "function": None,
                        "principle": "as described by the user",
                        "maturity": "unspecified",
                        "failure_modes": [],
                        "parameters": [],
                    }
                )
        out.append(
            _finish(
                spec,
                {
                    "id": u["id"],
                    "name": u["name"],
                    "origin": "user",
                    "description": u.get("description", ""),
                    "functional_architecture": {
                        rid: [c["name"] for c in comps if c["serves"] == rid]
                        for rid in (u.get("components") or {})
                    },
                    "components": comps,
                    "operating_principles": list(u.get("principles", [])),
                    "assumptions": list(u.get("assumptions", [])),
                    "engineering_problem": u.get("engineering_problem"),
                },
            )
        )
    conflicted = {c["statement"] for c in conf}
    reqs = [t for t in techs if t["candidates"]]
    seen: set[tuple[str, ...]] = {tuple(sorted(c["name"] for c in a["components"])) for a in out}

    def pick(rank: str) -> list[dict[str, Any]]:
        comps: list[dict[str, Any]] = []
        used: set[str] = set()
        for t in reqs:
            # one class per function the requirement names (a requirement that senses and
            # transmits needs a sensor and a radio), in cue order
            for fkey in dict.fromkeys(c["function"] for c in t["candidates"]):
                cands = [c for c in t["candidates"] if c["function"] == fkey]
                est = [c for c in cands if c["maturity"] == "established"]
                alt = [c for c in cands if c["maturity"] != "research"]
                exp = [c for c in cands if c["maturity"] in ("emerging", "research")]
                cued = [c for c in cands if c.get("cue_match")]
                if len(cued) > 1:
                    # several distinct measurands/needs named (temperature and humidity): all
                    # of them are required in every candidate
                    for c in cued:
                        if c["name"] not in used:
                            used.add(c["name"])
                            comps.append(_component(cat.BY_NAME[c["name"]], t["requirement"], fkey))
                    continue
                choice = {
                    "baseline": est[:1] or cands[:1],
                    "alternative": (est[1:2] or alt[1:2] or cands[1:2] or est[:1] or cands[:1]),
                    # exploratory: an emerging class where one exists, else the baseline class
                    "exploratory": exp[:1] or est[:1] or cands[:1],
                }[rank]
                for c in choice:
                    if c["name"] in used:
                        continue
                    used.add(c["name"])
                    tech = cat.BY_NAME[c["name"]]
                    comps.append(_component(tech, t["requirement"], c["function"]))
        fk = {c["function"] for c in comps}
        if fk & {"sense", "communicate"} and not fk & {"compute", "control"}:
            mcu = _component(cat.BY_NAME["microcontroller"], "control", "control")
            mcu["basis"] = (
                "engineering convention: acquiring and transmitting measurements needs a "
                "controller (not stated in the idea)"
            )
            comps.append(mcu)
            fk.add("control")
        if fk & _CONSUMES and not fk & _SOURCES:
            comps.append(
                {
                    "name": "energy source (unspecified)",
                    "serves": "energy",
                    "function": "store_energy",
                    "principle": "to be selected",
                    "maturity": "unspecified",
                    "placeholder": True,
                    "failure_modes": [],
                    "parameters": ["energy_source_capacity"],
                }
            )
        return comps

    if not conflicted or reqs:
        for rank, title in (
            ("baseline", "Established-technology baseline"),
            ("alternative", "Alternative technology mix"),
            ("exploratory", "Exploratory (emerging technology)"),
        ):
            comps = pick(rank)
            key = tuple(sorted(c["name"] for c in comps))
            if not comps or key in seen or len(out) >= MAX:
                continue
            if rank == "exploratory" and not any(
                c.get("maturity") in ("emerging", "research") for c in comps
            ):
                continue
            seen.add(key)
            aid = f"A{len(out) + 1}"
            out.append(
                _finish(
                    spec,
                    {
                        "id": aid,
                        "name": title,
                        "origin": "generated",
                        "description": f"{title}: one technology class per functional requirement",
                        "functional_architecture": {
                            t["requirement"]: [
                                c["name"] for c in comps if c["serves"] == t["requirement"]
                            ]
                            for t in reqs
                        },
                        "components": comps,
                        "operating_principles": sorted({c["principle"] for c in comps}),
                        "assumptions": [
                            "candidate technology classes can be sized to the stated "
                            "targets (unverified)"
                        ],
                        "engineering_problem": None,
                        "generated_from": cat.CATALOGUE_REF,
                    },
                )
            )
    # energy-topology variants: when no energy source is stated, compare stored energy only
    # with ambient harvesting plus a storage buffer (classes only; sizes stay unknown)
    base = next((a for a in out if a["origin"] == "generated"), None)
    if base is not None and _storage_only(base):
        keep = [
            c
            for c in base["components"]
            if not c.get("placeholder") and c.get("function") not in _SOURCES
        ]
        harvester, why = _harvester(spec)
        battery = _component(cat.BY_NAME["battery"], "energy", "store_energy")
        variants = [
            (
                "Stored energy only",
                [battery],
                "all energy from on-board storage; operating "
                "time is bounded by the stored energy and the average consumption (both unknown)",
            ),
            (
                "Ambient harvesting with storage buffer",
                [_component(cat.BY_NAME[harvester], "energy", "harvest_energy"), battery],
                f"a {harvester} recharges storage; {why}",
            ),
        ]
        for title, extra, desc in variants:
            comps = keep + extra
            key = tuple(sorted(c["name"] for c in comps))
            if key in seen or len(out) >= MAX:
                continue
            seen.add(key)
            out.append(
                _finish(
                    spec,
                    {
                        "id": f"A{len(out) + 1}",
                        "name": title,
                        "origin": "generated",
                        "variant_of": base["id"],
                        "description": desc,
                        "functional_architecture": {
                            **base["functional_architecture"],
                            "energy": [c["name"] for c in extra],
                        },
                        "components": comps,
                        "operating_principles": sorted({c["principle"] for c in comps}),
                        "assumptions": [
                            "candidate technology classes can be sized to the stated targets "
                            "(unverified)"
                        ],
                        "engineering_problem": None,
                        "generated_from": cat.CATALOGUE_REF,
                    },
                )
            )
    for c in conf:
        for r in c["reframes"]:
            if len(out) >= MAX:
                break
            comps = []
            for n in r["technologies"]:
                t = cat.BY_NAME.get(n)
                if t:
                    comps.append(_component(t, "reframe", t.functions[0]))
            key = (*tuple(sorted(x["name"] for x in comps)), r["approach"])
            if key in seen:
                continue
            seen.add(key)
            aid = f"A{len(out) + 1}"
            out.append(
                _finish(
                    spec,
                    {
                        "id": aid,
                        "name": f"Reframe: {r['approach'][:100]}",
                        "origin": "reframe",
                        "description": f"Preserves '{r['preserves']}' without the assumption "
                        f"'{c['conflicting_assumption']}'",
                        "functional_architecture": {"reframe": [x["name"] for x in comps]},
                        "components": comps,
                        "operating_principles": [r["approach"]],
                        "assumptions": [f"the user accepts: {r['approach']}"],
                        "removes_assumption": c["conflicting_assumption"],
                        "conflict": c["principle"],
                        "engineering_problem": None,
                        "generated_from": cat.CATALOGUE_REF,
                    },
                )
            )
    for a in out:
        a["conflicts"] = (
            sorted({c["principle"] for c in conf})
            if (a["origin"] != "reframe" and conflicted)
            else []
        )
        if a["conflicts"]:
            a["limitations"].append(
                "inherits the unresolved principle conflict of the stated concept"
            )
    return out


def compare(
    spec: dict[str, Any], archs: list[dict[str, Any]], evaluations: dict[str, Any] | None = None
) -> list[dict[str, Any]]:
    """A side-by-side trade-off table; no winner is declared."""
    rows = []
    for a in archs:
        ev = (evaluations or {}).get(a["id"], {})
        rows.append(
            {
                "id": a["id"],
                "name": a["name"],
                "origin": a["origin"],
                "components": len(a["components"]),
                "maturity": sorted({c.get("maturity", "unspecified") for c in a["components"]}),
                "unknown_parameters": sum(1 for p in a["parameters"] if p["status"] != "known"),
                "conflicts": a.get("conflicts", []),
                "failure_modes": len(a["failure_modes"]),
                "feasibility": ev.get("levels", {}),
                "issues": len(prm.check(spec)),
            }
        )
    return rows


def from_model(
    spec: dict[str, Any],
    proposals: list[dict[str, Any]],
    existing: list[dict[str, Any]],
    provenance: dict[str, Any],
) -> list[dict[str, Any]]:
    """Structured candidates from validated model proposals (``modelassist.parse``). Catalogue
    classes keep the catalogue's maturity; anything else is a hypothetical component. A model
    proposal never removes a rule-based principle conflict: the conflict stays on the candidate
    (with the model's proposed change of assumption recorded for the user to judge)."""
    conf = asm.conflicts(spec)
    techs = asm.technologies(spec)
    serves_by_fn: dict[str, str] = {}
    for t in techs:
        for k in t["function_keys"]:
            serves_by_fn.setdefault(k, t["requirement"])
    seen = {tuple(sorted(c["name"] for c in a["components"])) for a in existing}
    out: list[dict[str, Any]] = []
    n0 = max([int(a["id"][1:]) for a in existing if a["id"][1:].isdigit()] + [0])
    for p in proposals:
        if len(existing) + len(out) >= MAX:
            break
        comps = []
        for c in p["components"]:
            tech = cat.BY_NAME.get(c["name"]) if c.get("catalogue") else None
            serves = serves_by_fn.get(c.get("function") or "", c.get("subsystem") or "model")
            if tech is not None:
                comp = _component(tech, serves, c.get("function") or tech.functions[0])
            else:
                comp = {
                    "name": c["name"],
                    "serves": serves,
                    "function": c.get("function"),
                    "principle": c.get("principle") or "as proposed by the model",
                    "maturity": "unspecified",
                    "hypothetical": True,
                    "failure_modes": [],
                    "parameters": [],
                }
            comp["proposed_subsystem"] = c.get("subsystem")
            comps.append(comp)
        key = tuple(sorted(c["name"] for c in comps))
        if not comps or key in seen:
            continue
        seen.add(key)
        a = _finish(
            spec,
            {
                "id": f"A{n0 + len(out) + 1}",
                "name": p["name"][:120],
                "origin": "model",
                "description": p["description"][:1000],
                "rationale": p["rationale"][:1000],
                "functional_architecture": {
                    s: [c["name"] for c in comps if c["serves"] == s]
                    for s in dict.fromkeys(c["serves"] for c in comps)
                },
                "components": comps,
                "operating_principles": p["principles"] or sorted({c["principle"] for c in comps}),
                "assumptions": p["assumptions"] + ["model-proposed: unverified"],
                "engineering_problem": None,
                "proposed_removal_of_assumption": p.get("removes_assumption"),
                "provenance": {
                    "kind": "model",
                    "decision_id": provenance.get("decision_id"),
                    "provider": provenance.get("provider"),
                    "model": provenance.get("model"),
                },
            },
        )
        a["conflicts"] = sorted({c["principle"] for c in conf})
        if a["conflicts"]:
            a["limitations"].append(
                "the stated concept's principle conflict is not removed by a model proposal; "
                "the user must review the proposed change of assumption"
            )
        if any(c.get("hypothetical") for c in comps):
            a["limitations"].append("includes hypothetical component(s) not in the catalogue")
        out.append(a)
    return out
