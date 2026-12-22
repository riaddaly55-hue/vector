"""Forge operations, one module per capability. Each module exposes ``OPS``."""

from __future__ import annotations

from vector.forge.catalog import Operation

REGISTRY: list[Operation] = []


def _collect() -> None:
    from vector.forge.ops import cad, design, fea, optimize

    for module in (cad, fea, optimize, design):
        REGISTRY.extend(module.OPS)


_collect()
