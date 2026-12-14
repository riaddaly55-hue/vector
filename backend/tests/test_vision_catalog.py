"""The master requirement catalog stays valid and its generated documents stay current."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import ModuleType

import pytest

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts/vision/catalog.py"


@pytest.fixture(scope="module")
def catalog() -> ModuleType:
    spec = importlib.util.spec_from_file_location("vision_catalog", SCRIPT)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules["vision_catalog"] = mod
    spec.loader.exec_module(mod)
    return mod


def test_catalog_is_valid_and_generated_docs_are_current(catalog: ModuleType) -> None:
    outputs = catalog.build()  # raises CatalogError on any invalid entry
    for path, text in outputs.items():
        assert path.exists(), f"missing {path}; run scripts/vision/catalog.py"
        assert path.read_text("utf-8") == text, f"stale {path}; run scripts/vision/catalog.py"


def test_no_requirement_claims_production_or_real_model_verification(catalog: ModuleType) -> None:
    reqs, _, _ = catalog.load()
    by_id = {r["id"]: r for r in reqs}
    # Nothing is production-ready. Real-model runs exist (planner runs 10/12, Coordinator in the
    # collaboration demo) but most model paths are still mock-verified, so the proof stays partial.
    assert all(r["m"] < 4 for r in reqs)
    proof = by_id["product.proof.realmodel"]
    assert proof["m"] <= 2
    assert "mocks only" in proof["gap"]
    # Owner decisions: smart glasses and final interface/animation work stay deferred.
    for rid in ("platform.release.glasses", "identity.orb.motion", "ui.hud.final"):
        assert by_id[rid]["sched"] == "deferred"


def test_validator_rejects_bad_entries(catalog: ModuleType) -> None:
    reqs, graph, reg_ids = catalog.load()
    bad = dict(reqs[0], id=reqs[1]["id"], reg=["no.such.capability"], ev=["no/such/path"])
    with pytest.raises(catalog.CatalogError) as err:
        catalog.validate([*reqs, bad], graph, reg_ids)
    msg = str(err.value)
    assert "duplicate id" in msg
    assert "unknown registry id" in msg
    assert "evidence path does not exist" in msg
    cyclic = dict(graph, **{"core.understand": ["core.verify"]})
    with pytest.raises(catalog.CatalogError, match="cycle"):
        catalog.validate(reqs, cyclic, reg_ids)


def test_metrics_are_weighted_and_exclude_na(catalog: ModuleType) -> None:
    items = [
        {"w": 3, "m": 4, "i": 4, "v": 4, "p": 4, "s": "na"},
        {"w": 1, "m": 0, "i": 0, "v": 0, "p": 0, "s": 0},
    ]
    m = catalog.metrics(items)
    assert m["implementation"] == pytest.approx(0.75)
    assert m["readiness"] == pytest.approx(0.75)  # na security does not cap the first item
    assert m["cov2"] == pytest.approx(0.75)
