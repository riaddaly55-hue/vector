"""Markdown and short-text renderings of programming records (bounded)."""

from __future__ import annotations

from typing import Any

from vector.programming import NOT_EXECUTED, NOT_REPRODUCED
from vector.programming.workflow import summary as workflow_summary

MAX = 60_000


def _loc(d: dict[str, Any] | None) -> str:
    if not d:
        return ""
    return f"{d.get('path')}" + (f":{d['line']}" if d.get("line") else "")


def text(kind: str, rec: dict[str, Any]) -> str:
    if kind == "project":
        s = rec["summary"]
        return (
            f"Project {s['root']}: {s['files']} files ({s['parse_levels']}), {s['components']} "
            "components, "
            f"{s['internal_edges']} internal dependencies, {s['external_dependencies']} "
            "external packages, "
            f"{s['entry_points']} entry points, {s['routes']} routes, {s['tests']} tests in "
            f"{s['test_files']} "
            f"files; issues {s['issues']}. {NOT_EXECUTED}"
        )[:3000]
    if kind == "analysis":
        return (
            f"Analysis of {', '.join(rec['scope'])}: {rec['files']} files, {rec['lines']} "
            "lines; issues "
            f"{rec['issue_counts']['severity']}; {len(rec['refactoring'])} refactoring "
            "recommendation(s). "
            f"{NOT_EXECUTED}"
        )[:3000]
    if kind == "diagnosis":
        hs = rec["hypotheses"]
        top = hs[0] if hs else None
        return (
            f"Diagnosis of {rec['report']['error_type'] or rec['report']['kind']}: {len(hs)} "
            "hypothesis(es)"
            + (f"; top {top['id']} [{top['status']}]: {top['statement']}" if top else "")
            + f". {NOT_REPRODUCED}"
        )[:3000]
    if kind == "patch":
        return (
            f"Patch {rec['patch_id']} ({rec['status']}): {len(rec['changes'])} change(s) to "
            f"{', '.join(t['path'] for t in rec['target_files'])}; "
            f"+{rec['lines']['added']}/-{rec['lines']['removed']}"
            f" lines; syntax {'ok' if rec['validation']['syntax_ok'] else 'FAILED'}. Not applied."
        )[:3000]
    if kind == "test_run":
        c = rec["result"]["counts"]
        return (
            f"Tests executed ({rec['command_text']}): {rec['result']['outcome']}; "
            f"{c['passed']} passed, {c['failed']} failed, {c['errors']} errors, "
            f"{c['skipped']} skipped; run {rec['execution']['status']}, exit "
            f"{rec['execution']['exit_code']}, network {rec['network']}. {rec['statement']}"
        )[:3000]
    if kind == "workflow":
        return workflow_summary({**rec, "status": rec.get("status", "")})[:3000]
    if kind == "git_commit":
        return (
            f"Commit {rec['commit']} on {rec['branch']}: {', '.join(rec['files'])} (not pushed)."
        )[:3000]
    if kind == "verification":
        return (
            f"Verification {rec['status']}: "
            + "; ".join(f"{c['check']} {c['status']}" for c in rec["checks"])
            + f". {NOT_EXECUTED}"
        )[:3000]
    return ""


def markdown(kind: str, rec: dict[str, Any]) -> str:
    out: list[str] = []
    if kind == "project":
        s = rec["summary"]
        out += [
            f"# Project structure: {s['root']}",
            "",
            f"> {NOT_EXECUTED}",
            "",
            "## Overview",
            "",
            *[f"- **{k.replace('_', ' ')}**: {v}" for k, v in s.items()],
            "",
            "## Entry points",
            "",
            *[
                f"- {e['name']} ({e['kind']}) {_loc(e.get('loc'))}"
                for e in rec["entry_points"][:30]
            ],
            "",
            "## API routes",
            "",
            *[
                f"- `{r['method']} {r['path']}` -> {r['handler']} ({_loc(r['loc'])})"
                for r in rec["routes"][:50]
            ],
            "",
            "## Components",
            "",
            "| component | files | depends on |",
            "|---|---|---|",
            *[
                f"| {c['id']} | {c['files']} | {', '.join(sorted(c['depends_on'])[:5])} |"
                for c in rec["components"][:80]
            ],
            "",
            "## Important modules (most imported)",
            "",
            *[f"- {m['path']} (imported by {m['imported_by']})" for m in rec["important_modules"]],
            "",
            "## External dependencies",
            "",
            *[f"- {d['name']} ({d['ecosystem']}): {d['status']}" for d in rec["dependencies"][:80]],
            "",
            "## Execution flows (static)",
            "",
        ]
        for fl in rec["flows"][:12]:
            out.append(
                f"- **{fl['start']}** ({fl['kind']}): "
                + " -> ".join((st.get("symbol") or st["path"]) for st in fl["steps"][:8])
            )
        out += ["", "## Limitations", "", *[f"- {x}" for x in rec["limitations"]]]
    elif kind == "analysis":
        out += [
            f"# Code analysis: {', '.join(rec['scope'])}",
            "",
            f"> {NOT_EXECUTED}",
            "",
            f"- files: {rec['files']}, lines: {rec['lines']}",
            f"- issues: {rec['issue_counts']}",
            "",
            "## Findings",
            "",
            "| rule | severity | location | message |",
            "|---|---|---|---|",
            *[
                f"| {i['rule']} | {i['severity']} | {_loc(i['loc'])} | {i['message'][:120]} |"
                for i in rec["issues"][:150]
                if not i.get("suppressed")
            ],
            "",
            "## Refactoring recommendations (not applied)",
            "",
            *[
                f"- **{r['rule']}** {_loc(r['loc'])} {r['symbol'] or ''}: {r['finding']} - "
                f"{r['suggestion']} "
                f"(risk: {r['risk']})"
                for r in rec["refactoring"][:80]
            ],
        ]
    elif kind == "diagnosis":
        r = rec["report"]
        out += [
            f"# Diagnosis: {r['error_type'] or r['kind']}",
            "",
            f"> {NOT_REPRODUCED}",
            "",
            f"- report kind: {r['kind']}",
            f"- message: {r['message']}",
            "",
            "## Frames",
            "",
            *[
                f"- {f['file']}:{f['line']} {f['function'] or ''} -> {f['status']}"
                + (f" ({f['path']})" if f["path"] else "")
                for f in r["frames"][:30]
            ],
            "",
            "## Stages",
            "",
            *[f"{s['stage']}. **{s['name']}**: {s['result']}" for s in rec["stages"]],
            "",
            "## Hypotheses (ranked)",
            "",
        ]
        for h in rec["hypotheses"]:
            out += [
                f"### {h['id']} [{h['status']}] {h['statement']}",
                "",
                *[
                    f"- {'+' if e['supports'] else '-'} {e['kind']}: {e['detail']}"
                    + (f" ({_loc(e.get('loc'))})" if e.get("loc") else "")
                    for e in h["evidence"]
                ],
            ]
            if h.get("proposed_fix"):
                out.append(
                    f"- proposed correction: {h['proposed_fix']['description']}"
                    + (
                        " (mechanical edit available)"
                        if h["proposed_fix"].get("mechanical")
                        else ""
                    )
                )
            if h.get("explanation"):
                out.append(f"- why: {h['explanation']}")
            out.append("")
        out += [
            "## Tests that should verify the correction",
            "",
            *[f"- {t}" for t in rec["verification_tests"]],
        ]
    elif kind == "patch":
        out += [
            f"# Patch proposal {rec['patch_id']} ({rec['status']})",
            "",
            "> A proposal: no file has been changed.",
            "",
            f"- issue: {rec['issue']}",
            f"- expected behaviour: {rec['expected_behavior']}",
            "",
            "## Targets",
            "",
            *[
                f"- {t['path']}: original sha256 {t['original_sha256'] or '(new file)'}"
                for t in rec["target_files"]
            ],
            "",
            "## Changes",
            "",
            *[
                f"- {c['change_id']} {c['path']}:{c['line']} ({c['kind']}): {c['reason']}"
                for c in rec["changes"]
            ],
            "",
            "## Potential regressions",
            "",
            *[f"- {x}" for x in rec["potential_regressions"]],
            "",
            "## Verification plan",
            "",
            *[f"- {x}" for x in rec["verification_plan"]],
            "",
            "## Diff",
            "",
            "```diff",
            rec["diff"][:30_000],
            "```",
        ]
    elif kind in ("test_run", "workflow", "git_commit"):
        title = {"test_run": "Test run", "workflow": "Development workflow", "git_commit": "Commit"}
        out += [f"# {title[kind]}", "", "```text", text(kind, rec), "```"]
        if kind == "test_run":
            out += ["", "## Failures", ""]
            out += [
                f"- {f['id']} at {f.get('path')}:{f.get('line')}: {f.get('error_type')} "
                f"{f.get('message', '')}"
                for f in rec["result"]["failures"]
            ] or ["- none"]
            out += ["", "## Output (tail)", "", "```text", rec["output"][-20_000:], "```"]
        if kind == "workflow" and rec.get("comparison"):
            cmp_ = rec["comparison"]
            out += ["", "## Comparison", "", f"- basis: {cmp_['basis']}"]
            for key in ("fixed", "broken", "still_failing", "new_failing"):
                out.append(f"- {key.replace('_', ' ')}: {', '.join(cmp_[key]) or 'none'}")
    elif kind == "verification":
        out += [
            f"# Verification: {rec['status']}",
            "",
            f"> {NOT_EXECUTED}",
            "",
            "| check | status | detail |",
            "|---|---|---|",
            *[f"| {c['check']} | {c['status']} | {c['detail'][:200]} |" for c in rec["checks"]],
        ]
    return "\n".join(out)[:MAX]
