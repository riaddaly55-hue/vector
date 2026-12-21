"""The Core's engine port: engine operations the Core selects go through the tool service.

Guardian decides and audits each call exactly as for a direct tool invocation; nothing here
grants or skips an approval. A call that needs approval comes back ``awaiting_approval``.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from pydantic import ValidationError

from vector.core.engines import EngineResult
from vector.core.toolplan import ToolSpec
from vector.tools import ToolError


class ToolEnginePort:
    def __init__(self, tools: Any, guardian: Any, *, enabled: bool, home: Any = None) -> None:
        self.tools = tools
        self.guardian = guardian
        self.enabled = enabled
        self.home = home  # HomeService: the planner sees the registered device ids

    def _devices(self) -> list[Any]:
        if self.home is None:
            return []
        try:
            with self.home.store.read() as repo:
                return list(repo.devices())[:40]
        except Exception:  # the registry is a planning aid; never break planning on it
            return []

    def available(self, tool_id: str) -> bool:
        if not self.enabled:
            return False
        return self.tools.registry.get(tool_id) is not None and bool(
            self.tools.registry.enabled(tool_id)
        )

    def specs(self, tool_ids: Sequence[str]) -> list[ToolSpec]:
        """Plain-data descriptions of registered tools for the model planner's prompt."""
        out = []
        for tid in tool_ids:
            t = self.tools.registry.get(tid)
            if t is None:
                continue
            d = t.definition
            notes = ""
            if tid.startswith("home.") and (devices := self._devices()):
                # a separate field: descriptions are cut to a few hundred characters in the
                # prompt, which once hid every device after the second (live e2e)
                notes = "registered device ids (use exactly): " + "; ".join(
                    f"{x.id} ({x.name})" for x in devices
                )
            out.append(
                ToolSpec(
                    id=d.id,
                    description=d.description,
                    notes=notes,
                    input_schema=d.input_schema,
                    output_schema=d.output_schema,
                    risk=d.risk,
                )
            )
        return out

    def check_arguments(self, tool_id: str, arguments: dict[str, Any]) -> list[str]:
        """Validate arguments against the tool's own input model (nothing runs)."""
        t = self.tools.registry.get(tool_id)
        if t is None:
            return [f"unknown tool {tool_id!r}"]
        try:
            t.input_model.model_validate(arguments)
        except ValidationError as exc:
            return [
                f"{'.'.join(str(p) for p in e['loc']) or 'arguments'}: {e['msg']}"[:300]
                for e in exc.errors()[:12]
            ]
        if tool_id in ("home.command", "home.status") and (devices := self._devices()):
            known = {x.id for x in devices}
            wanted = arguments.get("device_ids") or [arguments.get("device_id")]
            bad = [str(w) for w in wanted if isinstance(w, str) and w not in known]
            if bad:
                return [
                    f"device id {b!r} is not registered; use one of: " + ", ".join(sorted(known))
                    for b in bad
                ][:3]
        return []

    async def run(
        self,
        tool_id: str,
        arguments: dict[str, Any],
        *,
        actor: str,
        conversation_id: str,
        task_id: str,
        derived_from: Sequence[str] = (),
    ) -> EngineResult:
        try:
            # ``derived_from``: the executions this step's arguments came from; the tool service
            # marks the proposal tainted, so Guardian asks (rule tainted_action) where it must.
            # The origin keeps its Core keys: a scope taint (every earlier tool output in the
            # conversation) would make every later network step ask.
            rec = await self.tools.submit(
                tool_id,
                arguments,
                actor=actor,
                origin={"core": task_id, "conversation": conversation_id},
                derived_from=list(derived_from) or None,
            )
        except ToolError as exc:
            return EngineResult("refused", error=exc.to_dict())
        self.guardian.audit.append(
            actor, "core.engine.request", rec.status, {"execution_id": rec.id, "tool": tool_id}
        )
        out = (rec.result or {}).get("output") or {}
        rule = (rec.decision or {}).get("rule") if isinstance(rec.decision, dict) else None
        return EngineResult(
            rec.status, output=out, execution_id=rec.id, error=rec.error or {}, rule=rule
        )

    def execution(self, execution_id: str) -> EngineResult:
        """The current state of one tool execution (a plan step), read only."""
        try:
            rec = self.tools.get_record(execution_id)
        except ToolError as exc:
            return EngineResult("failed", error=exc.to_dict(), execution_id=execution_id)
        out = (rec.result or {}).get("output") or {}
        return EngineResult(rec.status, output=out, execution_id=rec.id, error=rec.error or {})

    async def run_approved(self, execution_id: str, *, by: str) -> EngineResult:
        """Run a held plan step whose approval the owner decided. Guardian checks the grant
        again (single use, bound to the stored arguments); a pending approval stays pending and
        a denied one comes back refused. Nothing here grants anything."""
        try:
            await self.tools.execute_approved(execution_id, by=by)
        except ToolError as exc:
            if exc.code == "approval_pending":
                return EngineResult("awaiting_approval", execution_id=execution_id)
            if exc.code != "invalid_state":  # invalid_state: it already ran (Tasks panel)
                return EngineResult("refused", error=exc.to_dict(), execution_id=execution_id)
        return self.execution(execution_id)

    async def devices(
        self, *, actor: str, conversation_id: str, task_id: str
    ) -> list[dict[str, Any]]:
        """The smart-home device list, read through the tool service (home.list, R0) so the
        lookup is checked and audited like any other call; empty when it does not complete."""
        if not self.available("home.list"):
            return []
        try:
            rec = await self.tools.submit(
                "home.list",
                {},
                actor=actor,
                origin={"core": task_id, "conversation": conversation_id},
            )
        except ToolError:
            return []
        if rec.status != "completed":
            return []
        out = (rec.result or {}).get("output") or {}
        devices = out.get("devices")
        return [d for d in devices if isinstance(d, dict)] if isinstance(devices, list) else []
