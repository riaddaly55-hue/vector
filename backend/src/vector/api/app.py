"""FastAPI application factory."""

from __future__ import annotations

import asyncio
import contextlib
import logging
import os
import ssl
import threading
import time
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated, Any, Literal
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Query, Request, WebSocket
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from starlette.websockets import WebSocketDisconnect

from vector import __version__
from vector.api import agents as agent_routes
from vector.api import calculations, data
from vector.api import chat as chat_routes
from vector.api import concepts as concept_routes
from vector.api import design as design_routes
from vector.api import discovery as discovery_routes
from vector.api import earth as earth_routes
from vector.api import engineering as engineering_routes
from vector.api import engines as engine_routes
from vector.api import feasibility as feasibility_routes
from vector.api import flight as flight_routes
from vector.api import forge as forge_routes
from vector.api import geometry as geometry_routes
from vector.api import home as home_routes
from vector.api import knowledge as knowledge_routes
from vector.api import lab as lab_routes
from vector.api import memory as memory_routes
from vector.api import missions as mission_routes
from vector.api import models as model_routes
from vector.api import owner as owner_routes
from vector.api import perception as perception_routes
from vector.api import planruns as planrun_routes
from vector.api import plans as plan_routes
from vector.api import programming as programming_routes
from vector.api import project_board as board_routes
from vector.api import reality as reality_routes
from vector.api import reasoning as reasoning_routes
from vector.api import research as research_routes
from vector.api import routing as routing_routes
from vector.api import science as science_routes
from vector.api import simulation_domains as simulation_domain_routes
from vector.api import simulations as simulation_routes
from vector.api import spatial as spatial_routes
from vector.api import telemetry as telemetry_routes
from vector.api import tools as tool_routes
from vector.api import twin as twin_routes
from vector.api import vault as vault_routes
from vector.api import voice as voice_routes
from vector.api.auth import load_or_create_token, tokens_match
from vector.api.security import GatewaySecurityMiddleware
from vector.core import CoreConfig, CoreEngine
from vector.core.toolplanner import ToolPlanner
from vector.earth import EarthService
from vector.forge import ask as studio_ask
from vector.guardian import (
    USER,
    ActionRequest,
    Actor,
    ActorKind,
    AuditLog,
    CapabilityRequest,
    Guardian,
    PermissionDenied,
)
from vector.guardian.models import CAPABILITIES, Risk
from vector.guardian.vault import VAULT_FILENAME, SecretsVault
from vector.jobs import JobQueue, Worker
from vector.kernel import persona
from vector.kernel.capabilities import MATURITY_LABELS, CapabilityRegistry
from vector.kernel.config import Settings
from vector.kernel.events import EventBus
from vector.kernel.hardware import detect, roomy
from vector.kernel.metrics import MetricsSampler
from vector.knowledge import KnowledgeGraph
from vector.memory import MemoryService
from vector.memory.embeddings import load_embedder
from vector.memory.vector_index import NoEmbeddings, SqliteVectorIndex, VectorIndex
from vector.persistence import DB_FILENAME, ConversationService, Database
from vector.planning import ToolInfo
from vector.providers import (
    Authorizer,
    ModelCatalog,
    ModelClient,
    PersistentUsageSink,
    ProviderRegistry,
)
from vector.research import ResearchEngine
from vector.research.sources import default_providers
from vector.router import LocalityConfig, ModelRouter, RoutingPolicy
from vector.scientific import ComputeEngine, WorkerExecutor
from vector.scientific import profile as compute_profile
from vector.spatial.anchors import AnchorStore
from vector.tools import (
    ComputeService,
    ConceptService,
    DesignService,
    DiscoveryService,
    EngineeringService,
    ForgeService,
    GeometryService,
    NetPolicy,
    PerceptionService,
    ProgrammingService,
    RealityService,
    SearchBackend,
    Summarizer,
    ToolContext,
    ToolRegistry,
    ToolService,
    WebClient,
    Workspace,
    builtin_tools,
)
from vector.tools.earth import earth_fetcher
from vector.tools.home import build_home, home_tools
from vector.tools.lab import Lab
from vector.tools.projects import Projects
from vector.tools.proxy import ProxyConfig, from_environment, parse_proxy_url
from vector.tools.scholarly import PROVIDERS, ScholarlyBackend
from vector.tools.spatial import spatial_tools
from vector.voice.service import VoiceConfig, VoiceService

log = logging.getLogger(__name__)

API = "/api/v1"
WS_PROTOCOL = "vector.v1"
METRICS_INTERVAL_S = 2.0


@dataclass
class AppContext:
    settings: Settings
    bus: EventBus
    guardian: Guardian
    capabilities: CapabilityRegistry
    token: str
    started_at: float
    metrics: MetricsSampler
    db: Database
    conversations: ConversationService
    models: ModelClient
    router: ModelRouter
    core: CoreEngine
    tools: ToolService
    research: ResearchEngine
    voice: VoiceService
    missions: Any = None  # MissionService, created on first use (vector.api.missions)
    vault: Any = None  # SecretsVault (vector.guardian.vault)
    jobs: Any = None  # JobQueue (vector.jobs): durable background work, leased per process
    worker: Any = None  # Worker running queued jobs in this process (started by the lifespan)
    home: Any = None  # HomeService (vector.home): device registry, simulator, HA adapter
    knowledge: Any = None  # KnowledgeGraph (vector.knowledge): derived projection of records
    vault_loaded: tuple[str, ...] = ()  # names this process took from the vault

    async def tools_forge_close(self) -> None:
        """Stop forge background jobs and the spare forge worker."""
        forge = getattr(getattr(self.tools, "base", None), "forge", None)
        if forge is not None:
            await forge.aclose()

    def close(self) -> None:
        self.voice.close()  # loads nothing; releases models a voice session loaded
        WorkerExecutor.kill_all()  # no computation worker outlives the application
        self.db.close()
        self.guardian.audit.close()


def get_ctx(request: Request) -> AppContext:
    ctx: AppContext = request.app.state.ctx
    return ctx


Ctx = Annotated[AppContext, Depends(get_ctx)]


def require_token(request: Request, ctx: Ctx) -> None:
    header = request.headers.get("authorization", "")
    scheme, _, supplied = header.partition(" ")
    if scheme.lower() != "bearer" or not tokens_match(supplied.strip(), ctx.token):
        raise HTTPException(status_code=401, detail="missing or invalid API token")


class ResolveBody(BaseModel):
    approve: bool


def guardian_authorizer(guardian: Guardian, locality: LocalityConfig | None = None) -> Authorizer:
    """Every model call is an R2 action decided by Guardian. A call to a provider that is
    not local (per ``locality``; unknown providers count as external) also requests
    ``model.invoke_external``, so the audit log names every prompt that left the machine.
    """

    def authorize(
        actor: str, provider_id: str, model: str, *, approval_id: str | None = None
    ) -> None:
        kind, _, actor_id = actor.partition(":")
        who = Actor(ActorKind(kind), actor_id or "unknown")
        scope = f"{provider_id}/{model}"
        caps = [CapabilityRequest(name="model.invoke", scope=scope)]
        external = locality is not None and not locality.providers.get(provider_id, (False,))[0]
        if external:
            caps.append(CapabilityRequest(name="model.invoke_external", scope=scope))
        request = ActionRequest(
            tool=f"model:{provider_id}"[:128],
            capabilities=tuple(caps),
            summary=f"invoke {'external ' if external else ''}{scope}"[:500],
        )
        if approval_id is not None:
            # consumes the user's single-use approval for exactly this actor and request;
            # raises PermissionDenied if it is not approved, already used, or for another call
            guardian.permit(who, request, approval_id=approval_id)
            return
        decision = guardian.authorize(who, request)
        if not decision.allowed:
            suffix = f" (approval {decision.approval_id})" if decision.approval_id else ""
            raise PermissionDenied(f"Guardian: {decision.reason}{suffix}")

    return authorize


def planner_agents(agents: Any) -> dict[str, tuple[str, ...]]:
    """Enabled specialist agents and the plannable tools each may run (agent definitions)."""
    from vector.core.toolplan import PLANNER_TOOLS

    out: dict[str, tuple[str, ...]] = {}
    for e in agents.discover(kind="specialist"):
        ts = tuple(t for t in e.definition.tools if t in PLANNER_TOOLS)
        if ts:
            out[e.definition.id] = ts
    return out


def planning_tools() -> dict[str, ToolInfo]:
    """Guardian's capability catalogue as plain data for the planner (which cannot import
    Guardian). No executor implements any of these tools yet, so none is marked available."""
    return {
        name: ToolInfo(
            name=name,
            risk=int(spec.min_risk),
            user_only=spec.user_only,
            description=spec.description,
            implemented=False,
        )
        for name, spec in CAPABILITIES.items()
    }


def web_proxy(settings: Settings) -> ProxyConfig | None:
    """The owner's explicit proxy, or the standard environment variables when the owner opted
    in. ``None`` means direct connections."""

    def secret(v: Any) -> str | None:
        return v.get_secret_value() if v is not None else None

    if settings.web_proxy_url:
        return parse_proxy_url(
            settings.web_proxy_url,
            username=secret(settings.web_proxy_username),
            password=secret(settings.web_proxy_password),
            no_proxy=tuple(settings.web_proxy_no_proxy),
            remote_dns=settings.web_proxy_remote_dns,
        )
    if settings.web_proxy_from_env:
        return from_environment(os.environ, remote_dns=settings.web_proxy_remote_dns)
    return None


def build_tools(
    settings: Settings, db: Database, guardian: Guardian, router: ModelRouter
) -> ToolService:
    """Tool registry + service. The workspace is Guardian's first workspace root; the data
    directory (database, token, audit log) is excluded when it lies inside the workspace."""
    root = settings.resolved_workspace_roots[0]
    data = settings.data_dir.resolve()
    deny = (data,) if data.is_relative_to(root) else ()
    search = None
    allowed: set[str] = set()
    if settings.search_backend_url:
        host = urlsplit(settings.search_backend_url).hostname
        if host:
            allowed.add(host.lower())
    proxy = web_proxy(settings)
    if proxy is not None:
        log.info("web tools use a proxy: %s", proxy.describe())
    if settings.web_only_hosts is not None:
        log.info("web tools restricted to: %s", ", ".join(settings.web_only_hosts))
    tls = ssl.create_default_context()
    if settings.web_proxy_ca_file:
        tls.load_verify_locations(settings.web_proxy_ca_file)
    web = (
        WebClient(
            NetPolicy(
                allowed_hosts=frozenset(allowed),
                only_hosts=(
                    frozenset(settings.web_only_hosts)
                    if settings.web_only_hosts is not None
                    else None
                ),
            ),
            tls=tls,
            proxy=proxy,
        )
        if settings.web_tools_enabled
        else None
    )
    if web is not None and settings.search_backend_url:
        search = SearchBackend(settings.search_backend_url, web)
    scholarly = (
        {
            name: ScholarlyBackend(name, PROVIDERS[name], web)
            for name in settings.scholarly_providers
        }
        if web is not None
        else {}
    )
    registry = ToolRegistry(db)
    for tool in builtin_tools():
        registry.register(tool)
    for tool in spatial_tools(AnchorStore(db)):  # camera geometry + AR anchors (docs/spatial.md)
        registry.register(tool)
    compute = (
        ComputeService(db, ComputeEngine(compute_profile(settings.compute_profile)))
        if settings.compute_enabled
        else None
    )
    engineering = EngineeringService(db)
    programming = ProgrammingService(db)
    discovery = DiscoveryService(db, router=router)
    concepts = ConceptService(db, router=router, research_enabled=settings.research_enabled)
    design = DesignService(db)
    geometry = GeometryService(db)
    reality = RealityService(db)
    lab = Lab(db)
    projects = Projects(db)
    forge = ForgeService(
        settings.data_dir / "artifacts" / "forge",
        enabled=settings.forge_enabled,
        warm=roomy() if settings.forge_warm_worker is None else settings.forge_warm_worker,
    )
    perception = PerceptionService(
        enabled=settings.perception_enabled, ttl_s=settings.perception_observation_ttl_s
    )
    service = ToolService(
        db,
        registry,
        guardian,
        context=ToolContext(
            workspace=Workspace(root, deny=deny),
            web=web,
            search=search,
            scholarly=scholarly,
            summarizer=Summarizer(router),
            compute=compute,
            engineering=engineering,
            programming=programming,
            discovery=discovery,
            concepts=concepts,
            design=design,
            geometry=geometry,
            reality=reality,
            perception=perception,
            earth=EarthService(
                settings.data_dir / "earth" / "cache",
                earth_fetcher(web) if web is not None else None,
            ),
            forge=forge,
            lab=lab,
            projects=projects,
        ),
    )
    engineering.tools = service
    discovery.tools = service
    concepts.tools = service
    design.tools = service
    geometry.tools = service
    lab.tools = service
    projects.tools = service
    return service


def build_memory(settings: Settings, db: Database) -> MemoryService:
    """Memory with semantic retrieval when the local embedding model is installed and verified;
    otherwise lexical retrieval, and the capabilities say why."""
    index: VectorIndex
    if not settings.memory_semantic:
        index = NoEmbeddings("unavailable: switched off (memory_semantic = false)")
    else:
        models_dir = settings.memory_models_dir or (settings.data_dir / "models" / "embeddings")
        embedder, why = load_embedder(models_dir)
        if embedder is None:
            index = NoEmbeddings(why)
        else:
            index = SqliteVectorIndex(settings.data_dir / "memory-vectors.db", embedder)
    log.info("memory semantic retrieval: %s", index.status)
    return MemoryService(db, index=index, semantic_floor=settings.memory_semantic_floor)


MEMORY_INDEX_SYNC = "memory.index_sync"


async def in_daemon_thread(fn: Callable[[], Any], name: str) -> Any:
    """Run blocking ``fn`` off the event loop in a daemon thread, so a long pass never holds up
    shutdown (a cancelled await abandons the thread; its work is idempotent)."""
    loop = asyncio.get_running_loop()
    done: asyncio.Future[Any] = loop.create_future()

    def settle(ok: bool, value: Any) -> None:
        if done.done():
            return
        if ok:
            done.set_result(value)
        else:
            done.set_exception(value)

    def target() -> None:
        try:
            out = fn()
        except Exception as exc:
            loop.call_soon_threadsafe(settle, False, exc)
        else:
            loop.call_soon_threadsafe(settle, True, out)

    threading.Thread(target=target, name=name, daemon=True).start()
    return await done


def memory_index_worker(queue: JobQueue, memory: MemoryService) -> Worker:
    """The gateway's job worker. ``memory.index_sync`` prunes and embeds the semantic index off
    the request path; retrieval stays lexical for rows not yet embedded."""
    worker = Worker(queue)  # two at once, but only one experiment: it never holds up the index

    async def sync(_job: Any) -> dict[str, Any]:
        counts: dict[str, int] = await in_daemon_thread(memory.sync_index, "memory-index")
        log.info("memory vector index synced: %s", counts)
        return dict(counts)

    worker.register(MEMORY_INDEX_SYNC, sync)
    return worker


def build_context(settings: Settings) -> AppContext:
    settings.ensure_directories()
    # Secrets vault: keys the environment did not set are read from the encrypted vault (master
    # key in the OS keyring). The environment always wins; values are never logged.
    vault = SecretsVault(settings.data_dir / VAULT_FILENAME)
    settings, from_vault = vault.apply(settings)
    if from_vault:
        log.info("secrets from the vault: %s", ", ".join(from_vault))
    bus = EventBus()
    audit = AuditLog(settings.data_dir / "audit.db")
    guardian = Guardian(
        audit, bus, settings.resolved_workspace_roots, settings.approval_ttl_seconds
    )
    if settings.research_agent_search_grant:
        guardian.grant_tool(
            Actor(ActorKind.AGENT, "research"),
            "web.search_scholarly",
            Risk.R2,
            by=USER,
            reason="owner decision (Directive #2): public read-only scholarly search",
            scopes=("api.openalex.org",),
        )
    # Opens (creating if needed) and migrates; a pre-migration backup is taken automatically.
    db = Database.open(settings.data_dir / DB_FILENAME)
    # Builds adapters for configured providers only; no network call happens here.
    locality = LocalityConfig.from_settings(settings)
    models = ModelClient(
        ProviderRegistry.from_settings(settings),
        ModelCatalog.load(local_path=settings.data_dir / "models.local.yaml"),
        authorize=guardian_authorizer(guardian, locality),
        usage_sink=PersistentUsageSink(db),
    )
    conversations = ConversationService(db, bus)
    router = ModelRouter(
        client=models,
        store=db,
        policy=RoutingPolicy.from_settings(settings, detect(settings.data_dir)),
        locality=locality,
    )
    core = CoreEngine(
        store=db,
        conversations=conversations,
        router=router,
        locality=locality,
        config=CoreConfig(
            max_output_tokens=settings.core_max_output_tokens,
            stream_idle_timeout_s=settings.core_stream_idle_timeout_s,
            task_timeout_s=settings.core_task_timeout_s,
            history_messages=settings.core_history_messages,
        ),
        bus=bus,
        tools=planning_tools(),
        memory=build_memory(settings, db),
    )
    recovered = core.recover_interrupted()
    if recovered:
        log.warning("marked %d interrupted core task(s) as failed", recovered)
    tools = build_tools(settings, db, guardian, router)
    home_svc = build_home(settings, db, audit=guardian.audit)
    for home_tool in home_tools(home_svc):  # device control: Guardian decides every command
        tools.registry.register(home_tool)
    core.coordinator.tools = tools  # agents propose; the tool service + Guardian decide
    if tools.base.reality is not None:  # modelling requests: reality.create via Guardian
        core.modeling = reality_routes.ToolModelingPort(
            tools, guardian, enabled=settings.tools_enabled
        )
    # engine operations the Core selects itself (maths, ...): through the tool service + Guardian
    core.engines = engine_routes.ToolEnginePort(
        tools, guardian, enabled=settings.tools_enabled, home=home_svc
    )
    core.studio = studio_ask  # words about the model open in the engineering studio
    # a plan run still marked running was cut off by a stop or crash: it can be resumed from
    # its first step without an output (completed steps keep theirs)
    core.planruns.interrupt_running()
    # the owner's personality and behaviour settings shape every model prompt (Directive #7)
    persona.OwnerSettingsStore(db).load()
    if settings.core_model_planning and settings.tools_enabled:
        # engine missions no rule matched: planned by a model, executed via tools + Guardian
        core.toolplanner = ToolPlanner(
            router,
            core.engines,
            preferred_providers=settings.core_planning_providers,
            timeout_s=settings.core_planning_timeout_s,
            thinking=settings.core_planning_thinking,
            # the Coordinator assigns each step to the enabled specialist allowed to run it
            agents=planner_agents(core.agents),
            # a busy provider (rate limit, overload / HTTP 503) is retried after 30 s, then 60 s,
            # before the plan reports "busy" (the router's own rate-limit cool-down is 20 s)
            busy_retry_s=(30.0, 60.0),
        )
    if tools.base.perception is not None:  # camera requests: observations from the browser
        core.perception = perception_routes.ServicePerceptionPort(
            tools.base.perception, wait_s=settings.perception_request_timeout_s
        )
    if tools.base.engineering is not None:
        tools.base.engineering.memory = core.memory  # user-initiated memory references
    if tools.base.programming is not None:
        tools.base.programming.memory = core.memory
    if tools.base.discovery is not None:
        tools.base.discovery.memory = core.memory
    if tools.base.design is not None:
        tools.base.design.memory = core.memory  # user-initiated design memory references
    if tools.base.geometry is not None:
        tools.base.geometry.memory = core.memory  # user-initiated geometry memory references
    if tools.base.projects is not None:
        tools.base.projects.memory = core.memory  # the owner's decisions stay in memory too
    recovered_tools = tools.recover()
    if any(recovered_tools.values()):
        log.warning("tool executions after restart: %s", recovered_tools)
    stale_runs = core.coordinator.recover_interrupted()
    if stale_runs:
        log.warning("marked %d interrupted agent run(s); they can be resumed", stale_runs)
    research = ResearchEngine(
        db,
        tools=tools,
        memory=core.memory,
        coordinator=core.coordinator,
        router=router,
        providers=default_providers(settings.scholarly_providers),
    )
    if tools.base.concepts is not None:
        tools.base.concepts.research = research  # concept research tasks run through it
    if settings.research_enabled:
        tools.base.research = research  # research.start and research.answer
    interrupted = research.recover()
    if interrupted:
        log.warning("marked %d interrupted research run(s); they can be continued", interrupted)
    expired = core.memory.expire()
    if expired:
        log.info("expired %d short-term memory item(s)", expired)
    ctx = AppContext(
        settings=settings,
        bus=bus,
        guardian=guardian,
        capabilities=CapabilityRegistry.load(),
        token=load_or_create_token(settings.data_dir),
        started_at=time.time(),
        metrics=MetricsSampler(),
        db=db,
        conversations=conversations,
        models=models,
        router=router,
        core=core,
        tools=tools,
        research=research,
        voice=VoiceService(VoiceConfig.from_settings(settings)),  # no model loads here
        vault=vault,
        vault_loaded=tuple(from_vault),
        jobs=(jobs := JobQueue(db)),
        worker=memory_index_worker(jobs, core.memory),
    )
    lab_routes.register(ctx.worker, tools)
    research.jobs = ctx.jobs  # research runs are durable jobs (one per research, leased)
    # knowledge graph (ADR-0032): re-projected from research records after each run
    ctx.knowledge = research.knowledge = KnowledgeGraph(db)
    ctx.home = home_svc
    # explicit "mission: ..." requests: steps run as agents through the tool service
    core.missions = mission_routes.CoreMissionPort(lambda: mission_routes.service(ctx))
    return ctx


def create_app(settings: Settings, ctx: AppContext | None = None) -> FastAPI:
    ctx = ctx or build_context(settings)

    async def sample_metrics() -> None:
        # One /proc read every 2 s (~0.1 ms); feeds the HUD activity chart.
        while True:
            ctx.metrics.record()
            await asyncio.sleep(METRICS_INTERVAL_S)

    @contextlib.asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        ctx.guardian.audit.append("system:gateway", "startup", "ok", {"version": __version__})
        ctx.bus.emit("core.state", {"state": "idle"}, "gateway")
        sampler = asyncio.create_task(sample_metrics())
        # reconcile work a previous process left mid-run now, not on the first request
        mission_routes.service(ctx)
        worker_task = None
        if ctx.worker is not None:
            if ctx.core.memory.retriever.index.available:
                # after recovery, so a job a stopped process left running cannot block it
                ctx.jobs.enqueue(MEMORY_INDEX_SYNC, dedup_key=MEMORY_INDEX_SYNC, max_attempts=2)
            worker_task = asyncio.create_task(ctx.worker.run())
        try:
            yield
        finally:
            if worker_task is not None:
                ctx.worker.stop()
                for t in list(ctx.worker.running.values()):
                    t.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await worker_task
                for t in list(ctx.worker.running.values()):
                    with contextlib.suppress(BaseException):
                        await t
            sampler.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await sampler
            if ctx.research is not None:
                await ctx.research.drain()  # background runs end as interrupted, not lost
            await ctx.models.registry.aclose()
            await twin_routes.close_all(app)  # no twin worker outlives the application
            await ctx.tools_forge_close()
            ctx.guardian.audit.append("system:gateway", "shutdown", "ok", {})

    app = FastAPI(
        title="V.E.C.T.O.R.",
        version=__version__,
        lifespan=lifespan,
        docs_url=f"{API}/docs" if settings.environment != "production" else None,
        redoc_url=None,
        openapi_url=f"{API}/openapi.json" if settings.environment != "production" else None,
    )
    app.state.ctx = ctx
    app.add_middleware(
        GatewaySecurityMiddleware,
        allowed_hosts=settings.allowed_hosts,
        allowed_origins=settings.allowed_origins,
    )

    @app.exception_handler(PermissionDenied)
    async def _denied(_: Request, exc: PermissionDenied) -> JSONResponse:
        return JSONResponse(status_code=403, content={"detail": str(exc)})

    @app.exception_handler(RequestValidationError)
    async def _invalid(_: Request, exc: RequestValidationError) -> JSONResponse:
        # The rejected input is not echoed: it may hold NaN, which JSON cannot carry, or a secret.
        keep = [{k: e[k] for k in ("type", "loc", "msg") if k in e} for e in exc.errors()]
        return JSONResponse(status_code=422, content={"detail": jsonable_encoder(keep)})

    data.install_error_handlers(app)
    model_routes.install_error_handlers(app)
    routing_routes.install_error_handlers(app)

    public = APIRouter(prefix=API)
    private = APIRouter(prefix=API, dependencies=[Depends(require_token)])

    @public.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok", "version": __version__}

    @private.get("/system/status")
    def system_status(c: Ctx) -> dict[str, Any]:
        hw = detect(c.settings.data_dir)
        audit = c.guardian.audit.verify()
        return {
            "version": __version__,
            "profile": c.settings.profile,
            "environment": c.settings.environment,
            "admin_actions_enabled": c.settings.admin_actions_enabled,
            "chat_enabled": c.settings.chat_enabled,
            "uptime_s": round(time.time() - c.started_at, 1),
            "hardware": hw.to_dict(),
            "metrics": c.metrics.latest().to_dict(),
            "cpu_history": c.metrics.cpu_history(),
            "guardian": {
                "audit_ok": audit.ok,
                "audit_records": audit.records,
                "pending_approvals": len(c.guardian.pending()),
            },
            "database": _db_summary(c),
            "providers": {
                "configured": c.models.registry.ids(),
                "count": len(c.models.registry.ids()),
            },
            "events": {"subscribers": c.bus.subscriber_count},
            "capabilities": c.capabilities.summary(),
        }

    @private.get("/capabilities")
    def capabilities(c: Ctx) -> dict[str, Any]:
        return {
            "labels": {m.value: label for m, label in MATURITY_LABELS.items()},
            "items": [cap.model_dump(mode="json") for cap in c.capabilities.all()],
        }

    @private.get("/guardian/audit")
    def audit_recent(c: Ctx, limit: Annotated[int, Query(ge=1, le=500)] = 50) -> dict[str, Any]:
        return {"items": [r.__dict__ for r in c.guardian.audit.recent(limit)]}

    @private.get("/guardian/audit/verify")
    def audit_verify(c: Ctx) -> dict[str, Any]:
        return c.guardian.audit.verify().__dict__

    @private.get("/guardian/approvals")
    def approvals(c: Ctx, include: Literal["", "approved"] = "") -> dict[str, Any]:
        # Default: pending requests only. include=approved also lists approved requests that
        # have not been used yet, which the HUD shows as completed (checked) tasks.
        items = c.guardian.open_items() if include == "approved" else c.guardian.pending()
        return {"items": [a.to_dict() for a in items]}

    @private.post("/guardian/approvals/{approval_id}")
    def resolve(approval_id: str, body: ResolveBody, c: Ctx) -> dict[str, Any]:
        # Holding the local API token is what identifies the human user.
        if not c.settings.admin_actions_enabled:
            c.guardian.audit.append(
                "user:owner", "approval.resolve", "denied", {"reason": "admin actions disabled"}
            )
            raise HTTPException(status_code=403, detail="administrative actions are disabled")
        try:
            return c.guardian.resolve(approval_id, body.approve, by=USER).to_dict()
        except KeyError as exc:
            raise HTTPException(status_code=404, detail="approval not found") from exc

    @app.websocket(f"{API}/events")
    async def events(ws: WebSocket, topic: str = "*") -> None:
        # Browsers cannot set headers on WebSockets, and query strings end up in access
        # logs, so the token travels as a subprotocol: ["vector.v1", "token.<token>"].
        c: AppContext = ws.app.state.ctx
        offered = ws.scope.get("subprotocols", [])
        supplied = next((p[6:] for p in offered if p.startswith("token.")), None)
        if WS_PROTOCOL not in offered or not tokens_match(supplied, c.token):
            await ws.close(code=1008, reason="invalid token")
            return
        await ws.accept(subprotocol=WS_PROTOCOL)
        sub = c.bus.subscribe(topic)

        async def until_client_leaves() -> None:
            # The client never sends; reading is how its departure is noticed. Without this the
            # handler waits for the next bus event forever after the tab closes, keeping its
            # subscription and blocking server shutdown.
            while (await ws.receive())["type"] != "websocket.disconnect":
                pass

        gone = asyncio.create_task(until_client_leaves())
        try:
            for event in c.bus.history(topic, limit=20):
                await ws.send_text(event.model_dump_json())
            while True:
                nxt = asyncio.create_task(sub.get())
                await asyncio.wait({nxt, gone}, return_when=asyncio.FIRST_COMPLETED)
                if not nxt.done():
                    nxt.cancel()
                    break
                await ws.send_text(nxt.result().model_dump_json())
        except (WebSocketDisconnect, RuntimeError, asyncio.CancelledError):
            pass
        finally:
            gone.cancel()
            sub.close()

    app.include_router(public)
    app.include_router(private)
    app.include_router(data.build_router(API, [Depends(require_token)]))
    app.include_router(model_routes.build_router(API, [Depends(require_token)]))
    app.include_router(routing_routes.build_router(API, [Depends(require_token)]))
    app.include_router(chat_routes.build_router(API, [Depends(require_token)]))
    app.include_router(reasoning_routes.build_router(API, [Depends(require_token)]))
    app.include_router(plan_routes.build_router(API, [Depends(require_token)]))
    app.include_router(planrun_routes.build_router(API, [Depends(require_token)]))
    app.include_router(owner_routes.build_router(API, [Depends(require_token)]))
    app.include_router(memory_routes.build_router(API, [Depends(require_token)]))
    app.include_router(vault_routes.build_router(API, [Depends(require_token)]))
    app.include_router(agent_routes.build_router(API, [Depends(require_token)]))
    app.include_router(tool_routes.build_router(API, [Depends(require_token)]))
    app.include_router(science_routes.build_router(API, [Depends(require_token)]))
    app.include_router(simulation_routes.build_router(API, [Depends(require_token)]))
    app.include_router(simulation_domain_routes.build_router(API, [Depends(require_token)]))
    app.include_router(engineering_routes.build_router(API, [Depends(require_token)]))
    app.include_router(programming_routes.build_router(API, [Depends(require_token)]))
    app.include_router(discovery_routes.build_router(API, [Depends(require_token)]))
    app.include_router(concept_routes.build_router(API, [Depends(require_token)]))
    app.include_router(design_routes.build_router(API, [Depends(require_token)]))
    app.include_router(geometry_routes.build_router(API, [Depends(require_token)]))
    app.include_router(earth_routes.build_router(API, [Depends(require_token)]))
    app.include_router(forge_routes.build_router(API, [Depends(require_token)]))
    app.include_router(feasibility_routes.build_router(API, [Depends(require_token)]))
    # before the families: its fixed paths would match "/lab/{tool}"
    app.include_router(lab_routes.build_router(API, [Depends(require_token)], ctx.tools.base.lab))
    app.include_router(board_routes.build_router(API, [Depends(require_token)]))
    for family in calculations.FAMILIES:
        app.include_router(calculations.build_router(API, [Depends(require_token)], family))
    app.include_router(flight_routes.build_router(API, [Depends(require_token)]))
    app.include_router(reality_routes.build_router(API, [Depends(require_token)]))
    app.include_router(mission_routes.build_router(API, [Depends(require_token)]))
    app.include_router(perception_routes.build_router(API, [Depends(require_token)]))
    app.include_router(spatial_routes.build_router(API, [Depends(require_token)]))
    app.include_router(research_routes.build_router(API, [Depends(require_token)]))
    app.include_router(knowledge_routes.build_router(API, [Depends(require_token)]))
    app.include_router(home_routes.build_router(API, [Depends(require_token)]))
    app.include_router(voice_routes.build_router(API, [Depends(require_token)]))
    app.add_api_websocket_route(f"{API}/chat", chat_routes.chat_socket)
    app.add_api_websocket_route(f"{API}/twin/ws", twin_routes.twin_socket)
    app.add_api_websocket_route(f"{API}/telemetry/ws", telemetry_routes.view_socket)
    app.add_api_websocket_route(f"{API}/telemetry/device", telemetry_routes.device_socket)
    app.add_api_websocket_route(f"{API}/voice", voice_routes.voice_socket)

    dist = settings.frontend_dist or _default_dist()
    if dist is not None and (dist / "index.html").is_file():
        app.mount("/", StaticFiles(directory=dist, html=True), name="hud")
    else:
        log.info("HUD build not found; serving API only")

    return app


def _db_summary(c: AppContext) -> dict[str, Any]:
    # quick_check would scan the file on every 2-s poll; full checks live on /database/status.
    try:
        status = c.db.migration_status()
        return {"ok": status.up_to_date, "schema_version": status.current}
    except Exception as exc:  # status must render even when the database is unhealthy
        return {"ok": False, "schema_version": None, "detail": type(exc).__name__}


def _default_dist() -> Path | None:
    # backend/src/vector/api/app.py -> repo/frontend/dist
    candidate = Path(__file__).resolve().parents[4] / "frontend" / "dist"
    return candidate if candidate.exists() else None
