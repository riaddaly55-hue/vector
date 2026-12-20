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
    def __init__(self, tools: Any, guardian: Any, *, enabled: bool) -> None:
        self.tools = tools
        self.guardian = guardian
        self.enabled = enabled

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
            out.append(
                ToolSpec(
                    id=d.id,
                    description=d.description,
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
        return []

    async def run(
        self,
        tool_id: str,
        arguments: dict[str, Any],
        *,
        actor: str,
        conversation_id: str,
        task_id: str,
    ) -> EngineResult:
        try:
            rec = await self.tools.submit(
                tool_id,
                arguments,
                actor=actor,
                origin={"core": task_id, "conversation": conversation_id},
            )
        except ToolError as exc:
            return EngineResult("refused", error=exc.to_dict())
        self.guardian.audit.append(
            actor, "core.engine.request", rec.status, {"execution_id": rec.id, "tool": tool_id}
        )
        out = (rec.result or {}).get("output") or {}
        return EngineResult(rec.status, output=out, execution_id=rec.id, error=rec.error or {})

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
