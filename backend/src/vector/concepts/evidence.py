"""Evidence basis of a candidate architecture (Day 19.1).

Each element a candidate relies on is placed in one evidence tier, with the reasoning and the
evidence references that put it there:

* ``established_principle``: textbook physics the candidate uses (from the catalogue's
  principles, with their basis);
* ``demonstrated_technology``: a technology class known to exist. With a cited source
  (``demonstrated_technology`` evidence naming the class) its evidence status is ``cited``;
  with only the catalogue's maturity label it is ``catalogue_only``, which does **not** show
  the class meets this concept's targets;
* ``existing_implementation``: a cited, existing system that already delivers the function
  (``existing_implementation`` evidence naming the class or the requirement);
* ``theoretical_extension``: a research-stage class, or a concept that extends known
  technology beyond what is demonstrated;
* ``speculative_component``: a component that is not a known class (model-proposed or named by
  the user) and has no cited evidence;
* ``unsupported_assumption``: an assumption of the concept or the candidate that no evidence
  backs (including a placeholder such as an energy source not yet selected).

The verdict is conservative: ``insufficient evidence`` unless every component that does work
has cited evidence. Missing evidence is never read as support, and computational results do not
change any tier (they belong to the separate feasibility levels).
"""

from __future__ import annotations

from typing import Any

from vector.concepts import catalogue as cat

TIERS = (
    "established_principle",
    "demonstrated_technology",
    "existing_implementation",
    "theoretical_extension",
    "speculative_component",
    "unsupported_assumption",
)
_SUPPORT = ("demonstrated_technology", "existing_implementation", "measurement", "research_finding")
_CONVENTION = {
    "power conditioning and distribution",
    "heat rejection path",
    "structure and enclosure",
}


def _cites(spec: dict[str, Any], name: str, reqs: set[str], kinds: tuple[str, ...]) -> list[str]:
    return [
        e["id"]
        for e in spec.get("evidence", [])
        if e["kind"] in kinds
        and (e.get("technology") == name or (reqs & set(e.get("about", []))))
        and (e.get("technology") in (None, name))
    ]


def component_tier(spec: dict[str, Any], c: dict[str, Any]) -> dict[str, Any]:
    name = c["name"]
    reqs = {str(c["serves"])} if c.get("serves") else set()
    against = [
        e["id"]
        for e in spec.get("evidence", [])
        if e["kind"] == "contradicting" and e.get("technology") == name
    ]
    impl = _cites(spec, name, reqs, ("existing_implementation",))
    demo = [
        e["id"]
        for e in spec.get("evidence", [])
        if e["kind"] in ("demonstrated_technology", "measurement", "research_finding")
        and e.get("technology") == name
    ]
    status = c.get("status") or c.get("maturity")
    if c.get("placeholder") or status == "to_be_selected":
        tier, why, ev_status = (
            "unsupported_assumption",
            "a suitable component is assumed to exist but none is selected yet",
            "none",
        )
    elif impl:
        tier, why, ev_status = (
            "existing_implementation",
            "a cited existing system delivers this function with this class",
            "cited",
        )
    elif name in _CONVENTION or c.get("function") in (
        "condition_power",
        "reject_heat",
        "contain_and_protect",
    ):
        tier, why, ev_status = (
            "demonstrated_technology",
            "generic engineering convention (no specific part, size or rating)",
            "convention",
        )
    elif name in cat.BY_NAME:
        t = cat.BY_NAME[name]
        if t.maturity == "research":
            tier = "theoretical_extension"
            why = "research-stage class (catalogue): availability and scale unresolved"
        elif t.maturity == "emerging":
            tier = "demonstrated_technology"
            why = "emerging class (catalogue): demonstrated, but scale and performance vary"
        else:
            tier = "demonstrated_technology"
            why = "established class (catalogue)"
        ev_status = "cited" if demo else "catalogue_only"
        if not demo:
            why += "; no cited source shows it meets this concept's targets"
    else:
        tier = "speculative_component"
        why = "not a known technology class and no cited evidence"
        ev_status = "cited" if demo else "none"
        if demo:
            tier, why = "theoretical_extension", "not a catalogue class; cited evidence exists"
    if against:
        why += f"; contradicting evidence {', '.join(against)}"
    return {
        "element": c.get("id") or name,
        "name": name,
        "kind": "component",
        "tier": tier,
        "evidence_status": "contested" if against else ev_status,
        "evidence": impl or demo,
        "contradicting": against,
        "reasoning": why,
    }


def profile(
    spec: dict[str, Any], arch: dict[str, Any], assessment: dict[str, Any] | None = None
) -> dict[str, Any]:
    """Tiered evidence basis and a conservative verdict for one architecture."""
    comps = (arch.get("structure") or {}).get("components") or arch["components"]
    items = [component_tier(spec, c) for c in comps]
    principles = sorted({c.get("principle") for c in arch["components"] if c.get("principle")})
    for p in (assessment or {}).get("principles", [])[:12]:
        items.append(
            {
                "element": p["id"],
                "name": p["name"],
                "kind": "principle",
                "tier": "established_principle",
                "evidence_status": "textbook",
                "evidence": [],
                "contradicting": [],
                "reasoning": f"basis: {p.get('basis', 'textbook physics')}",
            }
        )
    for text in [*arch.get("assumptions", []), *[a["text"] for a in spec.get("assumptions", [])]][
        :20
    ]:
        items.append(
            {
                "element": None,
                "name": text[:200],
                "kind": "assumption",
                "tier": "unsupported_assumption",
                "evidence_status": "none",
                "evidence": [],
                "contradicting": [],
                "reasoning": "an assumption: no evidence in the specification backs it",
            }
        )
    counts = {t: sum(1 for i in items if i["tier"] == t) for t in TIERS}
    working = [
        i for i in items if i["kind"] == "component" and i["evidence_status"] != "convention"
    ]
    uncited = [i["name"] for i in working if i["evidence_status"] not in ("cited",)]
    contested = [i["name"] for i in items if i["evidence_status"] == "contested"]
    if arch.get("conflicts"):
        verdict = "conflicts_with_established_principles"
        why = "inherits a principle conflict: " + ", ".join(arch["conflicts"])
    elif counts["speculative_component"]:
        verdict = "speculative"
        why = "relies on component(s) that are not known technology classes"
    elif contested:
        verdict = "contested"
        why = "contradicting evidence for " + ", ".join(contested)
    elif uncited:
        verdict = "insufficient_evidence"
        why = (
            f"{len(uncited)} component(s) without cited evidence for this concept's targets: "
            + ", ".join(uncited[:6])
        )
    else:
        verdict = "supported_by_cited_evidence"
        why = (
            "every working component has cited evidence (support for the class, not a "
            "demonstration of this device)"
        )
    return {
        "schema_version": "concept.evidence.v1",
        "items": items,
        "counts": counts,
        "principles_used": principles,
        "verdict": verdict,
        "reasoning": why,
        "limitations": [
            "catalogue maturity labels are orientation, not cited evidence",
            "cited evidence about a class does not show this device meets its targets",
            "computation and simulation results do not change evidence tiers",
        ],
    }
