"""Mission templates: compile an objective into bound steps, deterministically.

V0 has two templates, chosen by reading the objective with rules (no model):

* ``gear_train_investigation`` — a modelling request for meshing gears (English or Arabic, the
  Reality Engine's parser). The engineering agent builds the virtual prototype and runs the
  kinematics solver; the mathematics agent independently calculates the ratio, output speed and
  centre distances; the research agent retrieves related literature (an external request that
  Guardian puts to the user). Cross-checks compare the solver with the independent calculation.
* ``concept_investigation`` — any other idea: the concept, assessment, architecture, evaluation,
  prototype-plan and report chain of the Concept-to-Reality engine, plus literature retrieval.

Missing critical values are reported (``needs_input``) instead of being invented.
"""

from __future__ import annotations

import math
import re
from datetime import datetime
from typing import Any
from uuid import uuid4

from vector.missions.schema import Check, CrossCheck, Mission, MissionError, Step
from vector.reality import request as RQ

TEMPLATES = ("gear_train_investigation", "concept_investigation", "gear_train_team")
REF = "$ref"


def ref(step: str, path: str) -> dict[str, str]:
    return {REF: f"{step}.{path}"}


def _lang(text: str) -> str:
    return "ar" if re.search(r"[؀-ۿ]", text) else "en"


def compile_objective(
    objective: str,
    *,
    now: datetime,
    template: str | None = None,
    research: bool = True,
    mission_id: str | None = None,
) -> Mission:
    text = objective.strip()
    if not text:
        raise MissionError("empty_objective", "the objective is empty")
    chosen = template or (
        "gear_train_investigation" if RQ.is_modeling_request(text) else "concept_investigation"
    )
    if chosen not in TEMPLATES:
        raise MissionError("unknown_template", f"unknown template {chosen!r}", templates=TEMPLATES)
    build = {
        "gear_train_investigation": _gear_train,
        "gear_train_team": _gear_team,
        "concept_investigation": _concept,
    }[chosen]
    fields = build(text, research=research)
    return Mission(
        id=mission_id or str(uuid4()),
        objective=objective,
        template=chosen,
        created_at=now,
        updated_at=now,
        **fields,
    )


# ---- gear train ------------------------------------------------------------------------------


def _gear_train(text: str, *, research: bool) -> dict[str, Any]:
    p = RQ.parse(text)
    missing = p.missing()
    if "driver_rpm" not in p.fields:
        missing.append("driver_speed_rpm")
    if missing:
        q = RQ.question(p, _lang(text)) if p.missing() else ""
        raise MissionError(
            "needs_input",
            "the objective does not state every critical value; nothing is assumed",
            missing=missing,
            question=q or "What is the driver gear's speed in rpm?",
            understood=p.as_dict(),
        )
    req = p.to_request()
    z = list(req.teeth)
    n = len(z)
    m = req.module_mm
    n_in = req.driver_rpm
    assert n_in is not None
    sign = -1 if (n - 1) % 2 else 1
    values: dict[str, float] = {f"z{i + 1}": float(t) for i, t in enumerate(z)}
    values |= {"m": m, "n_in": n_in, "s": float(sign)}
    definitions = [
        {"name": "ratio", "expression": f"z1/z{n}"},
        {"name": "n_out", "expression": "s*n_in*ratio"},
    ] + [{"name": f"a_{i}_{i + 1}", "expression": f"m*(z{i}+z{i + 1})/2"} for i in range(1, n)]
    steps = [
        Step(
            id="S1",
            title="Build the virtual prototype from the stated values",
            purpose="A parametric gear-train scene with validated involute geometry, mesh "
            "analysis and interference check. Runs as the user: the Reality Engine takes "
            "dimensions only from the user, and these are the objective's own values.",
            owner="user",
            tool_id="reality.create",
            arguments={
                "request": req.model_dump(mode="json"),
                "reason": "mission: virtual prototype of the stated gear train",
            },
            epistemic="structured",
            checks=[
                Check(id="scene", description="a scene was created", path="scene_id", op="exists"),
                Check(
                    id="meshed",
                    description="every gear pair meshes at its centre distance",
                    path="data.analyses.*.meshed",
                    op="eq",
                    value=True,
                ),
                Check(
                    id="no_interference",
                    description="no tooth interference in the sampled positions",
                    path="data.analyses.*.interference_positions",
                    op="eq",
                    value=0,
                ),
                Check(
                    id="contact_ratio",
                    description="contact ratio of at least 1.2 (a common design guideline, "
                    "not a standard)",
                    path="data.analyses.*.contact_ratio",
                    op="gte",
                    value=1.2,
                ),
            ],
        ),
        Step(
            id="S2",
            title="Simulate the kinematics",
            purpose="Run the registered kinematics solver on the scene.",
            owner="engineering",
            tool_id="reality.simulate",
            arguments={"scene_id": ref("S1", "scene_id"), "duration_s": 2.0, "steps": 5},
            depends_on=["S1"],
            epistemic="computed_by_solver",
            checks=[
                Check(
                    id="ok",
                    description="the solver reports success",
                    path="data.ok",
                    op="eq",
                    value=True,
                ),
                Check(
                    id="implemented",
                    description="the solver is an implemented solver, not a placeholder",
                    path="data.solver.status",
                    op="eq",
                    value="implemented",
                ),
            ],
        ),
        Step(
            id="S3",
            title="Independent calculation of ratio, output speed and centre distances",
            purpose="The mathematics agent computes the expected values from the stated teeth, "
            "module and speed, without the solver.",
            owner="mathematics",
            tool_id="science.evaluate_model",
            arguments={"definitions": definitions, "cases": [{"id": "train", "values": values}]},
            epistemic="calculated",
            checks=[
                Check(
                    id="verified",
                    description="the computation verified itself by an independent method",
                    path="verification.status",
                    op="eq",
                    value="numerically_verified",
                ),
                Check(
                    id="no_failures",
                    description="every definition evaluated",
                    path="result.failed",
                    op="eq",
                    value=0,
                ),
            ],
        ),
    ]
    if research:
        steps.append(_research_step("S4", "involute spur gear train kinematics contact ratio"))
    cross = [
        CrossCheck(
            id="output_speed",
            description="solver output speed equals the independently calculated speed",
            left=f"S2.data.outputs.joint_speeds_rpm.j_shaft_{n}",
            right="S3.result.cases.0.values.n_out",
            rel_tol=1e-9,
        )
    ]
    if req.centre_distance_mm is None:
        cross += [
            CrossCheck(
                id=f"centre_{i}_{i + 1}",
                description=f"modelled centre distance of gears {i} and {i + 1} equals the "
                "standard m(z1+z2)/2",
                left=f"S1.data.analyses.{i - 1}.centre_distance_m",
                right=f"S3.result.cases.0.values.a_{i}_{i + 1}",
                scale=1000.0,
                rel_tol=1e-9,
            )
            for i in range(1, n)
        ]
    sources = dict(req.sources)
    title = (
        f"Gear train {'/'.join(map(str, z))}, module {m:g} mm, driver {n_in:g} rpm"
        if n > 2
        else f"Gear pair {z[0]}/{z[1]}, module {m:g} mm, driver {n_in:g} rpm"
    )
    return {
        "title": title,
        "interpretation": {
            "teeth": z,
            "module_mm": m,
            "driver_rpm": n_in,
            "sources": {k: str(v) for k, v in sources.items()},
            "defaults_applied": "the Reality Engine fills unstated geometry (pressure angle, "
            "face width, backlash, shaft diameter) with its documented defaults, labelled in "
            "the scene",
        },
        "assumptions": [
            "a simple external spur gear train: each mesh reverses the direction of rotation",
            "the expected values come from the stated teeth, module and driver speed only",
        ],
        "limitations": [
            "kinematics only: no loads, torque, stress, efficiency or dynamics are computed",
            "a virtual prototype from idealised geometry; not a validated or manufacturable design",
        ],
        "steps": steps,
        "cross_checks": cross,
    }


# ---- gear train, as a team of specialists ------------------------------------------------------


def _gear_team(text: str, *, research: bool) -> dict[str, Any]:
    """The gear-train investigation as coordinated work between specialists and two engines.

    S1 user          Reality Engine   builds the stated geometry          ─┐
    S3 mathematics   Scientific       calculates ratio, speed, distances  ─┤ (in parallel)
       verification  gate             model centre distance = m(z1+z2)/2  ─┘
    S2 engineering   Reality Engine   simulates the kinematics (only after the gate passes)
    S4 data_analysis Scientific       regresses the simulated angle series it is handed:
                                      the slope is an independent estimate of the output speed
       verification  final checks     solver speed = calculation = trajectory estimate
    S5 research      web (optional)   literature, only once both speed checks pass (gated)

    Every value a step consumes is another step's recorded output (a validated handoff)."""
    base = _gear_train(text, research=False)
    steps: list[Step] = base["steps"]
    cross: list[CrossCheck] = base["cross_checks"]
    n = len(base["interpretation"]["teeth"])
    s1, s2, s3 = steps
    if not any(c.id.startswith("centre_") for c in cross):
        # a stated centre distance is built as stated; the Verification agent still compares
        # it with the standard relation for unshifted gears before the solver may run
        cross += [
            CrossCheck(
                id=f"centre_{i}_{i + 1}",
                description=f"modelled centre distance of gears {i} and {i + 1} equals the "
                "standard m(z1+z2)/2 for unshifted gears (the stated value is checked, not "
                "replaced)",
                left=f"S1.data.analyses.{i - 1}.centre_distance_m",
                right=f"S3.result.cases.0.values.a_{i}_{i + 1}",
                scale=1000.0,
                rel_tol=1e-9,
            )
            for i in range(1, n)
        ]
    centre = [c.id for c in cross if c.id.startswith("centre_")]
    s2.arguments = {**s2.arguments, "steps": 21}
    s2.depends_on = ["S1", "S3"] if centre else ["S1"]
    s2.gates = centre
    s2.purpose += (
        " Runs only after the Verification agent's gate confirms the modelled centre "
        "distances equal the independent calculation."
        if centre
        else ""
    )
    s4 = Step(
        id="S4",
        title="Estimate the output speed from the simulated trajectory",
        purpose="The data analysis agent receives the solver's sampled time series and fits "
        "angle against time by least squares. The slope is the output shaft's speed, estimated "
        "from the samples rather than read from the solver's speed field.",
        owner="data_analysis",
        tool_id="science.statistics",
        arguments={
            "analysis": "regression",
            "x": ref("S2", "data.outputs.times_s"),
            "y": ref("S2", f"data.outputs.joint_angles_rad.j_shaft_{n}"),
        },
        depends_on=["S2"],
        epistemic="calculated",
        checks=[
            Check(
                id="linear",
                description="the output angle is linear in time (constant speed): R² ≥ 0.999999",
                path="result.descriptive.r_squared",
                op="gte",
                value=0.999999,
            ),
            Check(
                id="samples",
                description="the fit used every sample handed over (21)",
                path="result.descriptive.n",
                op="eq",
                value=21,
            ),
        ],
    )
    cross.append(
        CrossCheck(
            id="trajectory_speed",
            description="output speed estimated from the simulated trajectory (rad/s → rpm) "
            "equals the independently calculated speed",
            left="S4.result.descriptive.slope",
            right="S3.result.cases.0.values.n_out",
            scale=60.0 / (2.0 * math.pi),
            rel_tol=1e-6,
        )
    )
    steps = [s1, s3, s2, s4]
    if research:
        r = _research_step("S5", "involute spur gear train kinematics contact ratio")
        r.depends_on = ["S2", "S3", "S4"]
        r.gates = ["output_speed", "trajectory_speed"]
        r.purpose += " Gated: it runs only after both speed checks pass."
        steps.append(r)
    return {
        **base,
        "title": base["title"] + " (specialist team)",
        "assumptions": [
            *base["assumptions"],
            "the trajectory estimate fits the solver's sampled angles; agreement shows the "
            "sampled motion and the calculation are consistent, not that the model is physical",
        ],
        "steps": steps,
        "cross_checks": cross,
    }


# ---- concept ---------------------------------------------------------------------------------


def _concept(text: str, *, research: bool) -> dict[str, Any]:
    cid = ref("S1", "concept_id")
    steps = [
        Step(
            id="S1",
            title="Structure the idea",
            purpose="Stated versus inferred elements, parameters and unknowns.",
            owner="engineering",
            tool_id="concepts.create",
            arguments={"text": text[:20_000]},
            epistemic="structured",
            checks=[
                Check(
                    id="concept",
                    description="a concept project exists",
                    path="concept_id",
                    op="exists",
                )
            ],
        ),
        Step(
            id="S2",
            title="Scientific assessment",
            purpose="Principles, conflicts, gaps and a plausibility classification.",
            owner="scientific",
            tool_id="concepts.assess",
            arguments={"concept_id": cid},
            depends_on=["S1"],
            epistemic="assessed",
            checks=[
                Check(
                    id="classified",
                    description="the concept has a plausibility classification",
                    path="classification.classification",
                    op="exists",
                ),
                Check(
                    id="no_novelty_claim",
                    description="novelty is not claimed without prior-art investigation",
                    path="classification.novelty_assessed",
                    op="eq",
                    value=False,
                ),
            ],
        ),
        Step(
            id="S3",
            title="Competing architectures",
            purpose="Candidate architectures kept side by side until evidence decides.",
            owner="engineering",
            tool_id="concepts.generate_architectures",
            arguments={"concept_id": cid},
            depends_on=["S2"],
            epistemic="generated",
            checks=[
                Check(
                    id="candidates",
                    description="at least two competing architectures",
                    path="architectures",
                    op="len_gte",
                    value=2,
                )
            ],
        ),
        Step(
            id="S4",
            title="Computational evaluation",
            purpose="The evaluation plan and any Guardian-checked computations it can run.",
            owner="engineering",
            tool_id="concepts.evaluate",
            arguments={"concept_id": cid},
            depends_on=["S3"],
            epistemic="assessed",
            checks=[
                Check(
                    id="planned",
                    description="an evaluation plan exists",
                    path="plan",
                    op="len_gte",
                    value=1,
                )
            ],
        ),
        Step(
            id="S5",
            title="Prototype roadmap",
            purpose="Staged investigation plan with measurements and pass/fail criteria.",
            owner="engineering",
            tool_id="concepts.plan_prototype",
            arguments={"concept_id": cid},
            depends_on=["S4"],
            epistemic="generated",
            checks=[
                Check(
                    id="stages",
                    description="the roadmap has stages",
                    path="prototype.stages",
                    op="len_gte",
                    value=1,
                ),
                Check(
                    id="not_instructions",
                    description="the roadmap is not construction instructions",
                    path="prototype.construction_instructions",
                    op="eq",
                    value=False,
                ),
            ],
        ),
        Step(
            id="S6",
            title="Concept report",
            purpose="The traceable concept report.",
            owner="engineering",
            tool_id="concepts.report",
            arguments={"concept_id": cid},
            depends_on=["S5"],
            epistemic="assessed",
            checks=[
                Check(
                    id="report", description="the report was written", path="markdown", op="truthy"
                )
            ],
        ),
    ]
    if research:
        words = re.findall(r"\w+", text)[:14]
        steps.append(_research_step("S7", " ".join(words) or text[:120]))
    first = text.splitlines()[0][:90]
    return {
        "title": f"Concept investigation: {first}",
        "interpretation": {"idea": text[:500]},
        "assumptions": ["the idea is read with rules; stated and inferred elements are kept apart"],
        "limitations": [
            "an investigation, not an invention or a validated design",
            "rule-based assessment; no real model contributed",
        ],
        "steps": steps,
        "cross_checks": [],
    }


def _research_step(step_id: str, query: str) -> Step:
    return Step(
        id=step_id,
        title="Retrieve related literature",
        purpose="Scholarly works from OpenAlex. External content: untrusted, cited, not "
        "used as evidence for any check.",
        owner="research",
        tool_id="web.search_scholarly",
        arguments={"query": query[:300], "provider": "openalex", "max_results": 5},
        epistemic="retrieved",
        required=False,
        checks=[
            Check(
                id="works",
                description="at least one work was retrieved",
                path="results",
                op="len_gte",
                value=1,
            )
        ],
    )
