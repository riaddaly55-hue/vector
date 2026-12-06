"""How rule agents use tools in V0: they *propose* structured tool calls and *read* delivered
results as untrusted evidence. They never execute anything; the Coordinator submits each
proposal to the tool service, where Guardian decides.

Deterministic proposal rules (only tools offered in the assignment context and available):
* a URL in the objective -> ``web.read`` (agents that may read the web);
* research with no URL -> ``web.search`` with the objective as the query;
* a workspace document path (.pdf/.docx/.csv/.md/.txt) -> ``document.extract``;
* another workspace text path -> ``file.read``;
* a computation request the rule-based reader recognises (English or Arabic: solve,
  differentiate, integrate, limit, simplify, convert units, descriptive statistics...) ->
  the matching ``math.*`` / ``science.*`` tool with structured arguments. The expression is
  data in the proposal; the tool parses and validates it, and Guardian decides the call;
* an engineering request for a built-in template (mass-spring-damper, lumped thermal, axial
  member, energy use; English or Arabic) -> ``engineering.analyze`` with a structured
  specification. Missing inputs are left missing (the analysis reports them);
* a programming request (EN/AR rules: a traceback or error line, a defect report, a
  structure, quality or verification question) -> ``programming.diagnose``,
  ``programming.inspect_project``, ``programming.analyze_code`` or ``programming.verify``.
  These read the workspace statically; no proposal ever writes or applies a patch;
* a discovery request (EN/AR: hypotheses, knowledge gaps, open questions, competing
  explanations...) -> ``discovery.start`` with a drafted specification that holds the
  objective (and the question) only: facts, evidence and assumptions are never inferred from
  the wording. The project's hypotheses are proposals, never findings;
* a concept request to the engineering agent (EN/AR: invent, a device that, design a
  machine...) -> ``concepts.create`` with the objective as the idea text: the intake keeps
  stated and inferred elements apart and invents no values.

A computation result comes back as a ``computed`` finding that states the verification
status of its record; it is never presented as more verified than that.
"""

from __future__ import annotations

import re
from typing import Any

from vector.agents.protocol import AgentResult, Assignment, Evidence, Finding, Proposal
from vector.concepts.intake import is_concept_request
from vector.discovery import NOT_A_DISCOVERY
from vector.discovery.causal import CAUSAL_WORDS
from vector.discovery.critic import CERTAINTY, NOVELTY
from vector.discovery.understand import draft_spec, is_discovery_request
from vector.engineering import FEASIBILITY
from vector.engineering.understand import interpret as interpret_engineering
from vector.programming import NOT_EXECUTED
from vector.programming.understand import interpret as interpret_programming
from vector.scientific.understand import interpret
from vector.simulation.understand import interpret as interpret_simulation

_URL = re.compile(r"https?://[^\s<>\"')\]]+")
_HEDGED = re.compile(
    r"(?i)[?؟]\s*$|\b(whether|if|test|investigate|hypothes\w*|could|might|may|suppose)\b"
    r"|هل|اختبر|افترض|فرضي|ربما"
)
_REL_PATH = re.compile(
    r"(?<![\w/:.])((?:[\w-]+/)*[\w.-]+\.(?:pdf|docx|csv|md|markdown|txt|py|ts|tsx|js|json|"
    r"yaml|yml|toml|sql|rs|go|java))\b"
)
_DOCS = (".pdf", ".docx", ".csv", ".md", ".markdown", ".txt")
MAX_PROPOSALS = 3


def offered(a: Assignment) -> dict[str, dict[str, Any]]:
    return {str(t["tool_id"]): t for t in a.context.tools if t.get("available")}


def propose_tools(a: Assignment) -> list[Proposal]:
    if a.inputs.get("tool_results"):
        return []  # results already delivered: no new round of proposals
    tools = offered(a)
    out: list[Proposal] = []
    urls = list(dict.fromkeys(u.rstrip(".,;") for u in _URL.findall(a.objective)))
    for url in urls:
        if "web.read" in tools:
            out.append(
                Proposal(
                    description=f"Read the source {url}",
                    tool_id="web.read",
                    arguments={"url": url},
                    requires_permission="net.fetch",
                )
            )
    if not urls and a.agent_id == "research" and "web.search" in tools:
        out.append(
            Proposal(
                description="Search the web for sources on the objective",
                tool_id="web.search",
                arguments={"query": a.objective[:300]},
                requires_permission="net.fetch",
            )
        )
    if "discovery.start" in tools and is_discovery_request(a.objective):
        out.append(
            Proposal(
                description="Start a discovery project (knowledge map, gaps, competing "
                "hypotheses, investigation plans) from the objective; hypotheses are "
                "proposals, not findings",
                tool_id="discovery.start",
                arguments={"spec": draft_spec(a.objective)},
                requires_permission="discovery.analysis",
            )
        )
    if (
        a.agent_id == "engineering"
        and "concepts.create" in tools
        and is_concept_request(a.objective)
    ):
        out.append(
            Proposal(
                description="Structure the idea as a concept investigation (requirements, "
                "unknowns, principles, candidate architectures); an investigation, not an "
                "invention",
                tool_id="concepts.create",
                arguments={"text": a.objective[:20_000]},
                requires_permission="concepts.analysis",
            )
        )
    if "discovery.critique" in tools:
        claims = [
            x.strip()
            for x in re.split(r"(?<=[.!؟?])\s+", a.objective)
            if x.strip() and not _HEDGED.search(x)
        ]
        flagged = [
            x for x in claims if CAUSAL_WORDS.search(x) or CERTAINTY.search(x) or NOVELTY.search(x)
        ]
        if flagged:
            out.append(
                Proposal(
                    description="Critique the objective's assertions with the discovery critic "
                    "rules (causal wording, certainty, novelty); nothing is executed or stored "
                    "beyond the tool record",
                    tool_id="discovery.critique",
                    arguments={"claim": " ".join(flagged)[:4000], "mode": "rules"},
                    requires_permission="discovery.analysis",
                )
            )
    if any(t.startswith("programming.") for t in tools):
        for p in interpret_programming(a.objective):
            if p.tool_id in tools:
                out.append(
                    Proposal(
                        description=f"Static {p.tool_id.split('.', 1)[1].replace('_', ' ')} "
                        f"({p.rule}, read from the objective in "
                        f"{'Arabic' if p.language == 'ar' else 'English'}); nothing is executed",
                        tool_id=p.tool_id,
                        arguments=p.arguments,
                        requires_permission="programming.analysis",
                    )
                )
    eng = interpret_engineering(a.objective) if "engineering.analyze" in tools else None
    if eng is not None:
        out.append(
            Proposal(
                description=f"Analyse with engineering.analyze ({eng.rule}, read from the "
                f"objective in {'Arabic' if eng.language == 'ar' else 'English'})"
                + (f"; {'; '.join(eng.notes)[:200]}" if eng.notes else ""),
                tool_id="engineering.analyze",
                arguments=eng.arguments,
                requires_permission="engineering.analysis",
            )
        )
    elif any(t.startswith(("math.", "science.")) for t in tools):
        found = (
            interpret_simulation(a.objective) if "science.simulate_ode" in tools else None
        ) or interpret(a.objective)
        if found is not None and found.tool_id in tools:
            out.append(
                Proposal(
                    description=f"Compute with {found.tool_id} ({found.rule}, read from the "
                    f"objective in {'Arabic' if found.language == 'ar' else 'English'})",
                    tool_id=found.tool_id,
                    arguments=found.arguments,
                    requires_permission="compute.structured",
                )
            )
    text = _URL.sub(" ", a.objective)
    for path in dict.fromkeys(_REL_PATH.findall(text)):
        if path.lower().endswith(_DOCS) and "document.extract" in tools:
            out.append(
                Proposal(
                    description=f"Extract the document {path}",
                    tool_id="document.extract",
                    arguments={"path": path},
                    requires_permission="fs.read",
                )
            )
        elif "file.read" in tools:
            out.append(
                Proposal(
                    description=f"Read the file {path}",
                    tool_id="file.read",
                    arguments={"path": path},
                    requires_permission="fs.read",
                )
            )
    return out[:MAX_PROPOSALS]


def with_tools(result: AgentResult, a: Assignment) -> AgentResult:
    """Adds tool proposals and the findings from delivered (untrusted) tool results."""
    if result.status not in ("completed", "partial"):
        return result
    findings = list(result.findings)
    outputs = {k: list(v) for k, v in result.outputs.items()}
    target = a.required_outputs[0]
    if "evidence" in a.required_outputs:
        target = "evidence"
    uncertainties = list(result.uncertainties)
    for t in a.inputs.get("tool_results", []):
        fid = f"F{len(findings) + 1}"
        if len(findings) >= 999:
            break
        excerpt = str(t.get("excerpt", ""))[:600]
        status = t.get("status")
        computed = status == "completed" and "verification_status" in t
        sim = t.get("simulation") or {}
        eng = t.get("engineering") or {}
        prog = t.get("programming") or {}
        disc = t.get("discovery") or {}
        conc = t.get("concept") or {}
        if status == "completed" and conc:
            computed = True
            statement = (
                f"Concept project {conc.get('concept_id')} with {t.get('tool_id')} (state "
                f"{conc.get('status')}; classification {conc.get('classification')}; "
                "verification: not_a_demonstration): " + excerpt
            )
        elif status == "completed" and disc:
            computed = True
            statement = (
                f"Discovery project {disc.get('discovery_id')} with {t.get('tool_id')} "
                + (
                    f"(hypothesis {disc.get('hypothesis')}, status {disc.get('status')}; "
                    if disc.get("hypothesis")
                    else "("
                )
                + "hypotheses are proposals, gaps are local to the project; "
                "verification: not_a_finding): " + excerpt
            )
        elif status == "completed" and prog:
            computed = True
            statement = (
                f"Programming analysis {prog.get('record_id')} with {t.get('tool_id')} "
                f"(status {prog.get('status')}; static only, not executed or reproduced; "
                f"verification: static_only): {excerpt}"
            )
        elif status == "completed" and eng:
            computed = True
            sel = eng.get("selection") or {}
            statement = (
                f"Engineering analysis {eng.get('analysis_id')} with {t.get('tool_id')} "
                f"(status {eng.get('status')}; {str(eng.get('overall')).replace('_', ' ')}; "
                f"selection {sel.get('status')}"
                + (f" {sel.get('candidate')}" if sel.get("candidate") else "")
                + f"; verification: {eng.get('verification_status')}): {excerpt}"
            )
        elif computed and sim:
            statement = (
                f"Simulated with {t.get('tool_id')} (simulation {sim.get('simulation_id')}, "
                f"specification {str(sim.get('specification_digest'))[:16]}; "
                f"verification: {t.get('verification_status')}): {excerpt}"
            )
        elif computed:
            statement = (
                f"Computed with {t.get('tool_id')} (computation {t.get('computation_id')}; "
                f"verification: {t.get('verification_status')}): {excerpt}"
            )
        elif status == "completed":
            statement = (
                f"Retrieved with {t.get('tool_id')} from {t.get('ref')} at "
                f"{t.get('retrieved_at')} (untrusted, unverified): {excerpt}"
            )
        else:
            statement = (
                f"Tool {t.get('tool_id')} did not return content ({status}: "
                f"{(t.get('error') or {}).get('code')})."
            )
        findings.append(
            Finding(
                id=fid,
                kind="observation",
                statement=statement[:2000],
                epistemic="computed"
                if computed
                else "external_untrusted"
                if status == "completed"
                else "rule_derived",
                evidence=(
                    Evidence(
                        source_kind="tool", ref=str(t.get("execution_id")), quote=excerpt[:200]
                    ),
                ),
            )
        )
        if status == "completed":
            outputs.setdefault(target, []).append(fid)
        if status == "completed" and conc:
            uncertainties.append(f"concept project {conc.get('concept_id')}: {conc.get('note')}")
        elif status == "completed" and disc:
            uncertainties.append(
                f"discovery project {disc.get('discovery_id')}: " + NOT_A_DISCOVERY
            )
        elif status == "completed" and prog:
            uncertainties.append(f"programming record {prog.get('record_id')}: {NOT_EXECUTED}")
        elif status == "completed" and eng:
            uncertainties.append(
                f"engineering analysis {eng.get('analysis_id')}: {FEASIBILITY}"
                + (
                    f" Missing inputs: {', '.join(map(str, eng['missing']))[:300]}."
                    if eng.get("missing")
                    else ""
                )
            )
        elif computed and sim:
            uncertainties.append(
                f"simulation {sim.get('simulation_id')} is "
                f"{str(t.get('verification_status')).replace('_', ' ')}; a simulation cannot "
                "establish that its equations, parameters or initial conditions represent reality"
                + (
                    f"; warnings: {'; '.join(map(str, sim['warnings']))[:300]}"
                    if sim.get("warnings")
                    else ""
                )
            )
        elif computed and t.get("verification_status") != "symbolically_verified":
            uncertainties.append(
                f"computation {t.get('computation_id')} is "
                f"{str(t.get('verification_status')).replace('_', ' ')}"
                + (
                    ": no verification procedure confirmed it"
                    if t.get("verification_status") in ("computed", "not_verified")
                    else ""
                )
            )
        flags = t.get("suspicious_instructions") or []
        if flags:
            uncertainties.append(
                f"tool content contains instruction-like text that was "
                f"ignored: {', '.join(flags)[:300]}"
            )
    proposals = [*result.proposals, *propose_tools(a)]
    return result.model_copy(
        update={
            "findings": tuple(findings),
            "outputs": {k: tuple(v) for k, v in outputs.items()},
            "proposals": tuple(proposals),
            "uncertainties": tuple(uncertainties),
        }
    )
