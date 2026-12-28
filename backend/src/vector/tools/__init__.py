"""Tools Ecosystem v0 (Day 11): registry, workspace file tools, SSRF-safe web tools, bounded
document tools, an untrusted-content boundary and a Guardian-gated execution service.
See docs/tools.md."""

from vector.tools.actuators import actuator_tools
from vector.tools.base import Tool, ToolContext
from vector.tools.concepts import ConceptService, concept_tools
from vector.tools.design import DesignService, design_tools
from vector.tools.discovery import DiscoveryService, discovery_tools
from vector.tools.documents import document_tools
from vector.tools.earth import earth_tools
from vector.tools.engineering import EngineeringService, engineering_tools
from vector.tools.feasibility import feasibility_tools
from vector.tools.files import file_tools
from vector.tools.flight import flight_tools
from vector.tools.forge import ForgeService, forge_tools
from vector.tools.geometry import GeometryService, geometry_tools
from vector.tools.headset import headset_tools
from vector.tools.lab import lab_tools
from vector.tools.lighting import lighting_tools
from vector.tools.machine import machine_tools
from vector.tools.models import Provenance, ToolDefinition, ToolError
from vector.tools.net import NetPolicy, WebClient
from vector.tools.perception import PerceptionService, perception_tools
from vector.tools.programming import ProgrammingService, programming_tools
from vector.tools.programming_workflow import programming_workflow_tools
from vector.tools.projects import project_tools
from vector.tools.protection import protection_tools
from vector.tools.reality import RealityService, reality_tools
from vector.tools.registry import RegistryError, ToolRegistry
from vector.tools.research import research_tools
from vector.tools.robotics import robotics_tools
from vector.tools.scholarly import ScholarlyBackend, scholarly_tools
from vector.tools.science import ComputeService, science_tools
from vector.tools.sensing import sensor_tools
from vector.tools.service import ToolService
from vector.tools.studio import studio_tools
from vector.tools.summarize import Summarizer
from vector.tools.systems import system_tools
from vector.tools.telemetry import telemetry_tools
from vector.tools.testlab import testlab_tools
from vector.tools.web import SearchBackend, web_tools
from vector.tools.workspace import Workspace


def builtin_tools() -> list[Tool]:
    return [
        *file_tools(),
        *web_tools(),
        *document_tools(),
        *scholarly_tools(),
        *science_tools(),
        *engineering_tools(),
        *programming_tools(),
        *programming_workflow_tools(),
        *discovery_tools(),
        *concept_tools(),
        *design_tools(),
        *geometry_tools(),
        *reality_tools(),
        *perception_tools(),
        *earth_tools(),
        *feasibility_tools(),
        *flight_tools(),
        *actuator_tools(),
        *robotics_tools(),
        *sensor_tools(),
        *headset_tools(),
        *lighting_tools(),
        *protection_tools(),
        *system_tools(),
        *telemetry_tools(),
        *machine_tools(),
        *studio_tools(),
        *testlab_tools(),
        *lab_tools(),
        *project_tools(),
        *research_tools(),
        *forge_tools(),
    ]


__all__ = [
    "ComputeService",
    "ConceptService",
    "DesignService",
    "DiscoveryService",
    "EngineeringService",
    "ForgeService",
    "GeometryService",
    "NetPolicy",
    "PerceptionService",
    "ProgrammingService",
    "Provenance",
    "RealityService",
    "RegistryError",
    "ScholarlyBackend",
    "SearchBackend",
    "Summarizer",
    "Tool",
    "ToolContext",
    "ToolDefinition",
    "ToolError",
    "ToolRegistry",
    "ToolService",
    "WebClient",
    "Workspace",
    "actuator_tools",
    "builtin_tools",
    "concept_tools",
    "design_tools",
    "discovery_tools",
    "document_tools",
    "earth_tools",
    "engineering_tools",
    "feasibility_tools",
    "file_tools",
    "flight_tools",
    "forge_tools",
    "geometry_tools",
    "headset_tools",
    "lab_tools",
    "lighting_tools",
    "machine_tools",
    "perception_tools",
    "programming_tools",
    "programming_workflow_tools",
    "project_tools",
    "protection_tools",
    "reality_tools",
    "research_tools",
    "robotics_tools",
    "science_tools",
    "sensor_tools",
    "studio_tools",
    "system_tools",
    "testlab_tools",
    "web_tools",
]
