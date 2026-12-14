"""Completion assessment and the consolidated mission report.

The verdict is computed from the recorded step statuses, acceptance checks and cross-checks; it
is never asserted. The report cites every step's tool execution (where its Guardian decision,
arguments and full output are kept), labels each contribution with what kind of knowledge it is,
and repeats the assumptions and limitations the engines reported.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from vector.missions import refs
from vector.missions.schema import CheckResult, Mission, Step

EPISTEMIC_LABEL = {
    "computed_by_solver": "computed by a registered solver (under its stated assumptions)",
    "calculated": "independent mathematical calculation",
    "retrieved": "retrieved external content (untrusted; not used as evidence)",
    "structured": "structured from the user's statements and documented defaults",
    "assessed": "rule-based assessment",
    "generated": "generated proposals (not findings)",
}


def _fmt(v: Any) -> str:
    if isinstance(v, float):
        return f"{v:.6g}"
    return str(v)


def summarise(step: Step, output: dict[str, Any]) -> str:
    """One or two sentences from the real output, per tool."""
    raw = output.get("data")
    data: dict[str, Any] = raw if isinstance(raw, dict) else {}
    t = step.tool_id
    if t == "reality.create":
        an = data.get("analyses") or []
        parts = [
            f"pair {i + 1}: centre distance {a.get('centre_distance_m', 0) * 1000:.4g} mm, "
            f"contact ratio {_fmt(a.get('contact_ratio'))}, "
            f"{a.get('interference_positions')} interference position(s) in "
            f"{a.get('interference_samples')} samples"
            for i, a in enumerate(an)
        ]
        return f"Scene {output.get('scene_id')}: " + "; ".join(parts)
    if t == "reality.simulate":
        speeds = (data.get("outputs") or {}).get("joint_speeds_rpm") or {}
        solver = data.get("solver") or {}
        sp = ", ".join(f"{k} {_fmt(v)} rpm" for k, v in speeds.items())
        return f"Solver {solver.get('id')} {solver.get('version')}: {sp}"
    if t == "science.evaluate_model":
        src = data or output
        cases = ((src.get("result") or {}).get("cases") or [{}])[0].get("values") or {}
        ver = (src.get("verification") or {}).get("summary", "")
        return ", ".join(f"{k} = {_fmt(v)}" for k, v in cases.items()) + (
            f" ({ver})" if ver else ""
        )
    if t == "web.search_scholarly":
        works = output.get("results") or []
        titles = "; ".join(str(w.get("title", ""))[:90] for w in works[:3])
        return f"{len(works)} work(s) from {output.get('provider')}: {titles}"
    text = output.get("text") or data.get("text") or ""
    return str(text).split("\n")[0][:300]


def _count(items: list[CheckResult]) -> dict[str, int]:
    out = {"passed": 0, "failed": 0, "not_evaluable": 0}
    for r in items:
        out[r.status] += 1
    return out


def independence_issues(m: Mission) -> list[str]:
    """The Verification agent's rule for dynamic missions: every completed computation
    (solver or calculation) must be compared with an independent result by a cross-check."""
    refd = {c.left.split(".", 1)[0] for c in m.cross_checks} | {
        c.right.split(".", 1)[0] for c in m.cross_checks
    }
    return [
        f"{s.id} ({s.tool_id}) was not compared with an independent result"
        for s in m.steps
        if s.status == "completed"
        and s.epistemic in {"computed_by_solver", "calculated"}
        and s.id not in refd
    ]


def finalise(
    mission: Mission,
    now: datetime,
    *,
    outputs: dict[str, Any] | None = None,
    cancelled: bool = False,
) -> None:
    outputs = outputs or {}
    mission.cross_check_results = [refs.cross_check(c, outputs) for c in mission.cross_checks]
    steps = mission.steps
    counts: dict[str, int] = {}
    for s in steps:
        counts[s.status] = counts.get(s.status, 0) + 1
    checks = [r for s in steps for r in s.check_results]
    required_ok = all(s.status == "completed" for s in steps if s.required)
    required_output = all(s.status in ("completed", "check_failed") for s in steps if s.required)
    independence = independence_issues(mission) if mission.origin == "dynamic" else []
    all_ok = (
        not independence
        and all(s.status == "completed" for s in steps)
        and all(r.status == "passed" for r in checks)
        and all(r.status == "passed" for r in mission.cross_check_results)
    )
    if cancelled:
        status = "cancelled"
    elif all_ok:
        status = "completed"
    elif required_output:
        status = "completed_with_issues"
    else:
        status = "failed"
    issues = [
        f"{s.id} {s.title}: {s.status}" + (f" ({s.error.get('code')})" if s.error else "")
        for s in steps
        if s.status != "completed"
    ] + [
        f"{s.id} check {r.id}: {r.status}" for s in steps for r in s.check_results
        if r.status != "passed"
    ] + [
        f"cross-check {r.id}: {r.status}" for r in mission.cross_check_results
        if r.status != "passed"
    ] + independence  # fmt: skip
    mission.status = status  # type: ignore[assignment]
    mission.verification = {
        "objective_achieved": status == "completed",
        "required_steps_completed": required_ok,
        "steps": counts,
        "checks": _count(checks),
        "cross_checks": _count(mission.cross_check_results),
        "issues": issues,
        "evidence": [
            {
                "step": s.id,
                "agent": s.owner,
                "tool": s.tool_id,
                "execution_id": s.execution_id,
                "guardian": s.decision.rule or s.decision.verdict or None,
            }
            for s in steps
            if s.execution_id
        ],
        "statement": _statement(status, issues),
        "basis": "computed from recorded step statuses, acceptance checks and cross-checks",
        "verified_by": "agent:verification (deterministic rules)",
    }
    mission.finished_at = mission.updated_at = now
    mission.report = render(mission, outputs)


def outcome_section(m: Mission) -> list[str]:
    """The Coordinator's consolidated outcome with its grounding verdict (report lines)."""
    o = m.outcome
    if not o.get("text"):
        return []
    g = (
        "grounded: every number appears in the recorded results"
        if o.get("grounded")
        else "NOT grounded: " + ", ".join(o.get("ungrounded_numbers", [])) + " not in results"
    )
    by = f"{o.get('by', 'agent:coordinator')} via {o.get('provider')}/{o.get('model')}"
    return ["", "## Coordinator's outcome", "", o["text"], "", f"_({by}; {g})_"]


def add_outcome(m: Mission) -> None:
    """Insert the outcome section into an already rendered report (before Provenance)."""
    section = "\n".join(outcome_section(m))
    if section and "## Coordinator's outcome" not in m.report:
        m.report = m.report.replace("\n\n## Provenance", section + "\n\n## Provenance", 1)


def _statement(status: str, issues: list[str]) -> str:
    if status == "completed":
        return (
            "Every step completed through Guardian-checked tools, and every acceptance check "
            "and cross-check passed. This verifies internal consistency of the mission's "
            "results under their stated assumptions; it is not physical validation."
        )
    if status == "cancelled":
        return "The user cancelled the mission before it finished."
    if status == "completed_with_issues":
        return f"Every required step produced output, but {len(issues)} issue(s) remain."
    return "A required step did not complete: the objective was not achieved."


def _engine_notes(outputs: dict[str, Any], key: str) -> list[tuple[str, str]]:
    out: list[tuple[str, str]] = []
    for sid, o in sorted(outputs.items()):
        raw = o.get("data")
        data: dict[str, Any] = raw if isinstance(raw, dict) else {}
        for src in (o, data):
            vals = src.get(key)
            if isinstance(vals, list):
                out += [(sid, str(v)[:300]) for v in vals[:8] if isinstance(v, str)]
    return list(dict.fromkeys(out))


def render(m: Mission, outputs: dict[str, Any]) -> str:
    v = m.verification
    lines = [
        f"# Mission report: {m.title}",
        "",
        f"**Status:** {m.status}. {v.get('statement', '')}",
        "",
        "## Objective (as given)",
        "",
        "> " + m.objective.replace("\n", "\n> "),
        "",
        "## Interpretation",
        "",
    ]
    for k, val in m.interpretation.items():
        lines.append(f"- **{k}**: {val}")
    if m.values:
        lines += ["", "## Stated values (each found in its source)", ""]
        lines += [
            f"- {x['name']} = {x['value']} {x.get('unit', '')} — {x['source']}" for x in m.values
        ]
    if m.memory_used:
        lines += ["", "## Memories offered to the planner", ""]
        lines += [f"- `{x['id']}`: {x['text']}" for x in m.memory_used]
    lines += [
        "",
        "## Steps",
        "",
        "| Step | Agent | Tool | Guardian | Status | Time | Execution |",
        "|---|---|---|---|---|---|---|",
    ]
    for s in m.steps:
        g = s.decision.rule or s.decision.verdict or "—"
        ms = f"{s.duration_ms:.0f} ms" if s.duration_ms is not None else "—"
        lines.append(
            f"| {s.id} {s.title} | {s.owner} | `{s.tool_id}` | {g} | {s.status} | {ms} "
            f"| `{s.execution_id or '—'}` |"
        )
    lines += ["", "## Results", ""]
    for s in m.steps:
        label = EPISTEMIC_LABEL[s.epistemic]
        body = s.summary or (s.error.get("message", "") if s.error else "no output")
        lines.append(f"- **{s.id}** ({label}): {body}")
    lines += ["", "## Verification", "", "| Check | Result | Observed | Expected |",
              "|---|---|---|---|"]  # fmt: skip
    for s in m.steps:
        for r in s.check_results:
            lines.append(
                f"| {s.id}: {r.description} | {r.status} | {_fmt(r.observed)} "
                f"| {_fmt(r.expected)} |"
            )
    for r in m.cross_check_results:
        lines.append(
            f"| cross-check: {r.description} | {r.status} | {_fmt(r.observed)} "
            f"| {_fmt(r.expected)} |"
        )
    if v.get("issues"):
        lines += ["", "Issues:", ""] + [f"- {i}" for i in v["issues"]]
    lines += ["", "## Assumptions", ""] + [f"- {a}" for a in m.assumptions]
    lines += [f"- ({sid}) {a}" for sid, a in _engine_notes(outputs, "assumptions")]
    lines += ["", "## Limitations", ""] + [f"- {a}" for a in m.limitations]
    lines += [f"- ({sid}) {a}" for sid, a in _engine_notes(outputs, "limitations")]
    lines += [f"- ({sid}) {a}" for sid, a in _engine_notes(outputs, "numerical_limitations")]
    lines += outcome_section(m)
    if m.origin == "dynamic":
        p = m.planning
        models = sorted({f"{c['provider']}/{c['model']}" for c in p.get("calls", [])})
        model_line = (
            f"The plan was made by a language model ({', '.join(models)}) acting as the Planning "
            f"agent through the Model Router, in {len(p.get('calls', []))} call(s) "
            f"({len(p.get('rejected_attempts', []))} rejected and returned for repair), and "
            "validated before it ran. The model did not compute any result."
        )
    else:
        model_line = "No language model contributed to this mission."
    lines += [
        "",
        "## Provenance",
        "",
        "Every step ran through the tool service as its owning agent; Guardian's decision, the "
        "exact arguments (by digest) and the full output are in each execution record. "
        f"Mission definition digest: `{m.definition_digest()}`. {model_line}",
        "",
    ]
    return "\n".join(lines)
