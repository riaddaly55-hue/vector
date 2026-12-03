"""How rule agents use tools in V0: they *propose* structured tool calls and *read* delivered
results as untrusted evidence. They never execute anything; the Coordinator submits each
proposal to the tool service, where Guardian decides.

Deterministic proposal rules (only tools offered in the assignment context and available):
* a URL in the objective -> ``web.read`` (agents that may read the web);
* research with no URL -> ``web.search`` with the objective as the query;
* a workspace document path (.pdf/.docx/.csv/.md/.txt) -> ``document.extract``;
* another workspace text path -> ``file.read``.
"""

from __future__ import annotations

import re
from typing import Any

from vector.agents.protocol import AgentResult, Assignment, Evidence, Finding, Proposal

_URL = re.compile(r"https?://[^\s<>\"')\]]+")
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
        statement = (
            f"Retrieved with {t.get('tool_id')} from {t.get('ref')} at {t.get('retrieved_at')} "
            f"(untrusted, unverified): {excerpt}"
            if status == "completed"
            else f"Tool {t.get('tool_id')} did not return content ({status}: "
            f"{(t.get('error') or {}).get('code')})."
        )
        findings.append(
            Finding(
                id=fid,
                kind="observation",
                statement=statement[:2000],
                epistemic="external_untrusted" if status == "completed" else "rule_derived",
                evidence=(
                    Evidence(
                        source_kind="tool", ref=str(t.get("execution_id")), quote=excerpt[:200]
                    ),
                ),
            )
        )
        if status == "completed":
            outputs.setdefault(target, []).append(fid)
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
