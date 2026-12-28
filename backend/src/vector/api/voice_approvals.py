"""The Guardian side of a spoken approval (:mod:`vector.voice.approvals`).

Reads what waits, passes the owner's decision to Guardian exactly as the card in the interface
does, and runs the approved step through the same tool service and plan runner. It decides
nothing: an approval that is gone, used or expired stays that way.
"""

from __future__ import annotations

import asyncio
from typing import Any

from vector.core.orchestrator import toolplan_text
from vector.core.planruns import report_from
from vector.guardian import USER
from vector.guardian.errors import PermissionDenied
from vector.guardian.models import CAPABILITIES, Risk
from vector.tools.models import ToolError
from vector.voice.approvals import StepInfo


class GuardianApprovals:
    def __init__(self, ctx: Any) -> None:
        self.c = ctx

    def step(self, execution_id: str, run_id: str | None) -> StepInfo | None:
        if not self.c.settings.admin_actions_enabled or self.c.tools is None:
            return None
        try:
            rec = self.c.tools.get_record(execution_id)
        except ToolError:
            return None
        approval = self.c.guardian.get_approval(rec.approval_id) if rec.approval_id else None
        if approval is None or approval.status.value != "pending":
            return None
        req = approval.request
        # as Guardian's policy computes it; an unknown capability counts as the highest risk
        risk = max(
            [
                req.risk,
                *(
                    CAPABILITIES[c.name].min_risk if c.name in CAPABILITIES else max(Risk)
                    for c in req.capabilities
                ),
            ]
        )
        return StepInfo(
            approval_id=approval.id,
            execution_id=execution_id,
            run_id=run_id,
            tool=req.tool,
            risk=int(risk),
            outside=req.tainted,
            summary=req.summary,
        )

    def decide(self, step: StepInfo, approve: bool) -> bool:
        if approve:
            # the question may be older than the approval: what is approved is what was asked
            now = self.step(step.execution_id, step.run_id)
            if now is None or now.approval_id != step.approval_id or now.risk != step.risk:
                return False
        try:
            self.c.guardian.resolve(step.approval_id, approve, by=USER)
        except (KeyError, PermissionDenied):
            return False
        return True

    async def run(self, step: StepInfo) -> dict[str, Any]:
        try:
            if step.run_id is not None:
                out = await self.c.core.resume_plan(step.run_id, by="user:owner")
                return self._plan_event(step, out)
            res = await self.c.core.engines.run_approved(step.execution_id, by="user:owner")
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            return {"type": "chat.failed", "error": {"message": str(exc)[:300]}}
        if res.status != "completed":
            return {
                "type": "chat.failed",
                "error": {"message": str((res.error or {}).get("message") or res.status)[:300]},
            }
        text = str(res.output.get("text") or res.output.get("summary") or "")
        return {"type": "chat.complete", "text": text, "execution_id": step.execution_id}

    def _plan_event(self, step: StepInfo, out: dict[str, Any]) -> dict[str, Any]:
        run = self.c.core.planruns.get(step.run_id)
        status = run.status if run is not None else "unknown"
        text = ""
        if run is not None:
            report = report_from(run.data)
            text = toolplan_text(report, report.language)
        base = {
            "run_id": step.run_id,
            "conversation_id": run.conversation_id if run is not None else None,
        }
        if status == "awaiting_approval" and run is not None and out.get("resumed"):
            error = {
                "cause": "awaiting_approval",
                "execution_id": run.paused_execution_id,
                "run_id": step.run_id,
            }
            return {**base, "type": "chat.blocked", "text": "", "error": error}
        if not out.get("resumed") or status == "failed":
            why = str(out.get("reason") or text or status)
            return {**base, "type": "chat.failed", "text": text, "error": {"message": why[:300]}}
        return {**base, "type": "chat.complete", "text": text}
