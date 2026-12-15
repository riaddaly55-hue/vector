"""The Core's engine port: engine operations the Core selects go through the tool service.

Guardian decides and audits each call exactly as for a direct tool invocation; nothing here
grants or skips an approval. A call that needs approval comes back ``awaiting_approval``.
"""

from __future__ import annotations

from typing import Any

from vector.core.engines import EngineResult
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
