"""Reasoning Engine v0: Core -> ReasoningEngine -> ModelRouter -> ModelClient -> adapter.

The engine never imports a provider adapter and never executes anything. It reaches a model
only through ``ModelRouter.stream`` (so routing policy, privacy, budgets and Guardian
authorisation all apply) and returns structured, rule-checked records. Router and provider
errors propagate unchanged so the Core reports them with its usual causes.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Sequence
from dataclasses import dataclass, field

from vector.providers.types import ChatMessage, GenerationResult, TextDelta
from vector.reasoning.analysis import (
    INSTRUCTIONS,
    ModelAnalysis,
    assemble,
    build_prompt,
    not_run,
    parse,
    references,
    repair_prompt,
)
from vector.reasoning.schemas import (
    ModelUse,
    ProblemRepresentation,
    ReasoningResult,
    StageRecord,
)
from vector.reasoning.strategies import BaseStrategy, applied_strategies, select_strategy
from vector.reasoning.structure import ProblemInput, structural_complexity, structure
from vector.reasoning.text import template_language
from vector.router import ModelRouter, RouteAttempt, RoutedStreamEnd, RouteRequest
from vector.router.types import Privacy, TaskCategory

LANG = {"ar": "Arabic", "en": "English", "mixed": "the language the user mainly wrote in"}


@dataclass
class Prepared:
    rep: ProblemRepresentation
    stages: list[StageRecord]
    strategy: BaseStrategy  # the primary strategy
    applied: list[BaseStrategy]
    complexity: str
    task: TaskCategory


@dataclass
class AnalysisDone:
    result: ReasoningResult
    generation: GenerationResult
    decision_ids: list[str] = field(default_factory=list)


class InvalidModelOutput(Exception):
    def __init__(self, errors: list[str], attempts: int, decision_ids: list[str]) -> None:
        super().__init__("; ".join(errors[:4]))
        self.errors = errors
        self.attempts = attempts
        self.decision_ids = decision_ids


class ReasoningEngine:
    def __init__(self, router: ModelRouter, *, max_repairs: int = 1) -> None:
        self.router = router
        self.max_repairs = max_repairs

    # ---- stages 1-5 (no model) ---------------------------------------------------------

    def prepare(self, inp: ProblemInput) -> Prepared:
        rep, stages = structure(inp)
        cls = rep.classification.primary
        strategy = select_strategy(
            cls, rep.classification.secondary, rep.options, rep.constraints, rep.contradictions
        )
        complexity = structural_complexity(rep, inp.complexity)
        if cls in ("mathematical", "scientific_hypothesis"):
            task = TaskCategory.MATH_SCIENCE
        elif complexity == "low":
            task = TaskCategory.GENERAL
        else:
            task = TaskCategory.REASONING
        rep.required_capabilities = [
            {"math_science": "math_science", "reasoning": "reasoning_advanced"}.get(
                task.value, task.value
            )
        ]
        return Prepared(
            rep, stages, strategy, applied_strategies(rep, strategy.id), complexity, task
        )

    def route_request(
        self,
        p: Prepared,
        *,
        privacy: Privacy,
        accuracy: str,
        input_tokens: int,
        max_output_tokens: int,
    ) -> RouteRequest:
        return RouteRequest(
            task=p.task,
            complexity=p.complexity,
            accuracy="high" if accuracy == "high" else "standard",
            privacy=privacy,
            input_tokens=input_tokens,
            max_output_tokens=max_output_tokens,
        )

    def system_prompt(self, p: Prepared, base: str) -> str:
        guidance = [g for s in p.applied if (g := s.guidance())]
        lang = LANG.get(
            template_language(p.rep.original_request, p.rep.language)
            if p.rep.language == "mixed"
            else p.rep.language,
            "the user's language",
        )
        extra = "\n".join(f"- {g}" for g in guidance)
        return f"{base}\n\n{INSTRUCTIONS.format(language=lang)}" + (f"\n{extra}" if extra else "")

    def request_message(self, p: Prepared) -> str:
        ids = [s.id for s in p.applied]
        return build_prompt(p.rep, ids, [])

    def partial(self, p: Prepared, limitation: str, *, status: str = "partial") -> ReasoningResult:
        """Stages 1-5 only. Says plainly that no model analysis was performed."""
        return ReasoningResult(
            status=status,
            problem=p.rep,
            strategy={
                "primary": p.strategy.id,
                "status": p.strategy.status,
                "applied": [{"id": s.id, "status": s.status} for s in p.applied],
            },
            stages=[*p.stages, *not_run(limitation, "not_run" if status != "failed" else "failed")],
            problem_summary=p.rep.user_objective,
            facts=list(p.rep.known_information),
            assumptions=list(p.rep.assumptions),
            subproblems=list(p.rep.subproblems),
            verification_requirements=list(p.rep.verification_requirements),
            limitations=[
                limitation,
                "Only the rule-based structure (stages 1-5) exists. No hypotheses, approaches, "
                "selection or conclusion were produced, and none is implied.",
            ],
        )

    # ---- stages 6-11 (model, checked by rules) -----------------------------------------

    async def analyze(
        self,
        p: Prepared,
        route: RouteRequest,
        *,
        system: str,
        history: Sequence[ChatMessage],
        actor: str,
        conversation_id: str | None,
        idle_timeout_s: float | None,
    ) -> AsyncIterator[RouteAttempt | AnalysisDone]:
        request = self.request_message(p)
        if history and history[-1].role == "user":  # turns must alternate
            messages = [
                *history[:-1],
                ChatMessage(role="user", content=f"{history[-1].content}\n\n{request}"),
            ]
        else:
            messages = [*history, ChatMessage(role="user", content=request)]
        decision_ids: list[str] = []
        errors: list[str] = []
        attempt_errors: list[str] = []
        for attempt in range(1 + self.max_repairs):
            text_parts: list[str] = []
            generation: GenerationResult | None = None
            provider = model = ""
            async for ev in self.router.stream(
                route,
                messages,
                system=system,
                actor=actor,
                conversation_id=conversation_id,
                timeout_s=idle_timeout_s,
            ):
                if isinstance(ev, RouteAttempt):
                    if ev.decision_id not in decision_ids:
                        decision_ids.append(ev.decision_id)
                    provider, model = ev.provider, ev.model
                    yield ev
                elif isinstance(ev, TextDelta):
                    text_parts.append(ev.text)
                elif isinstance(ev, RoutedStreamEnd):
                    generation = ev.routed.result
                    provider, model = ev.routed.provider, ev.routed.model
                await asyncio.sleep(0)
            raw = "".join(text_parts)
            analysis, errors = parse(raw)
            if analysis is not None:
                errors = references(analysis, p.rep)
            if analysis is not None and not errors and generation is not None:
                use = ModelUse(
                    provider=provider,
                    model=model,
                    decision_id=decision_ids[-1] if decision_ids else None,
                    attempts=attempt + 1,
                    repaired=attempt > 0,
                    errors=attempt_errors,
                )
                yield AnalysisDone(self._finish(p, analysis, use), generation, decision_ids)
                return
            attempt_errors += [f"attempt {attempt + 1}: {e}" for e in errors]
            if attempt < self.max_repairs:
                messages = [
                    *messages,
                    ChatMessage(role="assistant", content=(raw or "(empty)")[:8000]),
                    ChatMessage(role="user", content=repair_prompt(errors)),
                ]
        raise InvalidModelOutput(attempt_errors, 1 + self.max_repairs, decision_ids)

    def _finish(self, p: Prepared, a: ModelAnalysis, use: ModelUse) -> ReasoningResult:
        return assemble(p.rep, p.stages, p.strategy, a, use)
