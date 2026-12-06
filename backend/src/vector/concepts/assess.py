"""Scientific assessment: principles, existing technologies, claim categories, knowledge gaps
and the five-way feasibility classification.

Every classification carries ``reasoning``, ``evidence`` (ids of spec elements, catalogue
entries or computations) and ``limitations``. The catalogue is a small list of textbook
principles and technology classes, not a literature review: nothing here establishes global
novelty, and plausibility from the catalogue alone is never stronger than "plausible
extension". "Established engineering feasibility" needs cited evidence of a demonstrated
technology for every function and no unresolved contradiction or parameter error.
"""

from __future__ import annotations

import re
from typing import Any

from vector.concepts import catalogue as cat
from vector.concepts import dimensions, units
from vector.concepts import parameters as prm

CLASSES = {
    1: "established_engineering_feasibility",
    2: "plausible_extension",
    3: "theoretically_conceivable_unresolved",
    4: "conflicts_with_established_principles",
    5: "insufficient_information",
}
LABELS = {
    "established_engineering_feasibility": "Established engineering feasibility",
    "plausible_extension": "Plausible extension of existing technology",
    "theoretically_conceivable_unresolved": "Theoretically conceivable but technically unresolved",
    "conflicts_with_established_principles": "In conflict with established scientific principles",
    "insufficient_information": "Insufficient information to assess",
}
CLAIM_CATEGORIES = (
    "established_principle",
    "demonstrated_technique",
    "speculative_extension",
    "unsupported_assumption",
    "contradicted_claim",
)
BETZ = 16 / 27


def _texts(spec: dict[str, Any]) -> list[tuple[str, str]]:
    out = [("idea", spec.get("original_idea", ""))]
    for g in ("functions", "requirements", "constraints", "assumptions", "desired_outcomes"):
        out += [(x["id"], x["text"]) for x in spec.get(g, [])]
    for a in spec.get("architectures", []):
        out += [
            (
                a["id"],
                " ".join(
                    [a.get("description", ""), *a.get("assumptions", []), *a.get("principles", [])]
                ),
            )
        ]
    return out


def function_keys_for(spec: dict[str, Any], req: dict[str, Any]) -> list[str]:
    keys = [k for k, (_l, rx) in cat.FUNCTIONS.items() if rx.search(req["text"])]
    return keys


def _param(spec: dict[str, Any], name: str) -> dict[str, Any] | None:
    for p in spec.get("parameters", []):
        if p["name"] == name and p.get("value") is not None:
            return dict(p)
    return None


def _si(p: dict[str, Any]) -> float | None:
    u = p.get("unit")
    if u and units.is_affine(u):
        v = float(p["value"])
        return v + 273.15 if u.strip() in ("°C", "degC", "celsius") else (v + 459.67) / 1.8
    return units.to_si(p["value"], u) if u else float(p["value"])


def conflicts(spec: dict[str, Any]) -> list[dict[str, Any]]:
    """Statements that contradict an established principle, with the basis, the assumption
    that causes the conflict and reframings that might preserve the intended function."""
    out: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    for p in cat.PRINCIPLES:
        if p.conflict is None:
            continue
        for sid, text in _texts(spec):
            m = p.conflict.search(text)
            if not m or (p.id, sid) in seen:
                continue
            seen.add((p.id, sid))
            out.append(
                {
                    "principle": p.id,
                    "principle_name": p.name,
                    "statement": sid,
                    "matched": m.group(0),
                    "basis": p.basis,
                    "principle_statement": p.statement,
                    "conflicting_assumption": p.conflict_reason,
                    "check": "text rule",
                    "reframes": [
                        {
                            "preserves": r.preserves,
                            "approach": r.approach,
                            "technologies": list(r.technologies),
                        }
                        for r in p.reframes
                    ],
                }
            )
    # numeric checks where the parameters exist (values are the user's, never invented)
    th, tc = _param(spec, "t_hot"), _param(spec, "t_cold")
    for eff_name in ("engine_efficiency", "efficiency", "conversion_efficiency"):
        eff = _param(spec, eff_name)
        if eff and th and tc:
            sh, sc, e = _si(th), _si(tc), _si(eff)
            if sh and sc is not None and e is not None and sh > 0 and sc < sh:
                carnot = 1 - sc / sh
                if e > carnot:
                    out.append(
                        _numeric(
                            "P2",
                            eff_name,
                            f"{eff_name} = {e:g} exceeds the Carnot limit "
                            f"1 - T_cold/T_hot = {carnot:.4g} for the supplied "
                            "temperatures",
                            f"{eff_name} <= {carnot:.4g}",
                        )
                    )
    cp = _param(spec, "cp")
    if cp and _si(cp) is not None and (_si(cp) or 0) > BETZ:
        out.append(
            _numeric(
                "P6",
                "cp",
                f"cp = {_si(cp):g} exceeds the Betz limit 16/27 ≈ 0.593 for an open-flow turbine",
                "cp <= 0.593",
            )
        )
    for i in prm.check(spec):
        if i["code"] == "physically_impossible":
            out.append(
                {
                    "principle": "physical rule",
                    "principle_name": "physical bound",
                    "statement": i["subject"],
                    "matched": i["message"],
                    "basis": "unit-aware physical bound (see parameter checks)",
                    "principle_statement": i["message"],
                    "conflicting_assumption": "the stated value",
                    "check": "numeric rule",
                    "reframes": [],
                }
            )
    return out


def _numeric(pid: str, subject: str, msg: str, bound: str) -> dict[str, Any]:
    p = cat.BY_ID[pid]
    return {
        "principle": pid,
        "principle_name": p.name,
        "statement": subject,
        "matched": msg,
        "basis": p.basis,
        "principle_statement": p.statement,
        "conflicting_assumption": f"the supplied value of {subject} (bound: {bound})",
        "check": "numeric rule",
        "reframes": [
            {"preserves": r.preserves, "approach": r.approach, "technologies": list(r.technologies)}
            for r in p.reframes
        ],
    }


def principles(spec: dict[str, Any]) -> list[dict[str, Any]]:
    """Principles relevant to the concept's domains (listed for checking, not as proof)."""
    ids: list[str] = []
    for d in spec.get("domains", []):
        ids += [i for i in cat.RELEVANT_BY_DOMAIN.get(d, ()) if i not in ids]
    out = [
        {
            "id": i,
            "name": cat.BY_ID[i].name,
            "statement": cat.BY_ID[i].statement,
            "basis": cat.BY_ID[i].basis,
            "category": "established_principle",
            "source": cat.CATALOGUE_REF,
        }
        for i in ids
    ]
    for d in spec.get("domains", []):
        if d in cat.DOMAIN_NOTES:
            out.append(
                {
                    "id": f"D:{d}",
                    "name": d,
                    "statement": cat.DOMAIN_NOTES[d],
                    "basis": "domain note",
                    "category": "established_principle",
                    "source": cat.CATALOGUE_REF,
                }
            )
    return out


def technologies(spec: dict[str, Any]) -> list[dict[str, Any]]:
    """For each functional requirement: candidate technology classes and cited evidence."""
    ev = spec.get("evidence", [])
    out = []
    for r in spec.get("requirements", []):
        if r.get("kind") != "function":
            continue
        keys = function_keys_for(spec, r)
        cands: list[dict[str, Any]] = []
        for k in keys:
            for t in cat.technologies_for(k, r["text"]):
                if any(c["name"] == t.name for c in cands):
                    continue
                cited = [
                    e["id"]
                    for e in ev
                    if e.get("technology") == t.name
                    and e["kind"] in ("demonstrated_technology", "research_finding", "measurement")
                ]
                against = [
                    e["id"]
                    for e in ev
                    if e.get("technology") == t.name and e["kind"] == "contradicting"
                ]
                cands.append(
                    {
                        "name": t.name,
                        "function": k,
                        "cue_match": bool(t.cues and re.search(t.cues, r["text"], re.I)),
                        "maturity": t.maturity,
                        "principle": t.principle,
                        "parameters": list(t.parameters),
                        "unknown_parameters": prm.unknown_parameters(spec, list(t.parameters)),
                        "failure_modes": list(t.failure_modes),
                        "evidence": cited,
                        "contradicting_evidence": against,
                        "maturity_source": cat.CATALOGUE_REF,
                    }
                )
        direct = [
            e["id"]
            for e in ev
            if r["id"] in e.get("about", [])
            and e["kind"] in ("demonstrated_technology", "research_finding", "measurement")
        ]
        out.append(
            {
                "requirement": r["id"],
                "text": r["text"],
                "function_keys": keys,
                "candidates": cands,
                "evidence": direct,
            }
        )
    return out


def claims(
    spec: dict[str, Any], conf: list[dict[str, Any]], techs: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """Each statement placed in one of five categories, with its basis."""
    out: list[dict[str, Any]] = []
    contradicted = {c["statement"] for c in conf}
    for p in principles(spec):
        out.append(
            {
                "subject": p["id"],
                "text": p["statement"],
                "category": "established_principle",
                "basis": p["basis"],
            }
        )
    for e in spec.get("evidence", []):
        if e["kind"] == "demonstrated_technology":
            out.append(
                {
                    "subject": e["id"],
                    "text": e["statement"],
                    "category": "demonstrated_technique",
                    "basis": e["source"].get("ref", ""),
                    "scope": e.get("scope", ""),
                }
            )
        elif e["kind"] == "established_principle":
            out.append(
                {
                    "subject": e["id"],
                    "text": e["statement"],
                    "category": "established_principle",
                    "basis": e["source"].get("ref") or "supplied",
                }
            )
        elif e["kind"] == "claim":
            out.append(
                {
                    "subject": e["id"],
                    "text": e["statement"],
                    "category": "unsupported_assumption",
                    "basis": "a claim without cited support",
                }
            )
        elif e["kind"] == "contradicting":
            out.append(
                {
                    "subject": e["id"],
                    "text": e["statement"],
                    "category": "contradicted_claim",
                    "basis": e["source"].get("ref") or "supplied contradicting evidence",
                }
            )
    for c in conf:
        out.append(
            {
                "subject": c["statement"],
                "text": c["matched"],
                "category": "contradicted_claim",
                "basis": f"{c['principle_name']}: {c['basis']}",
                "conflicting_assumption": c["conflicting_assumption"],
            }
        )
    for t in techs:
        for c in t["candidates"]:
            if c["evidence"]:
                continue
            if c["maturity"] in ("emerging", "research"):
                out.append(
                    {
                        "subject": t["requirement"],
                        "text": f"{c['name']} for {t['requirement']}",
                        "category": "speculative_extension",
                        "basis": f"catalogue maturity '{c['maturity']}', no cited "
                        "demonstration at the required scale",
                    }
                )
    for a in spec.get("assumptions", []):
        if a["id"] in contradicted:
            continue
        cited = any(a["id"] in (e.get("about") or []) for e in spec.get("evidence", []))
        if not cited:
            out.append(
                {
                    "subject": a["id"],
                    "text": a["text"],
                    "category": "unsupported_assumption",
                    "basis": "no evidence cited"
                    + ("" if a.get("confirmed", True) else "; inferred and unconfirmed"),
                }
            )
    for p in spec.get("parameters", []):
        if p.get("kind") == "assumed" and not (p.get("source") or {}).get("ref"):
            out.append(
                {
                    "subject": p["name"],
                    "text": f"{p['name']} = {p.get('value')} {p.get('unit') or ''}".strip(),
                    "category": "unsupported_assumption",
                    "basis": "assumed value without a reference",
                }
            )
    return out


def gaps(
    spec: dict[str, Any], techs: list[dict[str, Any]], conf: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """What is missing: unknowns, unquantified functions, unknown technology parameters,
    missing evidence, parameter errors, unresolved conflicts."""
    out: list[dict[str, Any]] = []

    def add(kind: str, subject: str, text: str, resolve: str) -> None:
        out.append(
            {
                "id": f"G{len(out) + 1}",
                "kind": kind,
                "subject": subject,
                "text": text,
                "how_to_resolve": resolve,
            }
        )

    for u in spec.get("unknowns", []):
        add("unknown", u["id"], u["text"], "the user states it, or research supplies it")
    for t in techs:
        if not t["candidates"]:
            add(
                "no_known_technology",
                t["requirement"],
                f"no technology class in the catalogue matches {t['requirement']}",
                "literature search for mechanisms that provide this function",
            )
        if not t["evidence"] and not any(c["evidence"] for c in t["candidates"]):
            add(
                "missing_evidence",
                t["requirement"],
                f"no cited evidence that any candidate achieves {t['requirement']} at the "
                "required performance",
                "research: find demonstrations with stated scope",
            )
        for c in t["candidates"][:3]:
            if c["unknown_parameters"]:
                add(
                    "unknown_parameters",
                    f"{t['requirement']}:{c['name']}",
                    f"{c['name']} needs {', '.join(c['unknown_parameters'])} (unknown)",
                    "measurement, datasheet or cited source; never assumed silently",
                )
    for i in prm.check(spec):
        if i["severity"] == "error":
            add("parameter_issue", i["subject"], i["message"], "correct the specification")
    for c in conf:
        add(
            "principle_conflict",
            c["statement"],
            f"conflicts with {c['principle_name']}: {c['conflicting_assumption']}",
            "remove the conflicting assumption or adopt a reframed architecture",
        )
    if not any(
        e["kind"] in ("research_finding", "demonstrated_technology")
        for e in spec.get("evidence", [])
    ):
        add(
            "no_literature",
            "concept",
            "no literature has been cited: novelty and prior art are not assessed",
            "run a research investigation (research tools)",
        )
    return out


def classify(
    spec: dict[str, Any], techs: list[dict[str, Any]], conf: list[dict[str, Any]]
) -> dict[str, Any]:
    """The overall classification, plus one per functional requirement."""
    issues = [i for i in prm.check(spec) if i["severity"] == "error"]
    limitations = [
        "The principle and technology catalogue is a short textbook list, not a literature "
        "review; global novelty is not assessed.",
        "Text rules can miss a conflict phrased in an unexpected way, or flag a phrase used "
        "in a different sense; each finding cites the matched text for review.",
    ]
    per: list[dict[str, Any]] = []
    for t in techs:
        evid = t["evidence"] + [e for c in t["candidates"] for e in c["evidence"]]
        mats = {c["maturity"] for c in t["candidates"]}
        own_conf = [c for c in conf if c["statement"] == t["requirement"]]
        if own_conf:
            k = 4
            why = "the requirement conflicts with " + ", ".join(
                c["principle_name"] for c in own_conf
            )
        elif evid:
            k = 1
            why = "cited evidence of a demonstrated technology or measurement: " + ", ".join(evid)
        elif "established" in mats:
            k = 2
            why = (
                "established technology classes provide this function ("
                + ", ".join(c["name"] for c in t["candidates"] if c["maturity"] == "established")
                + "), but no evidence is cited that they meet "
                "the stated targets"
            )
        elif mats:
            k = 3
            why = "only emerging or research-stage technology classes match this function"
        else:
            k = 3 if t["function_keys"] else 5
            why = (
                "no catalogue technology provides this function"
                if t["function_keys"]
                else "the function could not be mapped; more information is needed"
            )
        per.append(
            {
                "requirement": t["requirement"],
                "classification": CLASSES[k],
                "label": LABELS[CLASSES[k]],
                "reasoning": why,
                "evidence": evid,
            }
        )
    global_conf = [c for c in conf if c["statement"] not in {p["requirement"] for p in per}]
    if conf:
        k = 4
        reasoning = (
            "As stated, the concept conflicts with established principles: "
            + "; ".join(
                f"{c['principle_name']} ({c['statement']}: '{c['matched'][:80]}')" for c in conf[:4]
            )
            + ". The intended function may survive without the conflicting assumption: see "
            "the reframed architectures."
        )
        evidence = [f"{c['principle']}@{c['statement']}" for c in conf]
    elif not per:
        k = 5
        reasoning = "No intended function could be identified, so nothing can be assessed."
        evidence = []
    else:
        worst = max(
            int(next(i for i, v in CLASSES.items() if v == p["classification"])) for p in per
        )
        k = worst
        if k == 1 and (issues or not spec.get("acceptance_criteria")):
            k = 2
            limitations.append(
                "Downgraded from 'established': "
                + ("parameter errors remain" if issues else "no acceptance criteria")
            )
        reasoning = {
            1: "Every function is backed by cited evidence of a demonstrated technology and "
            "no conflict or parameter error was found.",
            2: "Each function maps to an established technology class, but no cited evidence "
            "shows the stated targets being met together; performance at the targets is "
            "unverified.",
            3: "At least one function depends on emerging or research-stage technology, or "
            "on no known mechanism: the concept is conceivable but technically unresolved.",
            5: "At least one function could not be mapped; more information is needed.",
        }[k]
        evidence = sorted({e for p in per for e in p["evidence"]})
    if issues and k != 4:
        reasoning += f" {len(issues)} parameter error(s) must be resolved."
    if not spec.get("evidence"):
        limitations.append(
            "No evidence has been supplied or researched; this assessment "
            "rests on the catalogue and the stated text only."
        )
    return {
        "classification": CLASSES[k],
        "label": LABELS[CLASSES[k]],
        "code": k,
        "reasoning": reasoning,
        "evidence": evidence,
        "limitations": limitations,
        "per_requirement": per,
        "unscoped_conflicts": len(global_conf),
        "novelty_assessed": False,
        "feasibility_levels_note": "This is a scientific plausibility classification. It "
        "does not establish mathematical, numerical, engineering or experimental "
        "feasibility (see evaluation).",
    }


def assess(spec: dict[str, Any]) -> dict[str, Any]:
    conf = conflicts(spec)
    techs = technologies(spec)
    cls = classify(spec, techs, conf)
    return {
        "schema_version": "concept.assessment.v0",
        "principles": principles(spec),
        "conflicts": conf,
        "technologies": techs,
        "claims": claims(spec, conf, techs),
        "gaps": gaps(spec, techs, conf),
        "parameters": prm.summary(spec),
        "dimensions": dimensions.check(spec),
        "classification": cls,
        "novelty_assessed": False,
    }
