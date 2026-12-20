"""Provider registry: which providers are configured, and their last known health."""

from __future__ import annotations

import threading
from typing import Any

import httpx

from vector.kernel.config import Settings
from vector.providers.base import Provider, Sleep
from vector.providers.errors import ErrorKind, ProviderError
from vector.providers.types import HealthStatus

# Known provider slots and how each is configured (shown when a slot is not configured).
KNOWN: dict[str, dict[str, Any]] = {
    "anthropic": {
        "kind": "anthropic",
        "local": False,
        "configure": "set VECTOR_ANTHROPIC_API_KEY (Anthropic API key; billed per token, "
        "not covered by Claude Pro/Max subscriptions)",
    },
    "openai_compat": {
        "kind": "openai_compatible",
        "local": False,
        "configure": "set VECTOR_OPENAI_COMPAT_BASE_URL and, if required, "
        "VECTOR_OPENAI_COMPAT_API_KEY (ChatGPT subscriptions do not include API "
        "access)",
    },
    "gemini": {
        "kind": "gemini",
        "local": False,
        "configure": "set GEMINI_API_KEY (Google AI Studio key) in the git-ignored .env; "
        "add 'gemini' to VECTOR_ROUTER_FREE_TIER_PROVIDERS to authorize its free tier",
    },
    "ollama": {
        "kind": "ollama",
        "local": True,
        "configure": "install and start Ollama, then set VECTOR_OLLAMA_ENABLED=true",
    },
}


class ProviderRegistry:
    def __init__(self) -> None:
        self._providers: dict[str, Provider] = {}
        self._health: dict[str, HealthStatus] = {}
        self._lock = threading.Lock()

    @classmethod
    def from_settings(
        cls,
        settings: Settings,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
        sleep: Sleep | None = None,
    ) -> ProviderRegistry:
        """Build adapters for configured providers. Makes no network calls."""
        from vector.providers.adapters.anthropic import AnthropicProvider
        from vector.providers.adapters.gemini import GeminiProvider
        from vector.providers.adapters.ollama import OllamaProvider
        from vector.providers.adapters.openai_compat import OpenAICompatibleProvider

        common: dict[str, Any] = {
            "timeout_s": settings.provider_timeout_s,
            "max_retries": settings.provider_max_retries,
            "transport": transport,
        }
        if sleep is not None:
            common["sleep"] = sleep
        registry = cls()
        if settings.anthropic_api_key is not None:
            registry.register(
                AnthropicProvider(
                    base_url=settings.anthropic_base_url,
                    secret=settings.anthropic_api_key,
                    **common,
                )
            )
        if settings.openai_compat_base_url:
            registry.register(
                OpenAICompatibleProvider(
                    base_url=settings.openai_compat_base_url,
                    secret=settings.openai_compat_api_key,
                    **common,
                )
            )
        if settings.gemini_api_key is not None:
            registry.register(
                GeminiProvider(
                    base_url=settings.gemini_base_url,
                    secret=settings.gemini_api_key,
                    **common,
                )
            )
        if settings.ollama_enabled:
            registry.register(OllamaProvider(base_url=settings.ollama_base_url, **common))
        return registry

    def register(self, provider: Provider) -> None:
        with self._lock:
            if provider.id in self._providers:
                raise ValueError(f"provider {provider.id!r} already registered")
            self._providers[provider.id] = provider

    async def unregister(self, provider_id: str) -> None:
        with self._lock:
            provider = self._providers.pop(provider_id, None)
            self._health.pop(provider_id, None)
        if provider is not None:
            await provider.aclose()

    def get(self, provider_id: str) -> Provider:
        with self._lock:
            provider = self._providers.get(provider_id)
        if provider is None:
            hint = KNOWN.get(provider_id, {}).get("configure", "unknown provider")
            raise ProviderError(
                ErrorKind.NOT_CONFIGURED, f"not configured: {hint}", provider=provider_id
            )
        return provider

    def ids(self) -> list[str]:
        with self._lock:
            return sorted(self._providers)

    def last_health(self, provider_id: str) -> HealthStatus | None:
        """The result of the last explicit health check (no network call)."""
        with self._lock:
            return self._health.get(provider_id)

    async def check(self, provider_id: str) -> HealthStatus:
        status = await self.get(provider_id).health()
        with self._lock:
            self._health[provider_id] = status
        return status

    def describe(self) -> list[dict[str, Any]]:
        """Every known slot plus any custom provider; never includes secrets."""
        with self._lock:
            providers = dict(self._providers)
            health = dict(self._health)
        out = []
        for pid in sorted(set(KNOWN) | set(providers)):
            if pid in providers:
                info = {**providers[pid].describe(), "configured": True}
                last = health.get(pid)
                info["health"] = (
                    last.model_dump(mode="json")
                    if last
                    else {"provider": pid, "state": "unknown", "detail": "not checked yet"}
                )
            else:
                known = KNOWN[pid]
                info = {
                    "id": pid,
                    "kind": known["kind"],
                    "local": known["local"],
                    "configured": False,
                    "configure": known["configure"],
                    "health": {"provider": pid, "state": "unconfigured", "detail": ""},
                }
            out.append(info)
        return out

    async def aclose(self) -> None:
        with self._lock:
            providers = list(self._providers.values())
        for provider in providers:
            await provider.aclose()
