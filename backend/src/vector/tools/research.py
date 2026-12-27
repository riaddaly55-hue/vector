"""Deep research as tools (Directive #4, capability 16; ``vector.research``).

* ``research.start`` opens a research for the owner and lets it work in the background (R1). It
  reaches nothing itself: each search and each paper is a tool call of its own by the research
  agent, which Guardian decides, and which waits for the owner where approval is needed.
* ``research.answer`` reads the answer of a research (R0). It quotes papers, so its text is
  untrusted data like theirs. Methods and limits: docs/research.md.
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import Field

from vector.tools.base import Args, Out, Tool, ToolContext, define
from vector.tools.models import Limits, ToolError

READ, RUN = "research.read", "research.run"


class ResearchOut(Out):
    tool: str
    data: dict[str, Any]
    text: str


class StartArgs(Args):
    question: str = Field(min_length=8, max_length=2000, description="one question, in full")
    depth: Literal["overview", "standard", "in_depth"] = Field(
        default="standard", description="up to 3, 8 or 15 sources"
    )


class AnswerArgs(Args):
    research: str = Field(
        default="", max_length=300, description="id or words of the question; empty: the latest"
    )


async def _start(a: StartArgs, ctx: ToolContext) -> ResearchOut:
    # a question that a plan took from retrieved text comes here only after the owner's approval
    approved = ctx.actor == "system:plan" and ctx.tainted
    if not ctx.actor.startswith("user:") and not approved:
        raise ToolError("not_allowed", "only the owner starts a research")
    most = {"overview": 3, "standard": 8, "in_depth": 15}[a.depth]
    project, privacy = ctx.research.asked_in(ctx.origin)
    out = await ctx.research.create(
        a.question, actor="user:owner" if approved else ctx.actor,
        options={"max_sources": most}, background=True,
        project_id=project, privacy=privacy, foreign=ctx.tainted or approved,
    )  # fmt: skip
    rid = out["run"]["research_id"]
    return ResearchOut(
        tool="research.start",
        data={"id": rid, "status": out["run"]["status"], "question": a.question},
        text=f"Research started: {a.question} It looks for open-access papers in the background. "
        "Searches and papers that need your approval are listed in the Research workspace; the "
        "answer with its sources appears there, or ask for the research answer here.",
    )


async def _answer(a: AnswerArgs, ctx: ToolContext) -> ResearchOut:
    data, text = ctx.research.answer(a.research)
    return ResearchOut(tool="research.answer", data=data, text=text)


def _health(ctx: ToolContext) -> tuple[str, list[str]]:
    if ctx.research is None:
        return "unavailable", ["research is disabled in this profile"]
    return "available", []


def _tool(key: str, name: str, text: str, model: type[Args], fn: Any, cap: str) -> Tool:
    writes = cap == RUN

    async def run(a: Any, ctx: ToolContext) -> ResearchOut:
        if ctx.research is None:
            raise ToolError("unavailable", "research is disabled in this profile")
        try:
            return await fn(a, ctx)  # type: ignore[no-any-return]
        except Exception as exc:  # ResearchError: the engine is a layer above the tools
            if code := getattr(exc, "code", None):
                raise ToolError(str(code), str(exc)) from exc
            raise

    return Tool(
        define(
            id=f"research.{key}", name=name, category="web", description=text,
            input_model=model, output_model=ResearchOut, capabilities=(cap,),
            risk=1 if writes else 0, side_effect="local_write" if writes else "none",
            status="implemented", timeout_s=30, version="0.1.0", idempotent=not writes,
            limits=Limits(max_output_bytes=2_000_000),
            documentation="Methods and limits in docs/research.md.",
        ),
        model, ResearchOut, run, lambda _a, _c: [(cap, None)],
        lambda _a, out: ("web" if not writes else "tool", out.tool.replace(".", ":"), None,
                         [out.text] if not writes else []), _health,
    )  # fmt: skip


def research_tools() -> list[Tool]:
    return [
        _tool("start", "Start deep research", "Answer a question from open-access papers: search, "
              "read full texts, compare values and statements across sources, with page "
              "citations and confidence. Works in the background.", StartArgs, _start, RUN),
        _tool("answer", "Research answer", "The answer of a research: reported values with range, "
              "statements, confidence, and the page of each source.", AnswerArgs, _answer, READ),
    ]  # fmt: skip
