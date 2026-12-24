"""Forge operations, one module per capability. Each module exposes ``OPS``."""

from __future__ import annotations

from vector.forge.catalog import Operation

REGISTRY: list[Operation] = []


def _collect() -> None:
    from vector.forge.ops import (
        board,
        cad,
        circuit,
        design,
        fea,
        firmware,
        making,
        multibody,
        optics,
        optimize,
        toolpaths,
    )

    solids = (cad, making, toolpaths, fea, optimize, design, multibody, optics)
    for module in (*solids, circuit, board, firmware):
        REGISTRY.extend(module.OPS)


_collect()
