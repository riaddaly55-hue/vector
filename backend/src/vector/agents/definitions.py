"""Agent definition schema (``agent.definition.v0``) and the initial catalogue.

A definition is data: the Coordinator never hardcodes which agents exist. It asks the
registry which enabled agents declare the task categories an objective needs.

Status is reported honestly per behaviour:
* ``implemented`` - deterministic behaviour that does what it says, tested offline;
* ``partial`` - structural, rule-based output only (no specialised competence is claimed);
* ``planned`` - declared, not built (typically because it needs tools that do not exist yet).
A model-backed path exists for every specialist but has only been exercised with mock
providers, so no definition claims model-level competence.
"""

from __future__ import annotations

import hashlib
import json
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from vector.router.types import TaskCategory

Status = Literal["implemented", "partial", "planned"]
CATEGORIES = (
    "research",
    "science",
    "mathematics",
    "engineering",
    "programming",
    "data_analysis",
    "planning",
    "verification",
    "coordination",
)
# Permissions an agent may hold in V0. Tools (fs.*, net.*, proc.*, ...) are not available
# until the Tools Ecosystem milestone, so any request for them is refused.
V0_PERMISSIONS = frozenset({"model.invoke", "memory.read"})


class MemoryScope(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    categories: tuple[str, ...] = ("long_term", "project", "semantic", "episodic")
    project_scoped: bool = True  # only the run's project (and global) memories
    conversation: bool = True  # recent turns of the run's conversation
    limit: int = Field(default=6, ge=0, le=20)
    write: Literal[False] = False  # agents never modify persistent memory


class IOField(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    name: str
    description: str
    required: bool = True


class AgentDefinition(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    schema_version: Literal["agent.definition.v0"] = "agent.definition.v0"
    id: str = Field(pattern=r"^[a-z][a-z0-9_]{1,40}$")
    name: str
    version: str = "0.2.0"  # 0.2.0: tool proposals (Day 11)
    kind: Literal["specialist", "verifier", "coordinator"] = "specialist"
    description: str
    responsibilities: tuple[str, ...]
    task_categories: tuple[str, ...]
    model_task: TaskCategory  # the Router task (and so the model role) the agent needs
    required_context: tuple[str, ...]
    inputs: tuple[IOField, ...]
    outputs: tuple[IOField, ...]
    permissions: tuple[str, ...] = ("model.invoke", "memory.read")
    memory_scope: MemoryScope = MemoryScope()
    behaviours: dict[str, Status]
    status: Status
    status_note: str
    depends_on: tuple[str, ...] = ()  # internal components or other agents it relies on
    default_timeout_s: float = 60.0
    tools: tuple[str, ...] = ()  # tool ids this agent may propose; proposing grants nothing

    def required_outputs(self) -> tuple[str, ...]:
        return tuple(o.name for o in self.outputs if o.required)

    def digest(self) -> str:
        body = json.dumps(self.model_dump(mode="json"), sort_keys=True, ensure_ascii=False)
        return hashlib.sha256(body.encode()).hexdigest()


_OBJ = IOField(name="objective", description="the objective text, verbatim")
_UP = IOField(name="upstream_results", description="results of dependencies", required=False)
_NOTE = "Rule-based structural analysis only; the model-backed path is tested with mock providers. "

CATALOGUE: tuple[AgentDefinition, ...] = (
    AgentDefinition(
        id="research",
        # 0.2.0: scholarly search for missions (Mission Engine v0); an agent's network request
        # always waits for the user's approval (Guardian: agents act at autonomy L1)
        version="0.2.0",
        tools=(
            "web.search",
            "web.read",
            "web.extract",
            "web.summarize",
            "web.search_scholarly",
            "document.extract",
        ),
        name="Research Agent",
        description="Source-oriented analysis of what is known and what evidence is needed.",
        responsibilities=(
            "Identify the questions that need sources",
            "Extract evidence from material it is given (memories, upstream results)",
            "Report source quality honestly, including when no source was consulted",
        ),
        task_categories=("research",),
        model_task=TaskCategory.REASONING,
        required_context=("objective", "project_memory"),
        inputs=(_OBJ, _UP),
        outputs=(
            IOField(name="research_questions", description="questions needing evidence"),
            IOField(name="evidence", description="evidence found in the given material"),
            IOField(name="source_quality", description="what sources were (not) consulted"),
        ),
        behaviours={
            "source_oriented_analysis": "partial",
            "evidence_extraction": "partial",
            "source_quality_reporting": "implemented",
            "external_source_search": "planned",
        },
        status="partial",
        status_note=_NOTE + "No web/literature search until the Tools Ecosystem milestone.",
    ),
    AgentDefinition(
        id="scientific",
        # 0.3.0: computation tools (Day 13); 0.4.0: ODE simulation (Day 14);
        # 0.5.0: discovery projects (Day 17); 0.6.0: reasoning tools (Day 18);
        # 0.7.0: concept investigations (Day 19); 0.8.0: reads parametric designs (Day 20)
        version="0.8.0",
        tools=(
            "web.read",
            "document.extract",
            "science.unit_convert",
            "science.quantity",
            "science.dimensional_check",
            "science.numerical",
            "science.simulate_ode",
            "math.solve",
            "discovery.start",
            "discovery.map_knowledge",
            "discovery.find_gaps",
            "discovery.generate_hypotheses",
            "discovery.evaluate_hypothesis",
            "discovery.plan_investigation",
            "discovery.investigate",
            "discovery.inspect",
            "discovery.report",
            # Day 18: reasoning tools (rules by default; model assistance only when asked)
            "discovery.understand",
            "discovery.causal_analysis",
            "discovery.causal_check",
            "discovery.compare_hypotheses",
            "discovery.refine_hypothesis",
            "discovery.critique",
            # Day 19: concept investigations (assessment and reading; creation is proposed by
            # the engineering agent so one request opens one project)
            "concepts.assess",
            "concepts.inspect",
            "concepts.report",
            "design.inspect",
            "design.report",
        ),
        name="Scientific Agent",
        description="Scientific problem analysis, theoretical interpretation, hypotheses.",
        responsibilities=(
            "Frame the scientific question and its variables",
            "State hypotheses as hypotheses with what would test them",
            "Interpret upstream evidence without claiming results",
        ),
        task_categories=("science",),
        model_task=TaskCategory.MATH_SCIENCE,
        required_context=("objective", "upstream_results"),
        inputs=(_OBJ, _UP),
        outputs=(
            IOField(name="problem_analysis", description="question, variables, scope"),
            IOField(name="hypotheses", description="testable hypotheses (never established)"),
        ),
        behaviours={
            "scientific_problem_analysis": "partial",
            "theoretical_interpretation": "partial",
            "hypothesis_evaluation": "partial",
            "numerical_simulation": "partial",
            "discovery_projects": "partial",
            "causal_reasoning": "partial",
            "hypothesis_competition": "partial",
            "concept_assessment": "partial",
        },
        status="partial",
        status_note=_NOTE + "No scientific competence is claimed without model evaluation.",
    ),
    AgentDefinition(
        id="mathematics",
        # 0.3.0: computation tools (Day 13); 0.4.0: ODE simulation (Day 14);
        # 0.5.0: algebraic model evaluation for missions' independent calculations
        version="0.5.0",
        tools=(
            "science.evaluate_model",
            "math.simplify",
            "math.substitute",
            "math.equivalent",
            "math.solve",
            "math.differentiate",
            "math.integrate",
            "math.limit",
            "math.series",
            "math.matrix",
            "science.numerical",
            "science.simulate_ode",
        ),
        name="Mathematics Agent",
        description="Mathematical formulation, equation analysis, computational requirements.",
        responsibilities=(
            "Extract expressions, variables and given quantities verbatim",
            "Formulate what must be solved or proved",
            "State computational requirements (symbolic/numeric) without solving",
        ),
        task_categories=("mathematics",),
        model_task=TaskCategory.MATH_SCIENCE,
        required_context=("objective",),
        inputs=(_OBJ, _UP),
        outputs=(
            IOField(name="formulation", description="what is to be solved, with expressions"),
            IOField(name="computational_requirements", description="methods/tools needed"),
        ),
        behaviours={
            "mathematical_formulation": "partial",
            "equation_analysis": "partial",
            "computational_requirements": "partial",
            "symbolic_computation": "partial",
            "numerical_simulation": "partial",
        },
        status="partial",
        status_note=_NOTE + "Recognised requests (EN/AR rules) are proposed to the math.* "
        "tools, which compute in a limited worker after Guardian allows them; the agent itself "
        "computes nothing and reports each result with its verification status.",
    ),
    AgentDefinition(
        id="engineering",
        # 0.3.0: engineering analysis tools (Day 15); 0.4.0: concept investigations (Day 19);
        # 0.5.0: concept model assistance and research tasks (Day 19.1; applying model
        # proposals and starting research stay user-only in the service);
        # 0.6.0: parametric design tools (Day 20; values attributed to the user, a measurement
        # or a manufacturer stay user-only in the service);
        # 0.7.0: geometry tools (Day 21; dimension values stay user-only in the service: the
        # agent binds dimensions to design parameters or leaves them unknown);
        # 0.8.0: Reality Engine solver runs and inspection for missions (creating a scene
        # stays user-only in the service: an agent never supplies dimensions)
        version="0.8.0",
        tools=(
            "reality.simulate",
            "reality.inspect",
            "reality.state",
            "file.read",
            "document.extract",
            "engineering.analyze",
            "engineering.inspect",
            "engineering.verify",
            "concepts.create",
            "concepts.decompose",
            "concepts.generate_architectures",
            "concepts.evaluate",
            "concepts.plan_prototype",
            "concepts.inspect",
            "concepts.report",
            "concepts.assist",
            "concepts.research",
            "design.create",
            "design.update",
            "design.generate",
            "design.evaluate",
            "design.sensitivity",
            "design.optimize",
            "design.verify",
            "design.inspect",
            "design.report",
            "geometry.create",
            "geometry.update",
            "geometry.check",
            "geometry.export",
            "geometry.inspect",
            "geometry.status",
            "geometry.sync",
            "geometry.report",
        ),
        name="Engineering Agent",
        description="Requirements analysis, technical constraints, design evaluation.",
        responsibilities=(
            "List requirements (must/should) and quantified constraints",
            "Evaluate design options against the constraints",
            "Flag risks and missing requirements",
        ),
        task_categories=("engineering",),
        model_task=TaskCategory.REASONING,
        required_context=("objective", "project_memory", "upstream_results"),
        inputs=(_OBJ, _UP),
        outputs=(
            IOField(name="requirements", description="requirements and constraints"),
            IOField(name="design_evaluation", description="criteria and option assessment"),
        ),
        behaviours={
            "requirements_analysis": "partial",
            "technical_constraints": "partial",
            "design_evaluation": "partial",
            "engineering_analysis": "partial",
            "concept_investigation": "partial",
            "geometry_modelling": "partial",
        },
        status="partial",
        status_note=_NOTE + "Recognised requests for a built-in template (EN/AR rules) are "
        "proposed to engineering.analyze, whose calculations and simulations are Guardian-checked "
        "tool calls; the agent computes nothing and never states that a design is feasible.",
    ),
    AgentDefinition(
        id="programming",
        version="0.2.0",  # 0.2.0: programming intelligence tools (Day 16)
        tools=(
            "file.read",
            "file.search",
            "file.list",
            "file.metadata",
            "programming.inspect_project",
            "programming.analyze_code",
            "programming.diagnose",
            "programming.propose_patch",
            "programming.validate_patch",
            "programming.verify",
        ),
        name="Programming Agent",
        description="Codebase analysis, implementation planning, debugging and test proposals.",
        responsibilities=(
            "Identify files, components, errors and languages mentioned",
            "Request static project inspection, code analysis and diagnosis through tools",
            "Propose implementation steps and patches (never applied)",
            "Request verification and propose the tests that would confirm a change",
            "Report limitations: nothing is executed or reproduced",
        ),
        task_categories=("programming",),
        model_task=TaskCategory.PROGRAMMING,
        required_context=("objective", "project_memory", "upstream_results"),
        inputs=(_OBJ, _UP),
        outputs=(
            IOField(name="code_analysis", description="what the request touches"),
            IOField(name="implementation_plan", description="proposed steps, not executed"),
            IOField(name="test_proposals", description="how to verify the change"),
        ),
        behaviours={
            "codebase_analysis": "partial",
            "implementation_planning": "partial",
            "debugging_and_testing_proposals": "partial",
            "code_reading": "partial",
            "patch_proposals": "partial",
        },
        status="partial",
        status_note=_NOTE + "Recognised requests (EN/AR rules) are proposed to the "
        "programming.* tools, which read the workspace statically after Guardian allows them; "
        "nothing is executed, reproduced or written. Applying a patch is a user-only action.",
    ),
    AgentDefinition(
        id="data_analysis",
        version="0.4.0",  # 0.3.0: computation tools (Day 13); 0.4.0: ODE simulation (Day 14)
        tools=(
            "document.extract",
            "file.read",
            "science.statistics",
            "science.numerical",
            "science.simulate_ode",
        ),
        name="Data Analysis Agent",
        description="Dataset understanding, statistical requirements, pattern identification.",
        responsibilities=(
            "Identify datasets, variables and measures mentioned",
            "State the statistical analyses that would answer the question",
            "Describe patterns to look for, without inventing data",
        ),
        task_categories=("data_analysis",),
        model_task=TaskCategory.REASONING,
        required_context=("objective",),
        inputs=(_OBJ, _UP),
        outputs=(
            IOField(name="dataset_understanding", description="data and variables involved"),
            IOField(name="analysis_requirements", description="statistics needed"),
        ),
        behaviours={
            "dataset_understanding": "partial",
            "statistical_analysis_requirements": "partial",
            "pattern_identification": "planned",
            "statistical_computation": "partial",
        },
        status="partial",
        status_note=_NOTE + "Explicit number lists in the objective can be summarised with "
        "science.statistics (descriptive, with inference only when SciPy is installed); "
        "datasets are not loaded from files yet.",
    ),
    AgentDefinition(
        id="scientific_critic",
        version="0.1.0",
        tools=("discovery.critique", "discovery.causal_analysis", "discovery.compare_hypotheses"),
        name="Scientific Critic Agent",
        description="Independently challenges conclusions, hypotheses and causal claims.",
        responsibilities=(
            "Challenge upstream conclusions instead of restating them",
            "Detect unsupported conclusions, logical errors and unstated assumptions",
            "Flag causal claims made from association, overconfidence and novelty claims",
            "Name alternative explanations and the evidence that is missing",
        ),
        task_categories=("critique",),
        model_task=TaskCategory.REASONING,
        required_context=("objective", "upstream_results"),
        inputs=(_OBJ, _UP),
        outputs=(
            IOField(
                name="criticisms",
                description="structured criticism of upstream claims (empty when none found)",
                required=False,
            ),
            IOField(name="assessment", description="overall verdict of the critique"),
        ),
        permissions=("memory.read",),
        behaviours={
            "unsupported_conclusion_detection": "implemented",
            "causal_overreach_detection": "implemented",
            "overconfidence_detection": "implemented",
            "alternative_explanations": "partial",
            "logical_error_detection": "partial",
        },
        status="partial",
        status_note="Deterministic critique rules (vector.discovery.critic) over the upstream "
        "findings and the objective's assertions; it judges how claims are supported, not "
        "whether they are true. Runs after the scientific agent (Day 18).",
        depends_on=("vector.discovery.critic",),
    ),
    AgentDefinition(
        id="planning",
        name="Planning Agent",
        description="Structured task planning through the existing Planning Engine.",
        responsibilities=("Produce a validated plan DAG proposal via the Planning Engine",),
        task_categories=("planning",),
        model_task=TaskCategory.REASONING,
        required_context=("objective", "reasoning_result", "upstream_results"),
        inputs=(_OBJ, _UP),
        outputs=(IOField(name="plan", description="plan.v0 proposal (never executed)"),),
        behaviours={"structured_task_planning": "implemented"},
        status="partial",
        status_note="Uses the Planning Engine's rules templates (Day 8); plans are proposals.",
        depends_on=("vector.planning",),
    ),
    AgentDefinition(
        id="verification",
        version="0.4.0",  # 0.3.0: computation tools (Day 13); 0.4.0: ODE simulation (Day 14)
        name="Verification Agent",
        kind="verifier",
        description="Checks results for consistency, evidence, constraints and gaps.",
        responsibilities=(
            "Check required outputs and acceptance criteria",
            "Validate that claims carry evidence",
            "Check findings against the objective's stated constraints",
            "Detect missing information and contradictions",
        ),
        task_categories=("verification",),
        model_task=TaskCategory.REASONING,
        required_context=("objective", "upstream_results"),
        inputs=(_OBJ, IOField(name="upstream_results", description="results to verify")),
        outputs=(
            IOField(name="verdict", description="accepted, needs_review or rejected"),
            IOField(name="issues", description="problems found", required=False),
        ),
        permissions=("memory.read",),
        behaviours={
            "result_consistency": "implemented",
            "evidence_validation": "implemented",
            "constraint_checking": "partial",
            "missing_information_detection": "implemented",
            "computation_status_checking": "implemented",
            "simulation_status_checking": "implemented",
        },
        status="partial",
        status_note="Deterministic checks of structure, evidence and agreement; it does not "
        "judge whether a claim is true.",
    ),
    AgentDefinition(
        id="coordinator",
        name="Coordinator Agent",
        version="0.3.0",  # 0.3.0: computation and simulation reporting (Day 14)
        kind="coordinator",
        description="Delegation, dependency management and result consolidation.",
        responsibilities=(
            "Select only the relevant specialists from the registry",
            "Create assignments and dependencies, enforce order and limits",
            "Collect results, request verification, consolidate without manufacturing consensus",
        ),
        task_categories=("coordination",),
        model_task=TaskCategory.REASONING,
        required_context=("objective", "registry"),
        inputs=(_OBJ,),
        outputs=(IOField(name="report", description="consolidation report"),),
        permissions=("memory.read",),
        behaviours={
            "delegation": "implemented",
            "dependency_management": "implemented",
            "result_consolidation": "implemented",
            "computation_reporting": "implemented",
        },
        status="implemented",
        status_note="Deterministic coordination; it never calls a model itself. The run report "
        "lists every computation and simulation proposed by the agents with its verification "
        "status (Day 14).",
    ),
)
