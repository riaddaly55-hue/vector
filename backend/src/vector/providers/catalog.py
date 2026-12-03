"""Model catalog: what models exist and what they can do. Selection lives in the Router."""

from __future__ import annotations

import threading
from importlib import resources
from pathlib import Path
from typing import Any

import yaml
from pydantic import ValidationError

from vector.kernel.errors import RegistryError
from vector.providers.types import ModelInfo


class ModelCatalog:
    def __init__(self, static: list[ModelInfo]) -> None:
        self._static = {(m.provider, m.id): m for m in static}
        self._discovered: dict[str, dict[str, ModelInfo]] = {}
        self._lock = threading.Lock()

    @classmethod
    def load(cls, path: Path | None = None) -> ModelCatalog:
        if path is None:
            text = resources.files("vector.config").joinpath("models.yaml").read_text("utf-8")
        else:
            text = path.read_text("utf-8")
        data: Any = yaml.safe_load(text) or {}
        items = data.get("models", []) if isinstance(data, dict) else None
        if not isinstance(items, list):
            raise RegistryError("models.yaml must contain a 'models' list")
        try:
            models = [ModelInfo(**{**item, "source": "catalog"}) for item in items]
        except (TypeError, ValidationError) as exc:
            raise RegistryError(f"invalid model catalog: {exc}") from exc
        keys = [(m.provider, m.id) for m in models]
        if len(keys) != len(set(keys)):
            raise RegistryError("duplicate model in catalog")
        return cls(models)

    def merge_discovered(self, provider: str, models: list[ModelInfo]) -> None:
        """Replace the discovered set for ``provider`` (static metadata is kept as fallback)."""
        with self._lock:
            self._discovered[provider] = {m.id: m for m in models}

    def _merged(self, static: ModelInfo | None, found: ModelInfo | None) -> ModelInfo:
        if static is None:
            assert found is not None
            return found
        if found is None:
            return static
        # Discovered values win where the provider reported them; pricing stays catalog-only.
        update = {
            k: v
            for k, v in found.model_dump(exclude={"pricing", "source"}).items()
            if v not in (None, {}, "")
        }
        return static.model_copy(update={**update, "source": "discovered"})

    def list(self, provider: str | None = None) -> list[ModelInfo]:
        with self._lock:
            keys = set(self._static) | {
                (p, m) for p, found in self._discovered.items() for m in found
            }
            out = [
                self._merged(self._static.get(k), self._discovered.get(k[0], {}).get(k[1]))
                for k in keys
                if provider is None or k[0] == provider
            ]
        return sorted(out, key=lambda m: (m.provider, m.id))

    def get(self, provider: str, model: str) -> ModelInfo | None:
        with self._lock:
            static = self._static.get((provider, model))
            found = self._discovered.get(provider, {}).get(model)
        if static is None and found is None:
            return None
        return self._merged(static, found)
