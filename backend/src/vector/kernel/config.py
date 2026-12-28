"""Configuration and environment management.

Precedence (highest first):
  1. Explicit keyword arguments to ``load_settings``
  2. Environment variables (``VECTOR_*``)
  3. ``.env`` file in the working directory
  4. Profile YAML (``vector/config/profiles/<profile>.yaml``)
  5. Field defaults

Secrets are never read from profile YAML. Until the Guardian secrets vault exists (Phase 14),
provider API keys come only from environment variables or the private ``.env`` file and are
held as ``SecretStr`` (masked in repr, dumps and logs).
"""

from __future__ import annotations

import contextlib
import ipaddress
import os
import re
from functools import cached_property
from importlib import resources
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import (
    AliasChoices,
    Field,
    SecretStr,
    ValidationError,
    field_validator,
    model_validator,
)
from pydantic.fields import FieldInfo
from pydantic_settings import (
    BaseSettings,
    PydanticBaseSettingsSource,
    SettingsConfigDict,
)

from vector.kernel.errors import ConfigError

# Credentials: accepted from environment / .env only, never from committed profile files.
SECRET_FIELDS = frozenset(
    {
        "anthropic_api_key",
        "openai_compat_api_key",
        "gemini_api_key",
        "web_proxy_username",
        "web_proxy_password",
        "home_assistant_token",
    }
)

PROFILES = (
    "edge-lite",
    "edge-offline",
    "hybrid",
    "cloud-full",
    "portable",
    "preview",
    "try",
    "test",
)
DEFAULT_PROFILE = "edge-lite"
DEFAULT_PORT = 8765


def _default_data_dir() -> Path:
    base = os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local" / "share")
    return Path(base) / "vector"


def load_profile_yaml(profile: str) -> dict[str, Any]:
    """Return the defaults stored for ``profile``. Unknown profiles are an error."""
    if profile not in PROFILES:
        raise ConfigError(f"Unknown profile {profile!r}. Valid profiles: {', '.join(PROFILES)}")
    ref = resources.files("vector.config").joinpath("profiles", f"{profile}.yaml")
    if not ref.is_file():
        return {}
    data = yaml.safe_load(ref.read_text(encoding="utf-8")) or {}
    if not isinstance(data, dict):
        raise ConfigError(f"Profile {profile!r} must be a mapping")
    return data


class _ProfileSource(PydanticBaseSettingsSource):
    """Settings source that reads the selected profile's YAML defaults."""

    def __init__(self, settings_cls: type[BaseSettings], profile: str) -> None:
        super().__init__(settings_cls)
        self._data = load_profile_yaml(profile)

    def get_field_value(self, field: FieldInfo, field_name: str) -> tuple[Any, str, bool]:
        return self._data.get(field_name), field_name, False

    def __call__(self) -> dict[str, Any]:
        return {
            k: v
            for k, v in self._data.items()
            if k in self.settings_cls.model_fields and k not in SECRET_FIELDS
        }


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="VECTOR_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        populate_by_name=True,
        frozen=True,
    )

    profile: str = DEFAULT_PROFILE
    environment: Literal["development", "production", "test"] = "development"

    data_dir: Path = Field(default_factory=_default_data_dir)
    host: str = "127.0.0.1"
    port: int = Field(default=DEFAULT_PORT, ge=1024, le=65535)
    allow_remote: bool = False
    extra_allowed_hosts: list[str] = Field(default_factory=list)
    extra_allowed_origins: list[str] = Field(default_factory=list)

    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"
    log_json: bool = False

    frontend_dist: Path | None = None

    # Resource governance (Chromebook-first defaults).
    max_heavy_jobs: int = Field(default=1, ge=1, le=64)

    # Cost governance — enforced by the Model Router before every request (ADR-0017).
    # Paid spending is OFF until the owner turns it on; budgets only matter once it is.
    paid_spending_enabled: bool = False
    budget_monthly_usd: float = Field(default=30.0, ge=0)
    budget_daily_usd: float = Field(default=2.0, ge=0)
    budget_per_request_usd: float = Field(default=0.25, ge=0)
    max_output_tokens_cap: int = Field(default=8192, ge=1, le=200_000)
    # A model without a sourced price is never treated as free. "block" (default) refuses
    # it; "allow" needs paid spending on AND a daily request quota for such requests.
    unknown_pricing_policy: Literal["block", "allow"] = "block"
    unknown_pricing_daily_requests: int = Field(default=0, ge=0, le=10_000)

    # Model Router preferences. Personal data only leaves the machine for providers listed
    # in router_personal_providers (default: none, so personal data stays local).
    router_preferred_providers: list[str] = Field(default_factory=list)
    router_personal_providers: list[str] = Field(default_factory=list)
    router_excluded_models: list[str] = Field(default_factory=list)  # "provider/model"
    router_failure_ttl_s: int = Field(default=120, ge=0, le=3600)
    # Remote providers whose FREE tier the owner has authorized, and the exact models
    # ("provider/model") it covers. Only a listed model of a listed provider (with no sourced
    # price) is eligible at zero cost, labelled "owner_free_tier": a new or fallback model of the
    # same provider is never assumed free (if billing were ever turned on for the provider's
    # project it could be billed). A quota error (429) cools that model down and the Router
    # falls back to the next listed model, then the local model.
    router_free_tier_providers: list[str] = Field(default_factory=list)
    router_free_tier_models: list[str] = Field(default_factory=list)
    # Local inference: largest local model (billions of parameters) the router may pick.
    # None -> derived from detected hardware (0 when local inference is not feasible).
    local_model_max_params_b: float | None = Field(default=None, ge=0, le=1000)

    # Guardian file-system scopes. Empty -> <data_dir>/workspace.
    workspace_roots: list[Path] = Field(default_factory=list)
    approval_ttl_seconds: int = Field(default=900, ge=30, le=86_400)

    # Administrative operations over HTTP (resolving approvals, future config changes).
    # Disabled in the `preview` profile so a forwarded preview is observe-only.
    admin_actions_enabled: bool = True

    # AI providers (Phase 04 adapters). Nothing is contacted until a provider is configured
    # AND a request or an explicit health check is made; startup never calls a provider.
    anthropic_api_key: SecretStr | None = None
    anthropic_base_url: str = "https://api.anthropic.com"
    openai_compat_api_key: SecretStr | None = None
    openai_compat_base_url: str | None = None  # e.g. https://openrouter.ai/api/v1
    # Google Gemini (OpenAI-compatible endpoint). Accepted as GEMINI_API_KEY too, so the key
    # can live in a git-ignored .env under its usual name. Registering it calls nothing.
    gemini_api_key: SecretStr | None = Field(
        default=None, validation_alias=AliasChoices("VECTOR_GEMINI_API_KEY", "GEMINI_API_KEY")
    )
    gemini_base_url: str = "https://generativelanguage.googleapis.com/v1beta/openai"
    ollama_enabled: bool = False  # optional local provider; models are never auto-launched
    ollama_base_url: str = "http://127.0.0.1:11434"
    # An OpenAI-compatible endpoint is only treated as local (free, private) when the owner
    # says so AND its URL is a loopback address. It is never assumed.
    openai_compat_is_local: bool = False
    provider_timeout_s: float = Field(default=120.0, ge=1.0, le=900.0)
    provider_max_retries: int = Field(default=2, ge=0, le=5)

    # Core Intelligence Engine (Phase 03). Chat invokes models, so the observe-only preview
    # profile turns it off.
    chat_enabled: bool = True

    # Tools Ecosystem (Phase 07). Executing tools (file writes, outbound requests) is off in
    # the observe-only preview profile. Web tools connect directly unless a proxy is set below.
    tools_enabled: bool = True
    web_tools_enabled: bool = True
    # Scientific computing tools (Day 13): structured operations in a resource-limited worker
    # process. "low_memory" halves the worker's address space and shrinks input limits for
    # the 4 GB Chromebook. The optional packages (extras: symbolic, numerical, units) decide
    # which operations are available; nothing is installed at runtime.
    compute_enabled: bool = True
    compute_profile: Literal["standard", "low_memory"] = "standard"
    # Engineering forge (Directive #4): CAD, FEA and solver jobs in an isolated worker; the
    # CAD/meshing engines come from the optional 'forge' extra. Artifacts live under
    # <data_dir>/artifacts/forge.
    forge_enabled: bool = True
    # Keep forge workers started ahead of the next job (engines imported, the design in use
    # built once) so studio rebuilds skip the start-up. They start with the studio or the first
    # job and stop after 10 idle minutes. Same isolation; costs up to 0.7 GB each, one or two of
    # them. Not set: on where the computer has two processors and 8 GB of memory.
    forge_warm_worker: bool | None = None
    # Optional owner-run SearXNG-compatible endpoint for web.search (free, no key). Its host
    # is the only private/loopback host the web tools may reach.
    search_backend_url: str | None = None
    # Free, key-less scholarly APIs the owner allows (subset of: openalex, arxiv). Empty by
    # default: no scholarly provider is contacted unless listed here.
    scholarly_providers: list[Literal["openalex", "arxiv"]] = Field(default_factory=list)
    # Optional HTTP proxy for the web tools (Day 12.5, docs/tools.md "Proxy"). Off unless the
    # owner sets web_proxy_url or opts in to the standard HTTPS_PROXY/NO_PROXY variables.
    # Only http://host:port; HTTPS destinations use a CONNECT tunnel with end-to-end TLS.
    # Credentials come only from VECTOR_WEB_PROXY_USERNAME/PASSWORD (env or .env), never
    # from the URL or a profile file.
    web_proxy_url: str | None = None
    web_proxy_from_env: bool = False
    web_proxy_username: SecretStr | None = None
    web_proxy_password: SecretStr | None = None
    # smart home (docs/smart-home.md): the labelled virtual home, and an optional Home Assistant hub
    home_simulator_enabled: bool = True
    home_assistant_url: str | None = None
    home_assistant_token: SecretStr | None = None
    web_proxy_no_proxy: list[str] = Field(default_factory=list)
    # Let the proxy resolve host names when this machine cannot. The proxy must then block
    # private, loopback and metadata destinations itself (documented trust assumption).
    web_proxy_remote_dns: bool = False
    # Extra CA bundle, e.g. for a TLS-inspecting proxy that the owner trusts.
    web_proxy_ca_file: str | None = None
    # Strict destination allowlist for the web tools (exact host names, HTTPS on 443 only).
    # None = the normal policy (any public destination). Used by the live validation command.
    web_only_hosts: list[str] | None = None

    # Research Engine (Phase 08). Starting research runs tool proposals and (in model mode)
    # model calls, so the observe-only preview profile turns it off; reading stays available.
    research_enabled: bool = True
    # Model planning of engine missions (Supervisor Directive #1): when on, a request no rule
    # recogniser matched but that names engine work is planned by a model into validated tool
    # calls. Off by default; planning_providers rank first (e.g. ["gemini"]) and the router
    # falls back to any other eligible model (the local one) when they are unavailable.
    core_model_planning: bool = False
    # Owner decision (Directive #2): the Research agent may run the public, read-only
    # scholarly search (R2) without asking each time. Audited per use (rule standing_grant)
    # and shown in the plan; set False to have every search ask again.
    research_agent_search_grant: bool = True
    core_planning_providers: list[str] = Field(default_factory=list)
    # per planning call; a local CPU model may need several minutes for a long tool catalogue
    core_planning_timeout_s: float = Field(default=180.0, ge=5.0, le=900.0)
    # hidden reasoning for planning calls on models with a switch; None = the model's default
    core_planning_thinking: bool | None = None
    # chat answer budget; the router only picks models whose output limit covers it, so the
    # default fits small local models; the try profile (Gemini, hidden reasoning) raises it
    core_max_output_tokens: int = Field(default=1024, ge=1, le=200_000)
    core_stream_idle_timeout_s: float = Field(default=60.0, ge=1.0, le=900.0)
    core_task_timeout_s: float = Field(default=300.0, ge=5.0, le=3600.0)
    core_history_messages: int = Field(default=40, ge=0, le=500)
    chat_max_concurrent_per_connection: int = Field(default=4, ge=1, le=32)

    # Voice (Phase C Day 3). Needs the optional ``voice`` extra and the pinned model files
    # (scripts/voice/fetch_voice_models.py); without them the status reports what is missing and
    # no other voice or recognizer is substituted. The microphone opens only on an explicit user
    # action in the browser; audio is never stored and never leaves this machine.
    voice_enabled: bool = True
    voice_models_dir: Path | None = None  # None -> <data_dir>/models/voice
    voice_stt_model: str = "Systran/faster-whisper-small"
    voice_stt_arabic_model: str | None = None  # an Arabic-only model for Arabic turns (optional)
    voice_wake_model: str = "Systran/faster-whisper-base"
    voice_wake_phrases: list[str] = Field(default_factory=lambda: ["vector", "فيكتور"])
    voice_tts_speed: float = Field(default=1.05, ge=0.7, le=2.0)
    voice_tts_steps: int = Field(default=8, ge=1, le=32)
    voice_threads: int = Field(default=2, ge=1, le=16)
    voice_end_silence_ms: int = Field(default=800, ge=300, le=3000)

    # Camera perception (Phase C Day 5, ADR-0026). The camera starts only on an explicit user
    # action in the browser, which runs the detectors locally; only structured observations (no
    # frames) reach the gateway, kept in memory for ``perception_observation_ttl_s``.
    perception_enabled: bool = True
    perception_models_dir: Path | None = None  # None -> <data_dir>/models/perception
    perception_observation_ttl_s: float = Field(default=600.0, ge=10.0, le=3600.0)
    perception_request_timeout_s: float = Field(default=60.0, ge=5.0, le=300.0)
    voice_idle_unload_s: int = Field(default=300, ge=0, le=86_400)
    voice_verify_models: bool = True  # SHA-256 of every model file before its first load
    voice_min_free_mb: int = Field(default=900, ge=0, le=65_536)
    # There is no cloud speech adapter. If one is ever added it stays refused unless this is
    # switched on deliberately; nothing sends audio off the machine today.
    voice_allow_cloud_audio: bool = False

    # Semantic memory retrieval. Needs numpy, onnxruntime and tokenizers (the ``voice`` extra) and
    # the pinned embedding model (scripts/memory/embedding-models.lock.json). Without them memory
    # retrieval stays lexical and its capabilities say why. Embeddings run on this machine only.
    memory_semantic: bool = True
    memory_models_dir: Path | None = None  # None -> <data_dir>/models/embeddings
    memory_semantic_floor: float = Field(default=0.80, ge=0.5, le=0.99)

    # Accept the GitHub Codespaces port-forwarding hostname for this codespace only.
    # Codespaces forwarded ports are private (GitHub login required) unless made public.
    trust_codespaces_proxy: bool = False

    @classmethod
    def settings_customise_sources(
        cls,
        settings_cls: type[BaseSettings],
        init_settings: PydanticBaseSettingsSource,
        env_settings: PydanticBaseSettingsSource,
        dotenv_settings: PydanticBaseSettingsSource,
        file_secret_settings: PydanticBaseSettingsSource,
    ) -> tuple[PydanticBaseSettingsSource, ...]:
        init_kwargs: dict[str, Any] = getattr(init_settings, "init_kwargs", {}) or {}
        profile = str(
            init_kwargs.get("profile") or os.environ.get("VECTOR_PROFILE") or DEFAULT_PROFILE
        )
        return (
            init_settings,
            env_settings,
            dotenv_settings,
            _ProfileSource(settings_cls, profile),
        )

    @field_validator("profile")
    @classmethod
    def _known_profile(cls, value: str) -> str:
        if value not in PROFILES:
            raise ValueError(f"unknown profile {value!r}")
        return value

    @field_validator("data_dir", "frontend_dist", mode="before")
    @classmethod
    def _expand(cls, value: Any) -> Any:
        if isinstance(value, str) and value:
            return Path(os.path.expandvars(value)).expanduser()
        return value

    @field_validator("web_proxy_url")
    @classmethod
    def _safe_proxy_url(cls, value: str | None) -> str | None:
        if not value:
            return None
        from urllib.parse import urlsplit

        parts = urlsplit(value.strip())
        # never repeat the value: it could contain credentials
        if parts.username or parts.password:
            raise ValueError(
                "web_proxy_url must not contain credentials; use VECTOR_WEB_PROXY_USERNAME "
                "and VECTOR_WEB_PROXY_PASSWORD"
            )
        if parts.scheme.lower() != "http":
            raise ValueError("web_proxy_url must be http://host:port (CONNECT tunnelling)")
        try:
            port = parts.port
        except ValueError:
            port = None
        if not parts.hostname or port is None or parts.path not in ("", "/") or parts.query:
            raise ValueError("web_proxy_url must be http://host:port")
        return value.strip()

    @field_validator("web_only_hosts")
    @classmethod
    def _strict_hosts(cls, value: list[str] | None) -> list[str] | None:
        if value is None:
            return None
        from vector.kernel.hosts import canonical_host

        hosts = []
        for raw in value:
            host = canonical_host(raw.strip())
            if host is None:
                raise ValueError(
                    "web_only_hosts entries must be plain DNS host names (no IP, port, scheme "
                    "or wildcard)"
                )
            hosts.append(host)
        if not hosts:
            raise ValueError("web_only_hosts must not be empty (use null to disable)")
        return list(dict.fromkeys(hosts))

    @field_validator("web_proxy_ca_file")
    @classmethod
    def _proxy_ca_exists(cls, value: str | None) -> str | None:
        if not value:
            return None
        path = Path(os.path.expandvars(value)).expanduser()
        if not path.is_file():
            raise ValueError("web_proxy_ca_file does not exist")
        return str(path)

    @field_validator("anthropic_base_url", "openai_compat_base_url", "ollama_base_url")
    @classmethod
    def _safe_provider_url(cls, value: str | None) -> str | None:
        if value is None or value == "":
            return None
        return validate_provider_url(value)

    @model_validator(mode="after")
    def _network_safety(self) -> Settings:
        if not self.allow_remote and not _is_loopback(self.host):
            raise ValueError(
                f"host {self.host!r} is not a loopback address; set VECTOR_ALLOW_REMOTE=true "
                "only behind an authenticated reverse proxy"
            )
        if self.budget_daily_usd > self.budget_monthly_usd:
            raise ValueError("budget_daily_usd cannot exceed budget_monthly_usd")
        if self.budget_per_request_usd > self.budget_daily_usd:
            raise ValueError("budget_per_request_usd cannot exceed budget_daily_usd")
        if self.unknown_pricing_policy == "allow" and self.unknown_pricing_daily_requests < 1:
            raise ValueError(
                "unknown_pricing_policy=allow needs unknown_pricing_daily_requests >= 1"
            )
        if self.openai_compat_is_local:
            from urllib.parse import urlsplit

            host = urlsplit(self.openai_compat_base_url or "").hostname or ""
            if not _is_loopback(host):
                raise ValueError("openai_compat_is_local requires a loopback base URL")
        return self

    # ---- derived values -------------------------------------------------
    @cached_property
    def resolved_workspace_roots(self) -> tuple[Path, ...]:
        roots = self.workspace_roots or [self.data_dir / "workspace"]
        return tuple(Path(r).expanduser().resolve() for r in roots)

    def codespaces_host(self) -> str | None:
        """``<codespace>-<port>.<domain>`` when running in Codespaces and trusted."""
        if not self.trust_codespaces_proxy:
            return None
        name = os.environ.get("CODESPACE_NAME", "")
        domain = os.environ.get("GITHUB_CODESPACES_PORT_FORWARDING_DOMAIN", "")
        valid = re.fullmatch(r"[a-z0-9][a-z0-9-]{0,99}", name) and re.fullmatch(
            r"[a-z0-9.-]{3,253}", domain
        )
        return f"{name}-{self.port}.{domain}" if valid else None

    @cached_property
    def allowed_hosts(self) -> tuple[str, ...]:
        # penguin.linux.test is how ChromeOS reaches the default Crostini container.
        base = ["127.0.0.1", "localhost", "[::1]", "penguin.linux.test"]
        cs = self.codespaces_host()
        return tuple(dict.fromkeys(base + ([cs] if cs else []) + self.extra_allowed_hosts))

    @cached_property
    def allowed_origins(self) -> tuple[str, ...]:
        origins = []
        for host in self.allowed_hosts:
            origins.append(f"http://{host}:{self.port}")
            origins.append(f"http://{host}:5173")  # Vite dev server (proxied)
        cs = self.codespaces_host()
        if cs:
            origins.append(f"https://{cs}")
        return tuple(dict.fromkeys(origins + self.extra_allowed_origins))

    def ensure_directories(self) -> None:
        """Create the data directory tree with private permissions."""
        for path in (self.data_dir, *self.resolved_workspace_roots):
            path.mkdir(parents=True, exist_ok=True)
        # chmod can fail on exFAT USB drives (portable mode); that is tolerated.
        with contextlib.suppress(OSError):
            self.data_dir.chmod(0o700)


def validate_provider_url(value: str) -> str:
    """Credentials may only travel over HTTPS, except to this machine (e.g. Ollama)."""
    from urllib.parse import urlsplit

    parts = urlsplit(value.strip())
    if parts.scheme not in {"http", "https"} or not parts.hostname:
        raise ValueError(f"provider URL must be http(s)://host[...], got {value!r}")
    if parts.username or parts.password:
        raise ValueError("provider URL must not embed credentials")
    if parts.query or parts.fragment:
        raise ValueError("provider URL must not have a query or fragment")
    if parts.scheme == "http" and not _is_loopback(parts.hostname):
        raise ValueError("plain http is only allowed for loopback provider URLs; use https")
    return value.strip().rstrip("/")


def is_loopback_host(host: str) -> bool:
    return _is_loopback(host)


def _is_loopback(host: str) -> bool:
    if host in {"localhost", "penguin.linux.test"}:
        return True
    try:
        return ipaddress.ip_address(host.strip("[]")).is_loopback
    except ValueError:
        return False


def load_settings(**overrides: Any) -> Settings:
    """Build validated settings, converting validation failures to ``ConfigError``."""
    try:
        return Settings(**overrides)
    except ValidationError as exc:
        raise ConfigError(f"Invalid configuration:\n{exc}") from exc
