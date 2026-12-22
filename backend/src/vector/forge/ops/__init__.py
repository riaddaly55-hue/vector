"""Forge operations, one module per capability. Each module exposes ``OPS``."""

from __future__ import annotations

from vector.forge.catalog import Operation

REGISTRY: list[Operation] = []


def _collect() -> None:
    from vector.forge.ops import cad, fea, multibody, optimize

    for module in (cad, fea, optimize, multibody):
        REGISTRY.extend(module.OPS)


_collect()
