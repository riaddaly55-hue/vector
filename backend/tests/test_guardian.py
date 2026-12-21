from pathlib import Path

import pytest

from vector.api.app import AppContext
from vector.guardian import (
    USER,
    ActionRequest,
    Actor,
    ActorKind,
    ApprovalRequired,
    ApprovalStatus,
    AuditLog,
    Autonomy,
    AutonomyChangeDenied,
    CapabilityRequest,
    Guardian,
    PermissionDenied,
    Risk,
    Verdict,
)
from vector.guardian.policy import evaluate, is_within
from vector.kernel.events import EventBus

AGENT = Actor(ActorKind.AGENT, "research")
EVO = Actor(ActorKind.EVOLUTION, "evolution")


def req(*caps: tuple[str, str | None], risk: Risk = Risk.R0, **kw: object) -> ActionRequest:
    return ActionRequest(
        tool="t",
        capabilities=tuple(CapabilityRequest(name=n, scope=s) for n, s in caps),
        risk=risk,
        **kw,
    )


# ---- pure policy ----------------------------------------------------------


def test_unknown_capability_denied(workspace: Path) -> None:
    r = evaluate(req(("quantum.teleport", None)), AGENT, Autonomy.L3, [workspace])
    assert r.verdict is Verdict.DENY and r.rule == "unknown_capability"


def test_fs_requires_scope_inside_workspace(workspace: Path, tmp_path: Path) -> None:
    assert evaluate(req(("fs.read", None)), AGENT, Autonomy.L1, [workspace]).rule == "missing_scope"
    inside = str(workspace / "notes.txt")
    assert (
        evaluate(req(("fs.read", inside)), AGENT, Autonomy.L1, [workspace]).verdict is Verdict.ALLOW
    )
    for outside in ("/etc/passwd", str(workspace / ".." / ".." / "x"), str(tmp_path)):
        r = evaluate(req(("fs.read", outside)), AGENT, Autonomy.L3, [workspace])
        assert r.verdict is Verdict.DENY and r.rule == "scope_outside_workspace"


def test_symlink_escape_denied(workspace: Path, tmp_path: Path) -> None:
    secret_dir = tmp_path / "secret"
    secret_dir.mkdir()
    (workspace / "link").symlink_to(secret_dir)
    assert not is_within(workspace / "link" / "f.txt", [workspace.resolve()])
    r = evaluate(
        req(("fs.read", str(workspace / "link" / "f.txt"))), AGENT, Autonomy.L3, [workspace]
    )
    assert r.verdict is Verdict.DENY


def test_nul_byte_in_scope_denied(workspace: Path) -> None:
    r = evaluate(req(("fs.read", str(workspace) + "/a\x00b")), AGENT, Autonomy.L3, [workspace])
    assert r.verdict is Verdict.DENY


def test_declared_risk_cannot_be_understated(workspace: Path) -> None:
    r = evaluate(req(("git.push", None), risk=Risk.R0), AGENT, Autonomy.L3, [workspace])
    assert r.effective_risk is Risk.R4 and r.verdict is Verdict.ASK


@pytest.mark.parametrize(
    ("autonomy", "risk_cap", "expected"),
    [
        (Autonomy.L0, ("fs.read", "S"), Verdict.ALLOW),
        (Autonomy.L0, ("fs.write", "S"), Verdict.ASK),
        (Autonomy.L1, ("fs.write", "S"), Verdict.ALLOW),
        (Autonomy.L1, ("net.fetch", None), Verdict.ASK),
        (Autonomy.L2, ("net.fetch", None), Verdict.ALLOW),
        (Autonomy.L3, ("msg.send", None), Verdict.ASK),
        (Autonomy.L3, ("desktop.control", None), Verdict.ASK),
        (Autonomy.L3, ("fs.delete", "S"), Verdict.ASK),
    ],
)
def test_autonomy_ceilings(
    workspace: Path, autonomy: Autonomy, risk_cap: tuple[str, str | None], expected: Verdict
) -> None:
    name, scope = risk_cap
    scope = str(workspace / "f") if scope else None
    assert evaluate(req((name, scope)), AGENT, autonomy, [workspace]).verdict is expected


def test_execution_rules(workspace: Path) -> None:
    exec_req = req(("compute.sandbox", None), sandboxed=True)
    assert evaluate(exec_req, AGENT, Autonomy.L3, [workspace]).verdict is Verdict.ALLOW
    assert evaluate(exec_req, AGENT, Autonomy.L2, [workspace]).verdict is Verdict.ASK
    unsandboxed = req(("proc.exec", None))
    assert evaluate(unsandboxed, AGENT, Autonomy.L3, [workspace]).verdict is Verdict.ASK
    tainted = req(("compute.sandbox", None), sandboxed=True, tainted=True)
    r = evaluate(tainted, AGENT, Autonomy.L3, [workspace])
    assert r.verdict is Verdict.ASK and r.rule == "tainted_execution"


@pytest.mark.parametrize("cap", ["secrets.read", "guardian.modify", "money.spend", "system.config"])
def test_user_only_capabilities(workspace: Path, cap: str) -> None:
    for actor in (AGENT, Actor(ActorKind.SYSTEM, "s")):
        assert evaluate(req((cap, None)), actor, Autonomy.L3, [workspace]).verdict is Verdict.DENY
    # Even the user must confirm R5 actions explicitly.
    assert evaluate(req((cap, None)), USER, Autonomy.L3, [workspace]).verdict is Verdict.ASK


def test_evolution_containment(workspace: Path) -> None:
    assert (
        evaluate(req(("fs.read", str(workspace / "a"))), EVO, Autonomy.L3, [workspace]).verdict
        is Verdict.ALLOW
    )
    for cap in (
        ("net.fetch", None),
        ("proc.exec", None),
        ("guardian.modify", None),
        ("git.push", None),
    ):
        r = evaluate(req(cap), EVO, Autonomy.L3, [workspace])
        assert r.verdict is Verdict.DENY and r.rule == "evolution_containment"


# ---- Guardian service -----------------------------------------------------


def test_execute_allow_runs_and_audits(guardian: Guardian, workspace: Path) -> None:
    out = guardian.execute(AGENT, req(("fs.read", str(workspace / "a"))), lambda: 42)
    assert out == 42
    actions = [r.action for r in guardian.audit.recent()]
    assert "execute:t" in actions and "authorize:t" in actions


def test_execute_deny_never_runs(guardian: Guardian) -> None:
    ran = []
    with pytest.raises(PermissionDenied):
        guardian.execute(AGENT, req(("fs.read", "/etc/passwd")), lambda: ran.append(1))
    assert ran == []


def test_approval_flow_single_use_and_bound(guardian: Guardian, bus: EventBus) -> None:
    events = bus.subscribe("guardian")
    request = req(("net.fetch", None), summary="fetch arxiv")
    with pytest.raises(ApprovalRequired) as exc:
        guardian.execute(AGENT, request, lambda: "x")
    approval_id = exc.value.decision.approval_id  # type: ignore[union-attr]
    assert approval_id and [a.id for a in guardian.pending()] == [approval_id]

    # Not yet approved -> refused.
    with pytest.raises(PermissionDenied):
        guardian.execute(AGENT, request, lambda: "x", approval_id=approval_id)
    # Only the user may approve.
    with pytest.raises(PermissionDenied):
        guardian.resolve(approval_id, True, by=AGENT)
    guardian.resolve(approval_id, True, by=USER)
    # A different request cannot reuse the approval.
    with pytest.raises(PermissionDenied, match="differs"):
        guardian.execute(
            AGENT, req(("net.fetch", None), summary="other"), lambda: "x", approval_id=approval_id
        )
    # A different actor cannot reuse it.
    with pytest.raises(PermissionDenied, match="different actor"):
        guardian.execute(
            Actor(ActorKind.AGENT, "other"), request, lambda: "x", approval_id=approval_id
        )
    assert guardian.execute(AGENT, request, lambda: "ran", approval_id=approval_id) == "ran"
    # Single use.
    with pytest.raises(PermissionDenied, match="used"):
        guardian.execute(AGENT, request, lambda: "x", approval_id=approval_id)
    assert events.queue.qsize() >= 3
    assert guardian.audit.verify().ok


def test_denied_approval_and_double_resolve(guardian: Guardian) -> None:
    d = guardian.authorize(AGENT, req(("net.fetch", None)))
    assert d.approval_id
    guardian.resolve(d.approval_id, False, by=USER)
    with pytest.raises(PermissionDenied):
        guardian.resolve(d.approval_id, True, by=USER)
    with pytest.raises(KeyError):
        guardian.resolve("nope", True, by=USER)


def test_approval_expiry(audit: AuditLog, bus: EventBus, workspace: Path) -> None:
    now = [1000.0]
    g = Guardian(audit, bus, [workspace], approval_ttl_seconds=60, clock=lambda: now[0])
    d = g.authorize(AGENT, req(("net.fetch", None)))
    now[0] += 61
    assert g.pending() == []
    assert g.get_approval(d.approval_id or "").status is ApprovalStatus.EXPIRED  # type: ignore[union-attr]
    with pytest.raises(PermissionDenied):
        g.resolve(d.approval_id or "", True, by=USER)


def test_operation_error_is_audited(guardian: Guardian, workspace: Path) -> None:
    def fail() -> None:
        raise ValueError("boom")

    with pytest.raises(ValueError):
        guardian.execute(AGENT, req(("fs.read", str(workspace / "a"))), fail)
    assert guardian.audit.recent(1)[0].outcome == "error"


def test_autonomy_only_changed_by_user(guardian: Guardian) -> None:
    assert guardian.autonomy_of(AGENT) is Autonomy.L1
    with pytest.raises(AutonomyChangeDenied):
        guardian.set_autonomy(AGENT, Autonomy.L3, by=AGENT)
    with pytest.raises(AutonomyChangeDenied):
        guardian.set_autonomy(EVO, Autonomy.L1, by=USER)
    guardian.set_autonomy(AGENT, Autonomy.L2, by=USER)
    assert guardian.autonomy_of(AGENT) is Autonomy.L2
    assert guardian.authorize(AGENT, req(("net.fetch", None))).verdict is Verdict.ALLOW


# ---- audit log ------------------------------------------------------------


def test_audit_chain_and_redaction(audit: AuditLog) -> None:
    for i in range(5):
        audit.append("agent:a", "act", "ok", {"i": i, "api_key": "sk-ant-api03-SECRETSECRETSECRET"})
    assert audit.verify().ok and audit.verify().records == 5
    rec = audit.recent(1)[0]
    assert "SECRET" not in str(rec.payload)
    assert rec.prev_hash == audit.recent(2)[1].hash


def test_audit_is_append_only(audit: AuditLog) -> None:
    import sqlite3

    audit.append("a", "b", "ok")
    with pytest.raises(sqlite3.DatabaseError, match="append-only"):
        audit._conn.execute("UPDATE audit_event SET outcome='x'")
    with pytest.raises(sqlite3.DatabaseError, match="append-only"):
        audit._conn.execute("DELETE FROM audit_event")


def test_audit_tamper_detected(audit: AuditLog) -> None:
    for i in range(3):
        audit.append("a", "act", "ok", {"i": i})
    # An attacker with raw file access drops the trigger and edits history.
    audit._conn.executescript(
        "DROP TRIGGER audit_no_update; UPDATE audit_event SET outcome='deny' WHERE seq=2;"
    )
    v = audit.verify()
    assert not v.ok and v.first_invalid_seq == 2 and "hash" in v.detail


def test_audit_deletion_detected(audit: AuditLog) -> None:
    for i in range(3):
        audit.append("a", "act", "ok", {"i": i})
    audit._conn.executescript("DROP TRIGGER audit_no_delete; DELETE FROM audit_event WHERE seq=2;")
    v = audit.verify()
    assert not v.ok and v.first_invalid_seq == 3


# ---- owner standing grants (Directive #2 owner decision) -----------------------


def _search(**kw: object) -> ActionRequest:
    return ActionRequest(
        tool="web.search_scholarly",
        capabilities=(CapabilityRequest(name="net.fetch", scope="api.openalex.org"),),
        risk=Risk.R2,
        **kw,
    )


def test_a_standing_grant_lets_only_that_agent_run_only_that_tool(guardian: Guardian) -> None:
    assert guardian.authorize(AGENT, _search()).verdict is Verdict.ASK  # L1 vs R2: asks
    guardian.grant_tool(AGENT, "web.search_scholarly", Risk.R2, by=USER, reason="owner")
    d = guardian.authorize(AGENT, _search())
    assert d.verdict is Verdict.ALLOW and d.rule == "standing_grant" and d.approval_id is None
    # audited per use under its own rule
    rec = next(r for r in guardian.audit.recent(10) if r.action == "authorize:web.search_scholarly")
    assert rec.outcome == "allow" and rec.payload["rule"] == "standing_grant"
    # another agent, another tool, or tainted input still ask
    other = Actor(ActorKind.AGENT, "mathematics")
    assert guardian.authorize(other, _search()).verdict is Verdict.ASK
    fetch = ActionRequest(
        tool="web.fetch",
        capabilities=(CapabilityRequest(name="net.fetch", scope="example.org"),),
        risk=Risk.R2,
    )
    assert guardian.authorize(AGENT, fetch).verdict is Verdict.ASK
    assert guardian.authorize(AGENT, _search(tainted=True)).rule == "tainted_action"
    assert [g["tool"] for g in guardian.standing_grants()] == ["web.search_scholarly"]


def test_only_the_owner_grants_and_never_above_r2(guardian: Guardian) -> None:
    with pytest.raises(AutonomyChangeDenied):
        guardian.grant_tool(AGENT, "web.search_scholarly", Risk.R2, by=AGENT, reason="self")
    with pytest.raises(AutonomyChangeDenied):
        guardian.grant_tool(AGENT, "code.run", Risk.R3, by=USER, reason="too much")
    with pytest.raises(AutonomyChangeDenied):
        guardian.grant_tool(USER, "web.search_scholarly", Risk.R2, by=USER, reason="not an agent")
    assert guardian.standing_grants() == []


def test_the_wired_grant_matches_the_tool_service_request_and_its_one_host(
    ctx: AppContext,
) -> None:
    # security audit (D2): the grant was keyed by the bare id while the tool service asks for
    # "tool:<id>@<version>", so it never applied; this goes through the request the service
    # really builds, on the context the app really wires
    from vector.persistence.models import ToolExecutionRecord

    research = Actor(ActorKind.AGENT, "research")

    def request(tool_id: str, scope: str, *, tainted: bool = False) -> ActionRequest:
        rec = ToolExecutionRecord.model_construct(
            id="e1",
            tool_id=tool_id,
            tool_version="0.1.0",
            capabilities=[{"name": "net.fetch", "scope": scope}],
            risk=int(Risk.R2),
            args_digest="d",
            tainted=tainted,
        )
        return ctx.tools._request(rec)

    req = request("web.search_scholarly", "api.openalex.org")
    assert req.tool == "tool:web.search_scholarly@0.1.0"
    d = ctx.guardian.authorize(research, req)
    assert d.verdict is Verdict.ALLOW and d.rule == "standing_grant"
    # another host (arXiv), a look-alike tool id, tainted input, or another agent still ask
    assert (
        ctx.guardian.authorize(
            research, request("web.search_scholarly", "export.arxiv.org")
        ).verdict
        is Verdict.ASK
    )
    assert (
        ctx.guardian.authorize(
            research, request("web.search_scholarly_x", "api.openalex.org")
        ).verdict
        is Verdict.ASK
    )
    tainted = ctx.guardian.authorize(
        research, request("web.search_scholarly", "api.openalex.org", tainted=True)
    )
    assert tainted.verdict is Verdict.ASK and tainted.rule == "tainted_action"
    other = Actor(ActorKind.AGENT, "mathematics")
    assert ctx.guardian.authorize(other, req).verdict is Verdict.ASK
    assert ctx.guardian.standing_grants() == [
        {
            "actor": "agent:research",
            "tool": "web.search_scholarly",
            "max_risk": "R2",
            "scopes": ["api.openalex.org"],
        }
    ]


def test_a_refused_grant_attempt_is_audited(guardian: Guardian) -> None:
    with pytest.raises(AutonomyChangeDenied):
        guardian.grant_tool(AGENT, "code.run", Risk.R3, by=USER, reason="too much")
    with pytest.raises(AutonomyChangeDenied):
        guardian.grant_tool(AGENT, "tool:web.search_scholarly@0.1.0", Risk.R2, by=USER, reason="x")
    denied = [r for r in guardian.audit.recent(10) if r.action == "grant.tool"]
    assert len(denied) == 2 and all(r.outcome == "denied" for r in denied)
