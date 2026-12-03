"""Pure, deterministic policy evaluation (no I/O besides path resolution).

Rules are evaluated in order; the first rule that returns a verdict wins. Anything
not explicitly allowed falls through to ASK or DENY — never to ALLOW by default.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from vector.guardian.models import (
    CAPABILITIES,
    ActionRequest,
    Actor,
    ActorKind,
    Autonomy,
    Risk,
    Verdict,
)

# Highest risk each autonomy level may perform without asking.
MAX_AUTO_RISK: dict[Autonomy, Risk] = {
    Autonomy.L0: Risk.R0,
    Autonomy.L1: Risk.R1,
    Autonomy.L2: Risk.R2,
    Autonomy.L3: Risk.R3,  # R3 only when sandboxed and untainted (see rules)
}

DEFAULT_AUTONOMY: dict[ActorKind, Autonomy] = {
    ActorKind.USER: Autonomy.L3,
    ActorKind.AGENT: Autonomy.L1,
    ActorKind.SYSTEM: Autonomy.L2,
    ActorKind.EVOLUTION: Autonomy.L0,
}


@dataclass(frozen=True)
class PolicyResult:
    verdict: Verdict
    reason: str
    rule: str
    effective_risk: Risk


def is_within(path: Path, roots: Sequence[Path]) -> bool:
    """True if ``path`` (after resolving symlinks and ``..``) is inside one of ``roots``."""
    try:
        resolved = path.expanduser().resolve(strict=False)
    except (OSError, RuntimeError):
        return False
    return any(resolved == root or resolved.is_relative_to(root) for root in roots)


def evaluate(
    request: ActionRequest,
    actor: Actor,
    autonomy: Autonomy,
    workspace_roots: Sequence[Path],
) -> PolicyResult:
    # 1. Fail closed on unknown capabilities; compute effective risk.
    effective = request.risk
    for cap in request.capabilities:
        spec = CAPABILITIES.get(cap.name)
        if spec is None:
            return PolicyResult(
                Verdict.DENY, f"unknown capability {cap.name!r}", "unknown_capability", effective
            )
        effective = max(effective, spec.min_risk)

    # 2. File-system scope: must be explicit and inside a workspace root.
    for cap in request.capabilities:
        spec = CAPABILITIES[cap.name]
        if spec.scoped_path:
            if not cap.scope:
                return PolicyResult(
                    Verdict.DENY, f"{cap.name} requires a path scope", "missing_scope", effective
                )
            if "\x00" in cap.scope or not is_within(Path(cap.scope), workspace_roots):
                return PolicyResult(
                    Verdict.DENY,
                    f"{cap.name} scope is outside the permitted workspace",
                    "scope_outside_workspace",
                    effective,
                )

    # 3. Evolution engine: proposals only. It can never act beyond read/commit.
    evolution_overreach = effective > Risk.R1 or any(
        CAPABILITIES[c.name].user_only for c in request.capabilities
    )
    if actor.kind is ActorKind.EVOLUTION and evolution_overreach:
        return PolicyResult(
            Verdict.DENY,
            "evolution engine may only read and propose changes",
            "evolution_containment",
            effective,
        )

    # 4. User-only capabilities (secrets, money, system, Guardian itself).
    user_only = [c.name for c in request.capabilities if CAPABILITIES[c.name].user_only]
    if user_only and actor.kind is not ActorKind.USER:
        return PolicyResult(
            Verdict.DENY,
            f"{', '.join(user_only)} can only be exercised by the user",
            "user_only_capability",
            effective,
        )

    # 5. External side effects and irreversible actions always need confirmation.
    if effective >= Risk.R4:
        return PolicyResult(
            Verdict.ASK, f"risk {effective.name} always requires approval", "high_risk", effective
        )

    # 5b. Anything derived from untrusted content (web pages, documents, tool output) that
    #     writes, reaches the network or executes needs the user's approval when an agent or
    #     the system asks for it (R3 is handled by rule 6). Untrusted content never grants
    #     itself an action.
    if request.tainted and actor.kind is not ActorKind.USER and Risk.R1 <= effective < Risk.R3:
        return PolicyResult(
            Verdict.ASK,
            "an action derived from untrusted content requires approval",
            "tainted_action",
            effective,
        )

    # 6. Code execution: auto only in sandbox, at L3, with untainted inputs.
    if effective == Risk.R3:
        if request.tainted:
            return PolicyResult(
                Verdict.ASK,
                "execution derived from untrusted content requires approval",
                "tainted_execution",
                effective,
            )
        if request.sandboxed and autonomy >= Autonomy.L3:
            return PolicyResult(
                Verdict.ALLOW, "sandboxed execution at L3", "sandbox_auto", effective
            )
        return PolicyResult(
            Verdict.ASK,
            "execution requires approval (not sandboxed or autonomy < L3)",
            "execution_requires_approval",
            effective,
        )

    # 7. Autonomy ceiling for R0–R2.
    if effective <= MAX_AUTO_RISK[autonomy]:
        return PolicyResult(
            Verdict.ALLOW,
            f"{effective.name} within autonomy {autonomy.name}",
            "within_autonomy",
            effective,
        )
    return PolicyResult(
        Verdict.ASK,
        f"{effective.name} exceeds autonomy {autonomy.name}",
        "exceeds_autonomy",
        effective,
    )
