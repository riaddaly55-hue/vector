"""Development workflow records (``programming.workflow.v1``), as pure functions.

A workflow takes a patch proposal through: plan -> (approval) -> baseline tests -> branch ->
apply -> tests -> comparison -> commit on the branch -> verification report, and can be
rolled back to the base branch. This module builds the ordered plan and the report text;
``vector.tools.programming_workflow`` performs the steps through Guardian.
"""

from __future__ import annotations

import re
from typing import Any

WORKFLOW_SCHEMA = "programming.workflow.v1"
TERMINAL = ("verified", "improved", "not_fixed", "regressed", "inconclusive", "failed")

VERDICTS: dict[str, str] = {
    "fixed": "verified",
    "unchanged_passing": "verified",
    "improved": "improved",
    "regressed": "regressed",
    "not_fixed": "not_fixed",
    "unchanged": "not_fixed",
    "inconclusive": "inconclusive",
}


def branch_name(issue: str, workflow_id: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", issue.lower()).strip("-")[:40].strip("-") or "change"
    return f"vector/{slug}-{workflow_id[:8]}"


def command_text(spec: dict[str, Any]) -> str:
    base = {
        "pytest": "python -m pytest",
        "unittest": "python -m unittest",
        "npm": "npm test",
        "go": "go test",
    }[spec["runner"]]
    return " ".join([base, *spec.get("args", [])])


def build_plan(
    *,
    patch: dict[str, Any],
    patch_status: str,
    validation: dict[str, Any],
    test_spec: dict[str, Any] | None,
    candidates: list[dict[str, Any]],
    git: dict[str, Any] | None,
    git_error: dict[str, str] | None,
    branch: str,
    change_plan: dict[str, Any] | None,
) -> dict[str, Any]:
    """The ordered plan and the reasons it cannot run yet (``blockers``)."""
    targets = [t["path"] for t in patch["target_files"]]
    blockers: list[str] = []
    if patch_status == "applied":
        blockers.append("the patch is already applied; propose a new patch")
    elif validation.get("status") != "valid":
        blockers.append(f"the patch does not validate ({validation.get('status')})")
    if test_spec is None:
        blockers.append("no test command was detected; give an explicit command")
    if git_error is not None:
        blockers.append(f"git: {git_error['message']}")
    elif git is not None:
        if not git.get("sha"):
            blockers.append("the repository has no commit to branch from")
        if not git.get("branch"):
            blockers.append("HEAD is detached; check out a branch first")
        if not git.get("clean"):
            blockers.append(
                f"{git.get('changed_tracked')} tracked file(s) have uncommitted changes; "
                "commit or stash them first"
            )
    cmd = command_text(test_spec) if test_spec else None
    steps = [
        {
            "step": 1,
            "action": "check the repository (safe configuration, clean tracked files, base "
            "commit unchanged since planning)",
            "base_branch": (git or {}).get("branch"),
            "base_sha": (git or {}).get("sha"),
        },
        {"step": 2, "action": "run the tests on the base commit (baseline)", "command": cmd},
        {"step": 3, "action": "create the work branch from the base commit", "branch": branch},
        {
            "step": 4,
            "action": "apply the patch (re-validated against the sha256 of every target)",
            "patch_id": patch["patch_id"],
            "files": targets,
        },
        {"step": 5, "action": "run the same tests on the patched files", "command": cmd},
        {
            "step": 6,
            "action": "compare: tests fixed, broken, still failing",
            "affected_tests": patch.get("affected_tests", [])[:30],
        },
        {
            "step": 7,
            "action": "commit only the patched files on the work branch (never pushed)",
            "files": targets,
        },
        {"step": 8, "action": "write the verification report"},
        {
            "step": 9,
            "action": "on request: roll back by switching to the base branch (the work "
            "branch is kept for inspection)",
        },
    ]
    return {
        "steps": steps,
        "targets": targets,
        "blockers": blockers,
        "ready": not blockers,
        "test_command": test_spec,
        "test_command_text": cmd,
        "test_candidates": candidates,
        "change_plan": change_plan,
    }


def summary(rec: dict[str, Any]) -> str:
    lines = [f"Workflow {rec['workflow_id']} - {rec['status']}"]
    plan = rec.get("plan", {})
    lines.append(f"Issue: {rec.get('issue', '')}")
    lines.append(f"Patch: {rec.get('patch_id')} -> {', '.join(plan.get('targets', []))}")
    lines.append(f"Test command: {plan.get('test_command_text') or 'none'}")
    if plan.get("blockers"):
        lines.append("Blocked: " + "; ".join(plan["blockers"]))
    git = rec.get("git", {})
    if git.get("branch"):
        lines.append(
            f"Base: {git.get('base_branch')} @ {str(git.get('base_sha'))[:12]}; "
            f"work branch {git['branch']}"
        )
    for label in ("before", "after"):
        run = rec.get("tests", {}).get(label)
        if run:
            c = run["counts"]
            lines.append(
                f"Tests {label}: {run['outcome']} ({c.get('passed', 0)} passed, "
                f"{c.get('failed', 0)} failed, {c.get('errors', 0)} errors) "
                f"[{run['status']}, exit {run.get('exit_code')}]"
            )
    cmp_ = rec.get("comparison")
    if cmp_:
        lines.append(
            f"Comparison: {cmp_['status']}; fixed {len(cmp_['fixed'])}, broken "
            f"{len(cmp_['broken'])}, still failing {len(cmp_['still_failing'])}"
        )
        for t in cmp_["fixed"][:10]:
            lines.append(f"  fixed: {t}")
        for t in cmp_["broken"][:10]:
            lines.append(f"  BROKEN: {t}")
    if git.get("commit"):
        lines.append(f"Commit: {git['commit']} on {git['branch']} (not pushed)")
    if rec.get("rollback"):
        lines.append(
            f"Rolled back to {rec['rollback'].get('branch')} @ "
            f"{str(rec['rollback'].get('sha'))[:12]}"
        )
    if rec.get("error"):
        lines.append(f"Error: {rec['error'].get('code')}: {rec['error'].get('message')}")
    lines.append(rec.get("statement", ""))
    return "\n".join(x for x in lines if x)


STATEMENT = (
    "The tests were executed as a subprocess in the project directory after the user's "
    "approval, with a scrubbed environment, time/output/CPU/memory limits and, where the "
    "kernel allowed it, no network. Passing tests show the tested behaviour only; they do "
    "not prove the program correct."
)
