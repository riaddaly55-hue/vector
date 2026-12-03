"""Multi-Agent Intelligence Network v0 (Day 10): agent definitions and registry, a versioned
assignment/result protocol, deterministic and Router-backed executors, a Coordinator with
bounded dependency-ordered execution, verification and honest consolidation. Agents propose;
nothing is executed. See docs/agents.md."""

from vector.agents.coordinator import CoordinationError, Coordinator, CoordinatorConfig
from vector.agents.definitions import CATALOGUE, AgentDefinition
from vector.agents.executors import AgentExecutor, ModelExecutor, RuleExecutor
from vector.agents.protocol import AgentResult, Assignment, ProtocolError
from vector.agents.registry import AgentRegistry, RegistryError

__all__ = [
    "CATALOGUE",
    "AgentDefinition",
    "AgentExecutor",
    "AgentRegistry",
    "AgentResult",
    "Assignment",
    "CoordinationError",
    "Coordinator",
    "CoordinatorConfig",
    "ModelExecutor",
    "ProtocolError",
    "RegistryError",
    "RuleExecutor",
]
