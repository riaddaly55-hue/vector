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
    def load(cls, path: Path | None = None, *, local_path: Path | None = None) -> ModelCatalog:
        """Load the shipped catalog, then the owner's ``models.local.yaml`` if it exists.

        Local entries override or extend shipped ones field by field; their capability
        claims replace shipped claims for the same role. Every claim still needs evidence.
        """
        if path is None:
            text = resources.files("vector.config").joinpath("models.yaml").read_text("utf-8")
        else:
            text = path.read_text("utf-8")
        models = {(m.provider, m.id): m for m in _parse(text, "models.yaml")}
        if local_path is not None and local_path.is_file():
            for item in _items(local_path.read_text("utf-8"), local_path.name):
                key = (str(item.get("provider")), str(item.get("id")))
                base = models.get(key)
                try:
                    if base is None:
                        models[key] = ModelInfo(**{**item, "source": "catalog"})
                        continue
                    claims = {c.role: c for c in base.capabilities}
                    extra = ModelInfo(**{**item, "source": "catalog"})
                    claims.update({c.role: c for c in extra.capabilities})
                    update = {k: getattr(extra, k) for k in item if k not in {"capabilities"}}
                    merged = {**base.model_dump(), **update, "capabilities": tuple(claims.values())}
                    models[key] = ModelInfo(**merged)
                except (TypeError, ValidationError) as exc:
                    raise RegistryError(f"invalid entry in {local_path.name}: {exc}") from exc
        return cls(list(models.values()))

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


def _items(text: str, name: str) -> list[dict[str, Any]]:
    data: Any = yaml.safe_load(text) or {}
    items = data.get("models", []) if isinstance(data, dict) else None
    if not isinstance(items, list) or not all(isinstance(i, dict) for i in items):
        raise RegistryError(f"{name} must contain a 'models' list of mappings")
    return items


def _parse(text: str, name: str) -> list[ModelInfo]:
    try:
        models = [ModelInfo(**{**item, "source": "catalog"}) for item in _items(text, name)]
    except (TypeError, ValidationError) as exc:
        raise RegistryError(f"invalid model catalog {name}: {exc}") from exc
    keys = [(m.provider, m.id) for m in models]
    if len(keys) != len(set(keys)):
        raise RegistryError(f"duplicate model in {name}")
    return models
