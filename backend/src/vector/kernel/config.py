"""Configuration and environment management.

Precedence (highest first):
  1. Explicit keyword arguments to ``load_settings``
  2. Environment variables (``VECTOR_*``)
  3. ``.env`` file in the working directory
  4. Profile YAML (``vector/config/profiles/<profile>.yaml``)
  5. Field defaults

Secrets are never stored here; they belong to the Guardian secrets vault.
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
from pydantic import Field, ValidationError, field_validator, model_validator
from pydantic.fields import FieldInfo
from pydantic_settings import (
    BaseSettings,
    PydanticBaseSettingsSource,
    SettingsConfigDict,
)

from vector.kernel.errors import ConfigError

PROFILES = ("edge-lite", "edge-offline", "hybrid", "cloud-full", "portable", "preview", "test")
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
        return {k: v for k, v in self._data.items() if k in self.settings_cls.model_fields}


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="VECTOR_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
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

    # Cost governance — enforced by the Model Router (Phase 04).
    budget_monthly_usd: float = Field(default=30.0, ge=0)
    budget_daily_usd: float = Field(default=2.0, ge=0)

    # Guardian file-system scopes. Empty -> <data_dir>/workspace.
    workspace_roots: list[Path] = Field(default_factory=list)
    approval_ttl_seconds: int = Field(default=900, ge=30, le=86_400)

    # Administrative operations over HTTP (resolving approvals, future config changes).
    # Disabled in the `preview` profile so a forwarded preview is observe-only.
    admin_actions_enabled: bool = True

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

    @model_validator(mode="after")
    def _network_safety(self) -> Settings:
        if not self.allow_remote and not _is_loopback(self.host):
            raise ValueError(
                f"host {self.host!r} is not a loopback address; set VECTOR_ALLOW_REMOTE=true "
                "only behind an authenticated reverse proxy"
            )
        if self.budget_daily_usd > self.budget_monthly_usd:
            raise ValueError("budget_daily_usd cannot exceed budget_monthly_usd")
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
