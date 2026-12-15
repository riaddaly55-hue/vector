"""Smart-home tools: ``home.list``, ``home.status`` and ``home.command`` (docs/smart-home.md).

Every device command is a ``home.command`` execution through the ToolService: schema
validation, validation against the device's capabilities (in the scope resolver, so an invalid
command is refused before Guardian is even asked), Guardian decision, the owner's approval when
Guardian asks, execution, read-back verification, persistence and audit.

Guardian capabilities resolved per call (see ``HomeService.command_scopes``):

* ``home.control`` (R1) ``<adapter>:<device>`` — always;
* ``home.control_sensitive`` (R4, always approval) — real devices; high-risk classes even on
  the simulator;
* ``home.automation`` (R4) — actions of a stored automation;
* ``net.fetch`` (R2) on the hub host — Home Assistant calls.

Reads (``home.list``, ``home.status``) need ``home.read`` (R0) plus ``net.fetch`` on the hub host
when they contact Home Assistant.

``WebClientTransport`` carries Home Assistant requests over the gateway's ``WebClient`` rules
(URL validation, address pinning, SSRF checks) and only to a host on the client's allowlist.
"""

from __future__ import annotations

import http.client
import ssl
from typing import Annotated, Any, Literal

from pydantic import Field, SecretStr

from vector.home import (
    Command,
    HomeAssistantAdapter,
    HomeError,
    HomeService,
    HomeStore,
    HttpResponse,
    VirtualHome,
)
from vector.home.adapters import HomeAdapter
from vector.home.model import ID_PATTERN, Action
from vector.kernel.config import Settings
from vector.persistence import Database
from vector.tools.base import Args, Out, Tool, ToolContext, define
from vector.tools.models import Limits, ToolError
from vector.tools.net import NetPolicy, WebClient

LIST, STATUS, COMMAND = "home.list", "home.status", "home.command"
MAX_BODY = 4_000_000


def _tool_error(exc: HomeError) -> ToolError:
    return ToolError(exc.code, exc.message, status=exc.status, **exc.detail)


# ---- transport ---------------------------------------------------------------------------


class WebClientTransport:
    """HTTP for the Home Assistant adapter over ``WebClient``'s validation and pinning.

    Only hosts on the client's allowlist (``NetPolicy.allowed_hosts`` or ``only_hosts``) are
    contacted; redirects are refused (a token must never follow one); bodies are bounded."""

    def __init__(self, web: WebClient, *, timeout_s: float = 10.0) -> None:
        self.web = web
        self.timeout_s = timeout_s

    def _allowlisted(self, host: str) -> bool:
        p = self.web.policy
        return host in p.allowed_hosts or (p.only_hosts is not None and host in p.only_hosts)

    def request(
        self, method: str, url: str, *, headers: dict[str, str], body: bytes | None = None
    ) -> HttpResponse:
        try:
            target = self.web.validate(url)
        except ToolError as exc:
            raise HomeError(exc.code, exc.message, status=502) from None
        if not self._allowlisted(target.host):
            raise HomeError(
                "host_not_allowed",
                f"{target.host} is not on the allowlist for the smart-home hub",
                status=403,
            )
        conn = self.web._connection(target, self.timeout_s)
        try:
            conn.request(
                method,
                target.path,
                body=body,
                headers={
                    **headers,
                    "User-Agent": "VECTOR-home/0.1",
                    "Accept-Encoding": "identity",
                    "Connection": "close",
                },
            )
            resp = conn.getresponse()
            if 300 <= resp.status < 400:
                raise HomeError("redirect_refused", "the hub answered with a redirect", status=502)
            data = resp.read(MAX_BODY + 1)
            if len(data) > MAX_BODY:
                raise HomeError("response_too_large", "the hub's response is too large", status=502)
            ctype = (resp.getheader("Content-Type") or "").split(";", 1)[0].strip().lower()
            return HttpResponse(resp.status, ctype, data)
        except TimeoutError:
            raise HomeError("timeout", "the hub did not answer in time", status=504) from None
        except ssl.SSLError as exc:
            raise HomeError("tls_error", f"TLS failure: {exc.reason}", status=502) from None
        except (http.client.HTTPException, OSError) as exc:
            raise HomeError(
                "unreachable", f"the hub could not be reached ({type(exc).__name__})", status=502
            ) from None
        finally:
            conn.close()


# ---- wiring ------------------------------------------------------------------------------


def build_home(
    settings: Settings, db: Database, *, audit: Any = None, web: WebClient | None = None
) -> HomeService:
    """The home service from settings. Settings read (all optional, see docs/smart-home.md):
    ``home_simulator_enabled`` (default True), ``home_assistant_url`` and the secret
    ``home_assistant_token`` (environment or the encrypted vault). The hub's host is the only
    host its client may reach (an explicit allowlist of one)."""
    adapters: list[HomeAdapter] = []
    if getattr(settings, "home_simulator_enabled", True):
        adapters.append(VirtualHome())
    url: str | None = getattr(settings, "home_assistant_url", None)
    token: SecretStr | None = getattr(settings, "home_assistant_token", None)
    if url and token is not None:
        from urllib.parse import urlsplit

        host = (urlsplit(url).hostname or "").lower()
        client = web or WebClient(NetPolicy(allowed_hosts=frozenset({host}), timeout_s=10.0))
        adapters.append(HomeAssistantAdapter(url, token, WebClientTransport(client)))
    service = HomeService(HomeStore(db), adapters, audit=audit)
    service.bootstrap()
    return service


# ---- tools -------------------------------------------------------------------------------


class ListArgs(Args):
    refresh: bool = False  # discover devices from the adapters (contacts a real hub)
    adapter: Literal["simulator", "home_assistant"] | None = None


class StatusArgs(Args):
    device_ids: list[Annotated[str, Field(pattern=ID_PATTERN)]] = Field(min_length=1, max_length=20)


class CommandArgs(Args):
    device_id: str = Field(pattern=ID_PATTERN)
    action: Action
    value: float | None = None
    automation_id: str | None = Field(default=None, pattern=r"^auto-[a-f0-9]{8,32}$")


class ListOut(Out):
    simulated: bool
    simulation_notice: str | None = None
    refreshed: dict[str, Any] = Field(default_factory=dict)
    rooms: list[dict[str, Any]]
    devices: list[dict[str, Any]]
    adapters: list[dict[str, Any]]


class StatusOut(Out):
    simulated: bool
    simulation_notice: str | None = None
    devices: list[dict[str, Any]]


class CommandOut(Out):
    simulated: bool
    simulation_notice: str | None = None
    device: dict[str, Any]
    adapter: str
    real: bool
    command: dict[str, Any]
    before: dict[str, Any]
    after: dict[str, Any]
    verification: Literal["verified", "unverified"]
    verification_detail: str
    verification_attempts: int
    automation_id: str | None = None


def home_tools(service: HomeService) -> list[Tool]:
    """The three smart-home tools bound to ``service`` (register them in the ToolRegistry)."""

    def health(_ctx: ToolContext) -> tuple[str, list[str]]:
        if not service.adapters:
            return "unavailable", ["no smart-home adapter is configured"]
        return "available", [
            f"{a.name}{' (simulator)' if a.simulated else ''}" for a in service.adapters.values()
        ]

    def names(out: Any) -> list[str]:
        devs = getattr(out, "devices", None) or [getattr(out, "device", {})]
        return [str((d.get("device") or d).get("name", "")) for d in devs if isinstance(d, dict)]

    # -- home.list
    async def run_list(a: ListArgs, ctx: ToolContext) -> Out:
        refreshed: dict[str, Any] = {}
        try:
            if a.refresh:
                refreshed = await service.refresh(a.adapter)
            listing = service.list_devices()
        except HomeError as exc:
            raise _tool_error(exc) from None
        return ListOut(refreshed=refreshed, **listing)

    def list_scopes(a: ListArgs, ctx: ToolContext) -> list[tuple[str, str | None]]:
        if not a.refresh:
            return [("home.read", "registry")]
        caps: list[tuple[str, str | None]] = [("home.read", "registry")]
        for name in [a.adapter] if a.adapter else sorted(service.adapters):
            ad = service.adapters.get(name or "")
            host = ad.network_host() if ad else None
            if host:
                caps.append(("net.fetch", host))
        return caps

    # -- home.status
    async def run_status(a: StatusArgs, ctx: ToolContext) -> Out:
        try:
            items = await service.status(a.device_ids)
        except HomeError as exc:
            raise _tool_error(exc) from None
        sim = any(i["simulated"] for i in items)
        return StatusOut(
            simulated=sim,
            simulation_notice=items[0]["device"].get("simulation_notice") if sim else None,
            devices=items,
        )

    def status_scopes(a: StatusArgs, ctx: ToolContext) -> list[tuple[str, str | None]]:
        try:
            return service.read_scopes(a.device_ids, refresh=False)
        except HomeError as exc:
            raise _tool_error(exc) from None

    # -- home.command
    async def run_command(a: CommandArgs, ctx: ToolContext) -> Out:
        try:
            result = await service.execute_command(
                a.device_id,
                Command(action=a.action, value=a.value),
                execution_id=ctx.execution_id,
                actor=ctx.actor,
                automation_id=a.automation_id,
            )
        except HomeError as exc:
            raise _tool_error(exc) from None
        return CommandOut(**result)

    def command_scopes(a: CommandArgs, ctx: ToolContext) -> list[tuple[str, str | None]]:
        try:
            cmd = Command(action=a.action, value=a.value)
            if a.automation_id is not None:
                auto = service.automation(a.automation_id)
                if not any(x.device_id == a.device_id and x.command == cmd for x in auto.actions):
                    raise HomeError(
                        "not_in_automation",
                        "this command is not an action of the named automation",
                        status=422,
                    )
            return service.command_scopes(a.device_id, cmd, a.automation_id)
        except HomeError as exc:
            raise _tool_error(exc) from None

    limits = Limits(max_output_bytes=1_000_000)
    return [
        Tool(
            define(
                id=LIST,
                name="List smart-home devices",
                description="The device registry (rooms, devices, capabilities, safety class, "
                "last stored state). With refresh=true the adapters are asked for their devices "
                "(a real hub is contacted: net.fetch on its host).",
                input_model=ListArgs,
                output_model=ListOut,
                capabilities=("home.read",),
                risk=0,
                side_effect="network_read",
                documentation="Reads only. Simulator devices are marked simulated=true with a "
                "notice. Device names reported by a hub are untrusted data.",
                permissions=("refresh=true contacts a real hub: needs net.fetch on its host",),
                category="home",
                status="implemented",
                limits=limits,
            ),
            ListArgs,
            ListOut,
            run_list,
            list_scopes,
            lambda a, out: ("tool", "home:registry", None, names(out)),
            health,
        ),
        Tool(
            define(
                id=STATUS,
                name="Read smart-home device state",
                description="Read the live state of up to 20 devices from their adapters and "
                "record it in the state history.",
                input_model=StatusArgs,
                output_model=StatusOut,
                capabilities=("home.read",),
                risk=0,
                side_effect="network_read",
                documentation="Reads only; a real hub is contacted (net.fetch on its host).",
                permissions=("a real hub is contacted: needs net.fetch on its host",),
                category="home",
                status="implemented",
                limits=limits,
            ),
            StatusArgs,
            StatusOut,
            run_status,
            status_scopes,
            lambda a, out: ("tool", "home:" + ",".join(a.device_ids)[:200], None, names(out)),
            health,
        ),
        Tool(
            define(
                id=COMMAND,
                name="Control a smart-home device",
                description="Send one validated command (turn_on, turn_off, set_brightness, "
                "set_setpoint, lock, unlock, set_position, open, close) to one device, then read "
                "it back and report verified or unverified.",
                input_model=CommandArgs,
                output_model=CommandOut,
                capabilities=("home.control",),
                risk=1,
                side_effect="device_control",
                idempotent=False,
                timeout_s=30.0,
                documentation="Every real device and every high-risk device class (locks, "
                "heating, covers, switches, appliances) adds home.control_sensitive (R4): "
                "Guardian always asks the owner. Actions of an automation add home.automation "
                "(R4). Only low-risk simulator devices (lights) can run without an approval, "
                "within the actor's autonomy.",
                permissions=(
                    "real devices and high-risk device classes always need the owner's approval",
                    "automation actions always need the owner's approval",
                ),
                category="home",
                status="implemented",
                limits=limits,
            ),
            CommandArgs,
            CommandOut,
            run_command,
            command_scopes,
            lambda a, out: ("tool", f"home:{a.device_id}", None, names(out)),
            health,
        ),
    ]
