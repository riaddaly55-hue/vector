"""Fiction-to-feasibility tool (``vector.feasibility``; Directive #6 M9).

* ``feasibility.analyze`` (R0, ``feasibility.model``): the 13-step analysis of a concept — physical
  principles, subsystems, energy, power, mass, thrust, heat, materials, the nearest real
  technology, the five-class verdict, research gaps, alternatives and references — from
  first-principles models and cited data. Every value is labelled computed, reference data,
  assumed or input. Pure computation: no code, files, network or processes.
"""

from __future__ import annotations

from typing import Annotated, Any, Literal

from pydantic import Field

from vector.feasibility import analyze
from vector.feasibility.analyze import ParameterError
from vector.tools.base import Args, Out, Tool, ToolContext, define
from vector.tools.models import ToolError

MODEL_CAP = "feasibility.model"
Category = Literal[
    "power_source",
    "flight",
    "protective",
    "adhesive_fibre",
    "display",
    "cloak",
    "teleport",
    "space_elevator",
    "force_field",
    "tractor_beam",
    "flying_car",
    "brain_interface",
    "nanobots",
    "time_machine",
    "artificial_gravity",
    "wireless_power",
    "weather",
    "assembler",
    "cryosleep",
    "hoverboard",
    "humanoid",
    "star_collector",
    "terraforming",
    "antimatter",
    "wormhole",
    "mind_upload",
    "tube_train",
]
ParamName = Annotated[str, Field(pattern=r"^[a-z][a-z0-9_]{0,31}$")]
ParamValue = Annotated[float, Field(ge=-1e12, le=1e12, allow_inf_nan=False)]


class FeasibilityArgs(Args):
    concept: str = Field(min_length=2, max_length=400)
    category: Category | None = None
    params: dict[ParamName, ParamValue] = Field(default_factory=dict, max_length=24)


class FeasibilityOut(Out):
    tool: str
    data: dict[str, Any]
    text: str


def _ratio(r: float | None) -> str:
    if r is None:
        return "n/a"
    return f"{r:,.0f}×" if r >= 1000 else f"{r:.3g}×"


async def _analyze(a: FeasibilityArgs, _ctx: ToolContext) -> FeasibilityOut:
    try:
        d = analyze(a.concept, a.category, dict(a.params))
    except ParameterError as exc:
        raise ToolError("invalid_params", str(exc)) from exc
    c, best = d["classification"], d["best_path"]
    rank = {"inconsistent": 0, "breakthrough": 1, "unknown": 2, "difficult": 3, "established": 4}
    worst = sorted(d["requirements"], key=lambda r: (rank[r["class"]], -(r["ratio"] or 0)))[:3]
    gaps = "; ".join(f"{r['name']} {_ratio(r['ratio'])} ({r['class']})" for r in worst)
    text = (
        f"{a.concept}: {c['label']} as described ({d['category_label']}). Best known path: "
        f"{best['label']}" + (f" — {best['option']}" if best["option"] else "") + f". Largest "
        f"gaps: {gaps}. {sum(d['evidence_counts'].values())} labelled values "
        f"({', '.join(f'{k} {v}' for k, v in sorted(d['evidence_counts'].items()))}); "
        f"{len(d['references'])} references."
    )
    if d["caveats"]:
        text += " Caveat: " + " ".join(d["caveats"])
    if hints := d["model"]["suggestions"]:
        text += (
            " The description does not settle which principle it uses; ask the user to choose "
            "a category: " + ", ".join(h["category"] for h in hints) + "."
        )
    return FeasibilityOut(tool="feasibility.analyze", data=d, text=text)


def _scope(_a: Any, _ctx: ToolContext) -> list[tuple[str, str | None]]:
    return [(MODEL_CAP, None)]


def _sources(_a: Any, out: Any) -> tuple[str, str, str | None, list[str]]:
    return "tool", "feasibility:analyze", None, [out.text]


def _health(_ctx: ToolContext) -> tuple[str, list[str]]:
    return "available", []


def feasibility_tools() -> list[Tool]:
    return [
        Tool(
            define(
                id="feasibility.analyze",
                name="Fiction-to-feasibility analyzer",
                category="engineering",
                description="Analyse a fictional or speculative technology in 13 steps "
                "(principles, subsystems, energy, power, mass, thrust, heat, materials, nearest "
                "real technology, classification, research gaps, alternatives, references) and "
                "classify it: established, difficult but feasible, requires a breakthrough, "
                "unknown, or inconsistent with physical law. Categories: compact power source, "
                "personal flight, protective self-healing material, smart adhesive fibre, "
                "mid-air display, plus more than twenty well-known concepts (space elevator, "
                "teleporter, force field, flying car and others); any other concept gets a general "
                "order-of-magnitude screen from its functions. Optional numeric params "
                "override the labelled assumptions.",
                input_model=FeasibilityArgs,
                output_model=FeasibilityOut,
                capabilities=(MODEL_CAP,),
                risk=0,
                side_effect="none",
                version="0.4.0",
                status="implemented",
                documentation="Pure computation with cited reference data; docs/feasibility.md.",
            ),
            FeasibilityArgs,
            FeasibilityOut,
            _analyze,
            _scope,
            _sources,
            _health,
        )
    ]
