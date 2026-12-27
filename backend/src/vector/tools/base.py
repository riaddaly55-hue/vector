"""The executable shape of a tool: definition + schemas + handler + Guardian scopes."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

from pydantic import BaseModel, ConfigDict

from vector.tools.models import Limits, ToolDefinition


class Args(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, str_strip_whitespace=False)


class Out(BaseModel):
    model_config = ConfigDict(extra="forbid")


@dataclass
class ToolContext:
    """Runtime services a handler may use. Built by the ToolService, never by a caller."""

    workspace: Any = None  # vector.tools.workspace.Workspace
    web: Any = None  # vector.tools.net.WebClient
    search: Any = None  # vector.tools.web.SearchBackend | None
    scholarly: Any = None  # dict[str, vector.tools.scholarly.ScholarlyBackend] | None
    summarizer: Any = None  # vector.tools.summarize.Summarizer
    compute: Any = None  # vector.tools.science.ComputeService | None
    engineering: Any = None  # vector.tools.engineering.EngineeringService | None
    programming: Any = None  # vector.tools.programming.ProgrammingService | None
    discovery: Any = None  # vector.tools.discovery.DiscoveryService | None
    concepts: Any = None  # vector.tools.concepts.ConceptService | None
    design: Any = None  # vector.tools.design.DesignService | None
    geometry: Any = None  # vector.tools.geometry.GeometryService | None
    reality: Any = None  # vector.tools.reality.RealityService | None
    perception: Any = None  # vector.tools.perception.PerceptionService | None
    earth: Any = None  # vector.earth.EarthService | None (docs/earth-twin.md)
    forge: Any = None  # vector.tools.forge.ForgeService | None
    lab: Any = None  # vector.tools.lab.Lab | None
    projects: Any = None  # vector.tools.projects.Projects | None
    research: Any = None  # vector.research.ResearchEngine | None (set when it is built)
    actor: str = "user:owner"
    execution_id: str = ""
    origin: dict[str, str] = field(default_factory=dict)
    #: the arguments came from retrieved material: not the owner's own words, whoever the actor is
    tainted: bool = False
    cancel: asyncio.Event = field(default_factory=asyncio.Event)


Handler = Callable[[Any, ToolContext], Awaitable[Out]]
Scopes = Callable[[Any, ToolContext], list[tuple[str, str | None]]]
# (source_kind, ref, digest, texts to inspect for instruction-like content)
Sources = Callable[[Any, Any], tuple[str, str, str | None, list[str]]]
Health = Callable[[ToolContext], tuple[str, list[str]]]


def _ok(_ctx: ToolContext) -> tuple[str, list[str]]:
    return "available", []


@dataclass
class Tool:
    definition: ToolDefinition
    input_model: type[Args]
    output_model: type[Out]
    handler: Handler
    scopes: Scopes
    sources: Sources
    health: Health = _ok


def define(
    *,
    id: str,
    name: str,
    description: str,
    category: str,
    input_model: type[Args],
    output_model: type[Out],
    capabilities: tuple[str, ...],
    risk: int,
    side_effect: str,
    status: str,
    documentation: str,
    permissions: tuple[str, ...] = (),
    timeout_s: float = 20.0,
    limits: Limits | None = None,
    idempotent: bool = True,
    note: str = "",
    version: str = "0.1.0",
) -> ToolDefinition:
    return ToolDefinition(
        id=id,
        name=name,
        version=version,
        description=description,
        category=category,
        input_schema=input_model.model_json_schema(),
        output_schema=output_model.model_json_schema(),
        required_capabilities=capabilities,
        required_permissions=permissions,
        risk=risk,
        side_effect=side_effect,
        timeout_s=timeout_s,
        limits=limits or Limits(),
        idempotent=idempotent,
        implementation_status=status,
        status_note=note,
        documentation=documentation,
    )
