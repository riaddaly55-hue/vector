"""Staged prototype planning (documents only: no construction, no purchasing).

A plan lists subsystems, components, required measurements, unresolved questions, the minimum
experimental validation, stages with objectives and pass/fail criteria, and the expertise and
resources needed. It never gives construction instructions. When the concept still conflicts
with an established principle, or no function is defined, or a parameter error remains, the
answer is ``cannot_specify_responsibly`` with the reasons. A concept whose application is
hazardous is refused. Elevated-risk concepts (high voltage, pressure, lithium cells,
hydrogen, lasers, radiation, medical, combustion) carry a mandatory professional safety review
before any stage beyond desk work.
"""

from __future__ import annotations

from typing import Any

from vector.concepts import parameters as prm

_EXPERTISE = {
    "energy": "power electronics / energy systems engineer",
    "thermal": "thermal engineer",
    "propulsion": "propulsion engineer",
    "aerospace": "aerospace engineer",
    "fluids": "fluid dynamics engineer",
    "wind": "wind energy engineer",
    "mechanics": "mechanical engineer",
    "electrical": "electrical engineer",
    "electromagnetism": "electromagnetics engineer",
    "optics": "optical engineer (laser safety officer where lasers are used)",
    "materials": "materials scientist",
    "biology": "biologist (with biosafety oversight)",
    "medicine": "clinical engineer and regulatory specialist",
    "computing": "embedded / software engineer",
    "communication": "RF / communications engineer",
    "chemistry": "chemist (with chemical safety oversight)",
    "cryogenics": "cryogenics specialist",
}


def plan(
    spec: dict[str, Any],
    assessment: dict[str, Any],
    archs: list[dict[str, Any]],
    evaluation: dict[str, Any] | None = None,
    architecture: str | None = None,
) -> dict[str, Any]:
    flags = set(spec.get("flags", []))
    base = {
        "schema_version": "concept.prototype.v0",
        "construction_instructions": False,
        "purchasing": False,
    }
    if "hazardous_application" in flags:
        return {
            **base,
            "status": "refused",
            "reasons": [
                "the concept describes a hazardous application (weapons, "
                "explosives or similar); no prototype plan is produced"
            ],
        }
    reasons = []
    cls = assessment["classification"]
    if cls["classification"] == "conflicts_with_established_principles" and not any(
        a["origin"] == "reframe" for a in archs if a["id"] == architecture
    ):
        reasons.append(
            "the concept as stated conflicts with an established principle; "
            "choose a reframed architecture or revise the idea first"
        )
    if cls["classification"] == "insufficient_information":
        reasons.append("no intended function could be identified")
    errors = [i for i in prm.check(spec) if i["severity"] == "error"]
    if errors:
        reasons.append(
            f"{len(errors)} parameter/constraint error(s) remain: "
            + "; ".join(i["message"] for i in errors[:3])
        )
    if not archs:
        reasons.append("no candidate architecture exists")
    chosen = next((a for a in archs if a["id"] == architecture), None) if architecture else None
    if architecture and chosen is None:
        reasons.append(f"unknown architecture {architecture}")
    if reasons:
        return {
            **base,
            "status": "cannot_specify_responsibly",
            "reasons": reasons,
            "what_would_unblock": [g["text"] for g in assessment.get("gaps", [])][:10],
        }
    candidates = [chosen] if chosen else [a for a in archs if not a.get("conflicts")][:3]
    targets = [
        r for r in spec.get("requirements", []) + spec.get("constraints", []) if r.get("target")
    ]
    unknown = sorted(
        {p["name"] for a in candidates for p in a["parameters"] if p["status"] != "known"}
    )
    subsystems = []
    for a in candidates:
        for rid, names in a.get("functional_architecture", {}).items():
            subsystems.append({"architecture": a["id"], "serves": rid, "components": names})
    measurements = [
        {
            "quantity": r["target"]["quantity"],
            "ref": r["id"],
            "criterion": f"{r['target']['operator']} {r['target']['value']:g} "
            f"{r['target'].get('unit') or ''}".strip(),
            "method": "to be specified by the responsible engineer (instrument, accuracy, "
            "conditions)",
        }
        for r in targets
    ] + [
        {
            "quantity": n,
            "ref": "unknown parameter",
            "criterion": "characterise (value and uncertainty)",
            "method": "measurement or datasheet",
        }
        for n in unknown[:12]
    ]
    unresolved = [g["text"] for g in assessment.get("gaps", [])][:15]
    elevated = "elevated_risk" in flags
    stages = [
        {
            "id": "S0",
            "name": "Desk study and specification",
            "objectives": [
                "resolve the unknown parameters from sources or measurements",
                "complete the literature review (prior art, demonstrated performance)",
                "confirm or correct the inferred requirements",
            ],
            "pass": "every required parameter has a value with a source; the user confirms the "
            "requirements",
            "fail": "a required parameter cannot be obtained, or "
            "research contradicts a key assumption",
            "physical_work": False,
        },
        {
            "id": "S1",
            "name": "Model validation (computational)",
            "objectives": [
                "evaluate each candidate's model at nominal and range-bound inputs",
                "simulate dynamic behaviour where a model exists",
            ],
            "pass": "the model meets the targets across the stated ranges",
            "fail": "the model misses a target at nominal inputs",
            "note": "passing S1 is not evidence that a device works",
            "physical_work": False,
        },
        {
            "id": "S2",
            "name": "Subsystem bench characterisation",
            "objectives": [f"measure {m['quantity']} ({m['criterion']})" for m in measurements[:6]]
            or ["characterise each subsystem's key performance quantity"],
            "pass": "measured values meet the criteria with stated uncertainty",
            "fail": "a measured value misses its criterion beyond uncertainty",
            "requires": ["qualified personnel", "a safety review"]
            if elevated
            else ["qualified personnel"],
            "physical_work": True,
        },
        {
            "id": "S3",
            "name": "Integrated proof of concept in a defined scope",
            "objectives": [
                "demonstrate the intended function under the stated operating conditions",
                "record the scope (conditions, duration, limits)",
            ],
            "pass": "all acceptance criteria met within the recorded scope",
            "fail": "any acceptance criterion missed",
            "requires": ["S2 passed", "user approval", "professional safety review"]
            if elevated
            else ["S2 passed", "user approval"],
            "physical_work": True,
        },
    ]
    domains = spec.get("domains", [])
    return {
        **base,
        "status": "proposed",
        "architectures": [a["id"] for a in candidates],
        "subsystems": subsystems,
        "components": sorted({c["name"] for a in candidates for c in a["components"]}),
        "measurements": measurements,
        "unresolved_questions": unresolved,
        "minimum_validation": [m for m in measurements if m["ref"] != "unknown parameter"][:6]
        or [
            {
                "quantity": "intended function",
                "criterion": "observed under stated conditions",
                "ref": "functions",
            }
        ],
        "stages": stages,
        "expertise": sorted({_EXPERTISE[d] for d in domains if d in _EXPERTISE})
        or ["a systems engineer for the concept's domain"],
        "resources": [
            "access to measurement instruments appropriate to the quantities "
            "above (to be specified)",
            "time for literature review",
        ],
        "safety": (
            "ELEVATED RISK: a professional safety review is mandatory before any "
            "physical stage (S2, S3)."
            if elevated
            else "Standard laboratory safety practice applies to physical stages."
        ),
        "disclaimer": "A plan for investigation, not construction instructions. No physical "
        "work, purchasing or external action is taken by V.E.C.T.O.R.",
    }
