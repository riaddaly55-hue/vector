"""Guardian domain model: actors, capabilities, risk tiers, requests and decisions."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from enum import IntEnum, StrEnum

from pydantic import BaseModel, Field


class Risk(IntEnum):
    R0 = 0  # read-only, local
    R1 = 1  # local write inside the workspace
    R2 = 2  # network egress / external read
    R3 = 3  # execute code or shell commands
    R4 = 4  # external side effects (push, send, post) or destructive local ops
    R5 = 5  # irreversible, financial, security- or system-level


class Autonomy(IntEnum):
    L0 = 0  # suggest only
    L1 = 1  # act on local workspace; approval for anything beyond
    L2 = 2  # auto for low-risk incl. network reads
    L3 = 3  # auto within an approved plan, incl. sandboxed execution


class ActorKind(StrEnum):
    USER = "user"
    AGENT = "agent"
    SYSTEM = "system"
    EVOLUTION = "evolution"


class Verdict(StrEnum):
    ALLOW = "allow"
    DENY = "deny"
    ASK = "ask"


@dataclass(frozen=True)
class Actor:
    kind: ActorKind
    id: str

    def __str__(self) -> str:
        return f"{self.kind.value}:{self.id}"


USER = Actor(ActorKind.USER, "owner")


@dataclass(frozen=True)
class CapabilitySpec:
    name: str
    min_risk: Risk
    scoped_path: bool = False  # scope must be a path inside a workspace root
    user_only: bool = False  # never grantable to agents/system/evolution
    description: str = ""


# Fail-closed catalogue: a request naming any capability not listed here is denied.
CAPABILITIES: dict[str, CapabilitySpec] = {
    spec.name: spec
    for spec in (
        CapabilitySpec("fs.read", Risk.R0, scoped_path=True, description="Read files"),
        CapabilitySpec("fs.write", Risk.R1, scoped_path=True, description="Create/modify files"),
        CapabilitySpec("fs.delete", Risk.R4, scoped_path=True, description="Delete files"),
        CapabilitySpec("net.fetch", Risk.R2, description="Outbound HTTP read"),
        CapabilitySpec("model.invoke", Risk.R2, description="Call an AI model provider"),
        CapabilitySpec(
            "model.invoke_external",
            Risk.R2,
            description="Send a prompt to a model hosted outside this machine (an owner-"
            "authorized external provider); requested together with model.invoke so every "
            "external call is audited as such",
        ),
        CapabilitySpec(
            "compute.structured",
            Risk.R0,
            description="Bounded structured computation from the fixed operation catalogue, "
            "in a resource-limited worker (no code, files, network or processes)",
        ),
        CapabilitySpec(
            "forge.render",
            Risk.R1,
            description="Offline Blender Cycles render of a forge design: the forge worker "
            "starts the renderer (Blender's Python, fixed script and job file only) in its empty "
            "network namespace under its rlimits, with the job directory as HOME and TMPDIR "
            "(the renderer itself is outside the worker's audit hook); a long CPU job on every "
            "core: a still up to 5 minutes, a turntable up to 40 minutes in the background; R1: "
            "allowed and audited, not asked at the default autonomy",
        ),
        CapabilitySpec(
            "forge.compute",
            Risk.R0,
            description="Engineering computation from the forge operation catalogue (CAD, "
            "meshing, solvers) on validated JSON in an isolated worker: no network, writes only "
            "in its own job directory, child processes only for allowlisted solver binaries, "
            "each with a timeout; outputs kept in the artifact store; workspace writes are a "
            "separate fs.write decision; pure table or formula tools (materials, body model) "
            "run in process with bounded inputs and outputs and no files, network or processes",
        ),
        CapabilitySpec(
            "forge.twin",
            Risk.R1,
            description="Digital-twin session: a validated multibody model (never MJCF or code "
            "from a client) stepped by MuJoCo in a long-lived isolated worker (no network, no "
            "processes, writes only in its temporary directory, memory/CPU/lifetime/idle "
            "limits), driven by validated, rate-limited commands; simulation only, no device "
            "I/O. R1, not R0: a session holds a process and CPU for minutes and changes state "
            "on a stream of commands, unlike a bounded one-shot computation",
        ),
        CapabilitySpec(
            "engineering.analysis",
            Risk.R0,
            description="Structured engineering analysis of a validated problem specification "
            "(no code, files, network or processes); every calculation or simulation it needs "
            "is a separate tool call that Guardian decides on its own",
        ),
        CapabilitySpec(
            "programming.analysis",
            Risk.R0,
            description="Static analysis of source files read from the workspace (parse, map, "
            "diagnose, propose and validate patches); never executes, imports or writes code. "
            "Reading the files also needs fs.read on the analysed directory",
        ),
        CapabilitySpec(
            "discovery.analysis",
            Risk.R0,
            description="Structured discovery analysis of a validated specification (knowledge "
            "map, gaps, competing hypotheses, plans, evidence-gated status); no code, files, "
            "network or processes; every calculation or simulation is a separate tool call "
            "that Guardian decides on its own",
        ),
        CapabilitySpec(
            "concepts.analysis",
            Risk.R0,
            description="Structured concept investigation of a validated specification "
            "(intake, principle and technology mapping, parameters, architectures, evaluation, "
            "prototype roadmap, report); no code, files, network or processes; every "
            "calculation, simulation, engineering analysis or discovery project is a separate "
            "tool call that Guardian decides on its own",
        ),
        CapabilitySpec(
            "design.analysis",
            Risk.R0,
            description="Parametric design analysis of a validated design specification "
            "(checks, bounded configurations, sensitivity, comparison, verification, report); "
            "no code, files, network or processes; every calculation or simulation is a "
            "separate tool call that Guardian decides on its own",
        ),
        CapabilitySpec(
            "geometry.analysis",
            Risk.R0,
            description="Geometric modelling of a validated geometry specification (primitives, "
            "assemblies, placement, interference and clearance checks, glTF visualisation "
            "export, report); no CAD kernel, code, files, network or processes; a volume "
            "cross-check is a separate tool call that Guardian decides on its own",
        ),
        CapabilitySpec(
            "reality.modeling",
            Risk.R0,
            description="Reality Engine modelling of a validated structured request (scene "
            "document, parametric meshes, gear-pair validation, constrained kinematics, "
            "registered solvers); no code, files, network or processes",
        ),
        CapabilitySpec(
            "perception.observe",
            Risk.R0,
            description="Read structured camera observations that the user's browser produced "
            "after the user started the camera (labels, image positions, hand summaries, "
            "recognised text); no frames, no face or identity recognition, no device control",
        ),
        # Smart home (docs/smart-home.md). Reading a real hub additionally needs net.fetch on its
        # host; real devices and high-risk device classes always need the owner's approval.
        CapabilitySpec(
            "home.read",
            Risk.R0,
            description="Read the smart-home device registry, state history and simulated "
            "device state (reading a real hub also needs net.fetch on its host)",
        ),
        CapabilitySpec(
            "home.control",
            Risk.R1,
            description="Change the state of a low-risk device in the virtual home simulator "
            "(lights); scoped to <adapter>:<device id>",
        ),
        CapabilitySpec(
            "home.control_sensitive",
            Risk.R4,
            description="Change a real household device, or a high-risk device class (locks, "
            "heating, covers, switches, appliances) even when simulated; always needs approval",
        ),
        CapabilitySpec(
            "home.automation",
            Risk.R4,
            description="Run one device action of a stored home automation; always needs approval",
        ),
        # Spatial intelligence (docs/spatial.md): camera geometry on supplied numbers; anchors
        CapabilitySpec(
            "spatial.compute",
            Risk.R0,
            description="Camera geometry on numbers the caller supplies (calibration, planar "
            "pose, measurement on a calibrated plane, geometric depth, anchor projection) and "
            "reading stored AR anchors; no frames, no camera control, no files, network or "
            "processes",
        ),
        CapabilitySpec(
            "spatial.anchor_write",
            Risk.R1,
            description="Store a named AR anchor (a point or plane in a calibration target's "
            "frame) in the local database; no images",
        ),
        # Earth twin (docs/earth-twin.md): source registry and pure global models; its data
        # tools use net.fetch (R2) scoped to the Earth source hosts
        CapabilitySpec(
            "earth.model",
            Risk.R0,
            description="Read the Earth source registry and run pure Earth-system models "
            "(energy balance) on validated numbers; no code, files, network or processes",
        ),
        # Fiction-to-feasibility analyzer (Directive #6 M9): pure first-principles models
        CapabilitySpec(
            "feasibility.model",
            Risk.R0,
            description="Run the fiction-to-feasibility models on validated numbers and cited "
            "reference data; no code, files, network or processes",
        ),
        # Propulsion and flight models (Directive #6 M1): pure bounded computation
        CapabilitySpec(
            "flight.model",
            Risk.R0,
            description="Run propeller, rotor, gas-turbine and multirotor flight models on "
            "validated numbers; no code, files, network, processes or real vehicles",
        ),
        # Actuators and machine elements (Directive #6 M3): pure bounded computation
        CapabilitySpec(
            "actuator.model",
            Risk.R0,
            description="Run motor, gear, screw, shaft, bearing and servo sizing models on "
            "validated numbers; no code, files, network, processes or real devices",
        ),
        # Robot kinematics, planning and assembly cells (Directive #6 M2): pure bounded computation
        CapabilitySpec(
            "robot.model",
            Risk.R0,
            description="Compute robot kinematics, motion plans and assembly-cell simulations on "
            "validated numbers; no code, files, network, processes or connected robots",
        ),
        # Sensor models, calibration, fusion and placement (Directive #6 M4): pure computation
        CapabilitySpec(
            "sensor.model",
            Risk.R0,
            description="Compute sensor models, calibration, fusion and coverage on validated "
            "numbers; no code, files, network, processes, cameras or connected sensors",
        ),
        # Head-mounted display and audio models (Directive #6 M6): pure computation
        CapabilitySpec(
            "headset.model",
            Risk.R0,
            description="Compute display, overlay, head tracking, audio, radio and fit models on "
            "validated numbers; no code, files, network, processes, radio or connected devices",
        ),
        # Lighting models (Directive #6 M8): pure computation
        CapabilitySpec(
            "light.model",
            Risk.R0,
            description="Compute LED, driver, cooling, light guide, diffuser and room lighting "
            "models on validated numbers; no code, files, network, processes or connected lamps",
        ),
        # Protection models (Directive #6 M5): pure computation
        CapabilitySpec(
            "protect.model",
            Risk.R0,
            description="Compute cushion, impact, laminate, insulation, spacing and seal "
            "models on validated numbers; no code, files, network, processes or devices",
        ),
        # Materials test lab (Directive #6 M7): pure computation
        CapabilitySpec(
            "testlab.model",
            Risk.R0,
            description="Analyse test data given as text and compute polymer, spinning, joint and "
            "ageing models and experiment plans; no code, files, network, processes or devices",
        ),
        # Systems of a machine (Directive #4: control, power, heat, safety): pure computation
        CapabilitySpec(
            "system.model",
            Risk.R0,
            description="Compute control loops, batteries, wiring, heat networks, failure analysis "
            "and stop logic on validated input; no code, files, network, processes or devices",
        ),
        # A whole design in one request (machine.arm, machine.studio)
        CapabilitySpec(
            "machine.run",
            Risk.R1,
            description="Take a design through several tools in a row, up to five minutes of "
            "solver work on this computer, and keep a report and a parts list with its files; "
            "every step is a tool call that Guardian decides for itself; R1: allowed and "
            "audited, not asked at the default autonomy",
        ),
        # Telemetry (Directive #4: 9, 13): the link model, and the live feed
        CapabilitySpec(
            "telemetry.model",
            Risk.R0,
            description="Compute a simulated data link and the error of a tag on a wearable "
            "display on validated numbers; no code, files, network, processes or devices",
        ),
        CapabilitySpec(
            "telemetry.feed",
            Risk.R1,
            description="Live feed of readings into the HUD for minutes: from a simulated device, "
            "or received from one device of the owner that shows a code made for this session. "
            "Receive only: nothing is ever sent to the device; readings are kept in memory only",
        ),
        # Virtual laboratory (Directive #8)
        CapabilitySpec(
            "lab.compute",
            Risk.R0,
            description="Experiments on models written as equations (a small parser, never code) "
            "and on VECTOR's own R0 calculations, reference cases, reading investigations; no "
            "files, network, processes or devices of its own",
        ),
        CapabilitySpec(
            "lab.write",
            Risk.R1,
            description="Keep investigations and sources in the local database",
        ),
        # Long projects (Directive #4, capability 15)
        CapabilitySpec(
            "project.read", Risk.R0, description="Read projects, their tasks and the forecast"
        ),
        CapabilitySpec(
            "project.write",
            Risk.R1,
            description="Open projects and change their tasks, milestones and decisions in the "
            "local database; deleting a project is left to the owner",
        ),
        # Deep research (Directive #4, capability 16)
        CapabilitySpec("research.read", Risk.R0, description="Read a research and its answer"),
        CapabilitySpec(
            "research.run",
            Risk.R1,
            description="Open a research and let it work in the background; every search and "
            "every paper it reads is decided on its own",
        ),
        CapabilitySpec("compute.sandbox", Risk.R3, description="Run code in the sandbox"),
        CapabilitySpec("proc.exec", Risk.R3, description="Run a shell command"),
        CapabilitySpec("browser.control", Risk.R3, description="Drive a browser"),
        CapabilitySpec("desktop.control", Risk.R4, description="Control desktop input"),
        CapabilitySpec("git.commit", Risk.R1, description="Commit to a local branch"),
        CapabilitySpec("git.push", Risk.R4, description="Push to a remote"),
        CapabilitySpec("msg.send", Risk.R4, description="Send a message/email/post"),
        CapabilitySpec("money.spend", Risk.R5, user_only=True, description="Financial action"),
        CapabilitySpec("system.config", Risk.R5, user_only=True, description="Change system"),
        CapabilitySpec("secrets.read", Risk.R5, user_only=True, description="Read a secret"),
        CapabilitySpec(
            "guardian.modify", Risk.R5, user_only=True, description="Change Guardian policy"
        ),
    )
}


class CapabilityRequest(BaseModel):
    model_config = {"frozen": True}

    name: str = Field(pattern=r"^[a-z]+(\.[a-z_]+)+$", max_length=64)
    scope: str | None = Field(default=None, max_length=4096)


class ActionRequest(BaseModel):
    """A single side-effecting operation that needs a Guardian decision."""

    model_config = {"frozen": True}

    tool: str = Field(min_length=1, max_length=128)
    capabilities: tuple[CapabilityRequest, ...] = Field(min_length=1, max_length=16)
    risk: Risk = Risk.R0  # declared; the effective risk is never lower than the catalogue
    summary: str = Field(default="", max_length=500)
    tainted: bool = False  # derived from untrusted content (web, documents, tool output)
    sandboxed: bool = False  # executes inside an isolated sandbox

    def fingerprint(self) -> str:
        """Stable hash used to bind an approval to exactly this request."""
        canonical = json.dumps(self.model_dump(mode="json"), sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(canonical.encode()).hexdigest()


class Decision(BaseModel):
    model_config = {"frozen": True}

    verdict: Verdict
    reason: str
    rule: str
    effective_risk: Risk
    approval_id: str | None = None

    @property
    def allowed(self) -> bool:
        return self.verdict is Verdict.ALLOW
