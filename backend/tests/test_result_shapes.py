"""The planner's result-shape hints must match what the real tools return."""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from vector.core import toolplan as TP
from vector.core.result_shapes import EXAMPLES, RESULT_SHAPES
from vector.kernel.config import load_settings
from vector.scientific import availability as avail

pytestmark = pytest.mark.skipif(
    not (
        avail.installed("sympy")
        and avail.installed("numpy")
        and avail.installed("scipy")
        and avail.installed("pint")
    ),
    reason="needs the scientific extras",
)


def test_every_hint_has_an_example() -> None:
    assert set(RESULT_SHAPES) == set(EXAMPLES)


def test_every_hinted_path_exists_in_a_real_tool_output(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("VECTOR_DATA_DIR", str(tmp_path))
    from vector.api.app import build_context

    ctx = build_context(load_settings(profile="try"))

    async def run_all() -> dict[str, dict]:
        out = {}
        for tid, args in EXAMPLES.items():
            rec = await ctx.tools.submit(tid, args, actor="user:owner", origin={"core": "t"})
            assert rec.status == "completed", (tid, rec.error)
            out[tid] = (rec.result or {}).get("output") or {}
        return out

    outputs = asyncio.run(run_all())
    for tid, items in RESULT_SHAPES.items():
        for path, _ in items:
            TP.lookup({"s1": outputs[tid]}, f"s1.{path}")  # raises RefError with the reason


def test_the_catalogue_carries_the_hints() -> None:
    spec = TP.ToolSpec("science.simulate_structural", "frame solver", {}, {"type": "object"})
    text = TP.catalogue_text([spec])
    assert "result.displacements.n2.uy (keyed by <node id> (not a list)" in text


def test_map_valued_inputs_show_their_value_shape() -> None:
    schema = {
        "type": "object",
        "properties": {
            "quantities": {"type": "object", "additionalProperties": {"$ref": "#/$defs/Q"}}
        },
        "$defs": {
            "Q": {
                "type": "object",
                "properties": {"value": {"type": "number"}, "unit": {"type": "string"}},
                "required": ["value", "unit"],
            }
        },
    }
    assert TP.signature(schema) == "{quantities?: {<name>: {value: number, unit: string}}}"
