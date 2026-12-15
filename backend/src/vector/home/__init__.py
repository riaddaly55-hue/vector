"""Smart home (docs/smart-home.md): device model, adapters (Home Assistant REST, and a clearly
labelled virtual-home simulator), registry and state history, command execution with read-back
verification, and automation rules that never run by themselves.

Layer: just below ``vector.tools``. Device commands run only as ``home.command`` tool executions
(``vector.tools.home``) through the ToolService and Guardian.
"""

from vector.home.adapters import Discovered, HomeAdapter
from vector.home.automations import SCHEDULER_ENABLED, Automation, AutomationSpec
from vector.home.home_assistant import HomeAssistantAdapter, HttpResponse, HttpTransport
from vector.home.model import (
    SIMULATION_NOTICE,
    Capability,
    Command,
    Device,
    DeviceClass,
    DeviceState,
    HomeError,
    Room,
    Safety,
)
from vector.home.repository import HomeStore
from vector.home.service import HomeService
from vector.home.simulator import SimConfig, VirtualHome

__all__ = [
    "SCHEDULER_ENABLED",
    "SIMULATION_NOTICE",
    "Automation",
    "AutomationSpec",
    "Capability",
    "Command",
    "Device",
    "DeviceClass",
    "DeviceState",
    "Discovered",
    "HomeAdapter",
    "HomeAssistantAdapter",
    "HomeError",
    "HomeService",
    "HomeStore",
    "HttpResponse",
    "HttpTransport",
    "Room",
    "Safety",
    "SimConfig",
    "VirtualHome",
]
