"""Dataset pattern discovery (discovery.flow.patterns, scicomp.ops.data). Offline, deterministic.

Statistics are checked against hand-computed values (and SciPy when installed; skipped
otherwise). The end-to-end tests plant ground truth in synthetic data - a linear relation, a
trend, a change point, an anomaly - next to pure-noise columns that must not survive the FDR
and hold-out checks. Tool tests go through the tool service and Guardian.
"""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any

import pytest

from tests.test_tools import make_env
from vector.discovery import ANALYZE_DATASET
from vector.discovery import datastats as ds
from vector.discovery import patternreport as pr
from vector.discovery.datasets import DatasetError, load_table, split_unit
from vector.discovery.hypotheses import LABEL
from vector.discovery.patterns import Options, analyze
from vector.discovery.spec import Dataset
from vector.scientific import availability as avail

HAS_SCIPY = avail.installed("scipy") and avail.installed("numpy")
needs_scipy = pytest.mark.skipif(not HAS_SCIPY, reason="optional extra 'numerical' missing")


# ---- statistics against hand-computed values -----------------------------------------------


def test_pearson_spearman_hand_computed() -> None:
    x, y = [1.0, 2, 3, 4, 5], [2.0, 4, 5, 4, 5]
    # sxy = 6, sxx = 10, syy = 6 -> r = 6 / sqrt(60)
    assert ds.pearson(x, y) == pytest.approx(6 / math.sqrt(60), abs=1e-12)
    # ranks of y with ties: [1, 2.5, 4.5, 2.5, 4.5] -> rho = 7 / sqrt(90)
    assert ds.ranks(y) == [1, 2.5, 4.5, 2.5, 4.5]
    assert ds.spearman(x, y) == pytest.approx(7 / math.sqrt(90), abs=1e-12)
    assert ds.pearson(x, [3.0] * 5) is None


def test_cramers_v_eta_mann_kendall_sen_bh_hand_computed() -> None:
    a = [0] * 10 + [1] * 10
    b = [0] * 7 + [1] * 3 + [0] * 3 + [1] * 7  # expected 5 per cell, chi2 = 4 * 4 / 5 = 3.2
    assert ds.chi2_statistic(a, b) == pytest.approx(3.2)
    assert ds.cramers_v(a, b) == pytest.approx(math.sqrt(3.2 / 20))
    assert ds.cramers_v(a, a) == pytest.approx(1.0)
    # SST = 58, SSB = 54
    assert ds.eta_squared([1, 2, 3, 7, 8, 9], [0, 0, 0, 1, 1, 1]) == pytest.approx(54 / 58)
    mk = ds.mann_kendall([1, 2, 3, 4, 5])
    assert mk["S"] == 10 and mk["var_S"] == pytest.approx(5 * 4 * 15 / 18)
    assert mk["Z"] == pytest.approx(9 / math.sqrt(5 * 4 * 15 / 18))
    assert mk["tau"] == 1.0
    slope, sampled = ds.sen_slope([0, 1, 2, 3], [1, 3, 5, 7.5], ds.rng(1))
    # pairwise slopes 2, 2, 2.1667, 2, 2.25, 2.5 -> median 2.0833...
    assert slope == pytest.approx((2 + 2.1666666666666665) / 2) and not sampled
    q = ds.benjamini_hochberg([0.01, 0.04, 0.03, 0.005])
    assert q == pytest.approx([0.02, 0.04, 0.04, 0.02])
    # robust z: median 3, MAD 1 -> 0.6745 * 97
    assert ds.robust_z([1, 2, 3, 4, 100])[-1] == pytest.approx(0.6745 * 97)
    g = ds.hedges_g([1, 2, 3], [4, 5, 6])  # d = 3, J = 1 - 3 / 15
    assert g == pytest.approx(3 * (1 - 3 / 15))


def test_permutation_test_is_seeded_and_calibrated() -> None:
    rng = ds.rng(3)
    x = [rng.gauss(0, 1) for _ in range(60)]
    y = [0.8 * v + rng.gauss(0, 0.6) for v in x]
    obs = abs(ds.pearson(x, y) or 0)
    p1 = ds.permutation_test(obs, ds.pearson_drawer(x, y, ds.rng(5)), max_permutations=999)
    p2 = ds.permutation_test(obs, ds.pearson_drawer(x, y, ds.rng(5)), max_permutations=999)
    assert p1 == p2 and p1.p == pytest.approx(1 / 1000) and p1.exceedances == 0
    # under the null, p-values are roughly uniform: about 5% below 0.05
    small = 0
    for k in range(200):
        r2 = ds.rng(100 + k)
        u = [r2.gauss(0, 1) for _ in range(30)]
        v = [r2.gauss(0, 1) for _ in range(30)]
        res = ds.permutation_test(
            abs(ds.pearson(u, v) or 0), ds.pearson_drawer(u, v, ds.rng(k)), max_permutations=199
        )
        small += res.p < 0.05
    assert 2 <= small <= 22  # Binomial(200, 0.05): mean 10, far tails excluded
    # sequential stopping: a null statistic stops early with p = e / B
    early = ds.permutation_test(0.0, lambda: 1.0, max_permutations=999)
    assert early.stopped_early and early.permutations == 20 and early.p == 1.0


@needs_scipy
def test_statistics_match_scipy() -> None:
    from scipy import stats  # type: ignore[import-untyped]

    rng = ds.rng(11)
    x = [rng.gauss(0, 1) for _ in range(80)]
    y = [0.3 * v + rng.gauss(0, 1) for v in x]
    yr = [round(v, 1) for v in y]  # ties
    assert ds.pearson(x, y) == pytest.approx(stats.pearsonr(x, y)[0], abs=1e-12)
    assert ds.spearman(x, yr) == pytest.approx(stats.spearmanr(x, yr)[0], abs=1e-12)
    series = [round(0.02 * i + rng.gauss(0, 1), 1) for i in range(60)]
    mk = ds.mann_kendall(series)
    tau_b, _ = stats.kendalltau(list(range(60)), series)
    ties = [series.count(v) for v in set(series)]
    n0, n2 = 60 * 59 / 2, sum(t * (t - 1) / 2 for t in ties)
    assert mk["S"] / math.sqrt(n0 * (n0 - n2)) == pytest.approx(tau_b, abs=1e-12)
    slope, _ = ds.sen_slope(list(range(60)), series, ds.rng(1))
    assert slope == pytest.approx(stats.theilslopes(series, list(range(60)))[0], abs=1e-12)


# ---- loading and profiling ------------------------------------------------------------------


def test_load_csv_types_units_missing() -> None:
    text = (
        "id,when,temp (°C),mass [kg],site,flag\n"
        + "\n".join(
            f'r{i},2024-01-{i + 1:02d},{20 + i * 0.5 if i != 3 else "NA"},"{1000 + i:,}",'
            f"{'AB'[i % 2]},x"
            for i in range(20)
        )
        + "\n"
    )
    t = load_table(text, name="d.csv")
    kinds = {c.name: (c.kind, c.unit) for c in t.columns}
    assert kinds == {
        "id": ("text", None),
        "when": ("datetime", None),
        "temp": ("numeric", "°C"),
        "mass": ("numeric", "kg"),
        "site": ("categorical", None),
        "flag": ("constant", None),
    }
    temp = t.column("temp")
    assert temp is not None and temp.missing == 1 and temp.values[3] is None
    mass = t.column("mass")
    assert mass is not None and mass.values[0] == 1000.0  # "1,000" (quoted) thousands
    assert t.source["format"] == "csv" and len(t.source["sha256"]) == 64
    assert split_unit("speed (m/s)") == ("speed", "m/s") and split_unit("plain") == ("plain", None)


def test_load_json_shapes_semicolon_and_limits() -> None:
    rows = [{"a": i, "b": i * 2.5, "c": "xy"[i % 2]} for i in range(10)]
    for payload in (
        rows,
        {"rows": rows},
        {"columns": {"a": [r["a"] for r in rows], "b": [r["b"] for r in rows]}},
        [["a", "b"], *[[r["a"], r["b"]] for r in rows]],
    ):
        t = load_table(json.dumps(payload))
        assert t.rows == 10 and t.column("b") is not None
        b = t.column("b")
        assert b is not None and b.kind == "numeric" and b.values[2] == 5.0
    semi = "x;y\n" + "\n".join(f"{i},5;{i * 2}" for i in range(6))
    t2 = load_table(semi)
    x = t2.column("x")
    assert t2.source["delimiter"] == ";" and x is not None and x.values[1] == 1.5
    with pytest.raises(DatasetError) as e:
        load_table("a\n1\n", max_bytes=2)
    assert e.value.code == "too_large"
    big = load_table("a,b\n" + "\n".join(f"{i},{i}" for i in range(50)), max_rows=20)
    assert big.rows == 20 and big.source["truncated"] and "first 20" in big.warnings[0]
    with pytest.raises(DatasetError):
        load_table("{not json")
    with pytest.raises(DatasetError):
        load_table('{"a": 1}')


# ---- planted ground truth -------------------------------------------------------------------


def planted(n: int = 240, seed: int = 7) -> str:
    rng = ds.rng(seed)
    out = ["date,temp (C),yield [g],step,noise1,noise2,noise3,noise4,group"]
    for i in range(n):
        temp = rng.gauss(20, 5)
        y = 2.0 * temp + rng.gauss(0, 4)  # population r = 10 / sqrt(116) = 0.928
        step = (5.0 if i >= 150 else 0.0) + rng.gauss(0, 1)  # change point at row index 150
        nz = [rng.gauss(0, 1) for _ in range(4)]
        if i == 77:
            nz[0] = 25.0  # planted anomaly (data row 78)
        g = rng.choice("ABC")
        d = f"2024-{1 + i // 28:02d}-{1 + i % 28:02d}"
        vals = [f"{temp:.4f}", f"{y:.4f}", f"{step:.4f}", *[f"{v:.4f}" for v in nz]]
        out.append(",".join([d, *vals, g]))
    return "\n".join(out) + "\n"


def test_planted_patterns_survive_and_noise_does_not() -> None:
    res = analyze(load_table(planted(), name="planted.csv"))
    found = {(f["measure"], tuple(f["variables"])): f for f in res["findings"]}
    lin = found[("pearson", ("temp", "yield"))]
    lo, hi = lin["ci95_bootstrap"]
    assert lin["effect"] > 0.9 and lo < 10 / math.sqrt(116) < hi
    assert lin["q_bh"] <= 0.05 and lin["holdout"]["replicated"]
    assert ("spearman", ("temp", "yield")) in found
    cp = found[("change_point", ("step",))]
    assert abs(cp["details"]["split_position"] - 150) <= 5
    assert cp["ci95_bootstrap"][0] < 5.0 < cp["ci95_bootstrap"][1]
    tr = found[("trend", ("step",))]
    assert tr["effect"] > 0 and tr["details"]["mann_kendall"]["Z"] > 3
    assert tr["details"]["competing_descriptions"] == [cp["id"]]
    noise = {"noise1", "noise2", "noise3", "noise4", "group"}
    for f in res["findings"]:
        assert not set(f["variables"]) & noise, f
    for t in res["tests"]:
        if set(t["variables"]) <= noise:
            assert t["status"] != "survived"
    assert [a["variable"] for a in res["anomalies"]] == ["noise1"]
    assert res["anomalies"][0]["rows"][0]["row"] == 78
    assert res["method"]["tests"] == len(res["tests"]) and res["method"]["time_column"] == "date"
    assert any("Correlation is not causation" in s for s in res["statements"])
    assert any("Multiple testing" in s for s in res["statements"])
    # ranking by effect strength
    strengths = [f["strength"] for f in res["findings"]]
    assert strengths == sorted(strengths, reverse=True)
    # deterministic: the same seed gives the same result
    again = analyze(load_table(planted(), name="planted.csv"))
    assert again["tests"] == res["tests"] and again["findings"] == res["findings"]


def test_pure_noise_yields_no_findings() -> None:
    rng = ds.rng(2026)
    cols = [f"n{k}" for k in range(8)]
    lines = [",".join([*cols, "g"])]
    for _ in range(200):
        lines.append(",".join([*(f"{rng.gauss(0, 1):.4f}" for _ in cols), rng.choice("xyz")]))
    res = analyze(load_table("\n".join(lines)))
    assert res["findings"] == []
    assert res["status_counts"].get("survived", 0) == 0 and res["method"]["tests"] > 60
    assert any("row order" in w for w in res["warnings"])  # no time column


def test_subgroup_difference_and_categorical_association() -> None:
    rng = ds.rng(5)
    lines = ["dose,arm,outcome,sex"]
    for _ in range(150):
        arm = rng.choice(["control", "treated"])
        sex = rng.choice(["f", "m"])
        dose = rng.gauss(1, 0.2)
        outcome = rng.gauss(10 if arm == "control" else 12, 1.0)
        lines.append(f"{dose:.3f},{arm},{outcome:.3f},{sex}")
    res = analyze(load_table("\n".join(lines)), Options(seed=3))
    eta = next(f for f in res["findings"] if f["measure"] == "eta_squared")
    assert eta["variables"] == ["outcome", "arm"]
    best = eta["details"]["largest_subgroup_difference"]
    assert best["from"] == "control" and best["to"] == "treated"
    assert 1.4 < best["mean_difference"] < 2.6 and best["hedges_g"] > 1
    assert not any("sex" in f["variables"] or "dose" in f["variables"] for f in res["findings"])


def test_min_n_and_resolution() -> None:
    text = "a,b\n" + "\n".join(f"{i},{2 * i + (i % 3)}" for i in range(15))
    res = analyze(load_table(text))
    assert res["tests"] == [] and res["skipped"][0]["reason"].startswith("only 15 complete rows")
    # too few permutations to resolve a BH-significant p: reported, not silently failed
    text = "a,b\n" + "\n".join(f"{i},{2 * i + (i % 3)}" for i in range(60))
    res = analyze(load_table(text), Options(max_permutations=9, max_change_points=0))
    assert res["findings"] == []
    assert "resolution_limited" in res["status_counts"]


def test_hypotheses_and_report() -> None:
    table = load_table(planted(), name="planted.csv")
    out = pr.run(table)
    hyps = out["hypotheses"]
    assert hyps and all(
        h["label"] == LABEL and h["status"] == "proposed" and h["verification"] == "untested"
        for h in hyps
    )
    main = next(h for h in hyps if h["rule"] == "data_pattern_association")
    assert main["variables"] == ["temp", "yield"]
    assert main["predictions"][0] == {
        "kind": "sign",
        "variables": ["temp", "yield"],
        "expected": "positive",
        "statement": "in new data covering both, yield increases as temp increases",
    }
    assert main["evidence"][0]["q_bh"] <= 0.05 and "BH q" in main["statement"]
    group = next(g for g in out["hypothesis_groups"] if g["id"] == main["group"])
    rules = {h["rule"] for h in hyps if h["id"] in group["members"]}
    assert rules == {
        "data_pattern_association",
        "data_pattern_confounding",
        "data_pattern_artifact",
    }
    assert any(h["rule"] == "data_anomaly_error" for h in hyps)
    assert all(h["provenance"][0]["source"] == "computation" for h in hyps)
    ds_spec = out["spec_dataset"]
    Dataset.model_validate(ds_spec)  # usable in a discovery.problem.v0 specification
    assert set(ds_spec["columns"]) == {"temp", "yield", "step"} and ds_spec["units"]["temp"] == "C"
    md = out["markdown"]
    for head in ("## Profile", "## Method", "## Findings that survived", "## Warnings"):
        assert head in md
    assert "proposed, untested" in md and "Correlation is not causation" in md


# ---- tool and API ---------------------------------------------------------------------------


def test_tool_through_guardian_inline_and_workspace(tmp_path: Path) -> None:
    e = make_env(tmp_path)
    d = {t.definition.id: t.definition for t in e.registry.list()}[ANALYZE_DATASET]
    assert d.risk == 0 and d.side_effect == "none" and d.category == "discovery"
    assert d.input_schema["additionalProperties"] is False
    text = planted(120)
    rec = e.run(ANALYZE_DATASET, {"text": text, "name": "inline.csv"})
    assert rec.status == "completed", rec.error
    out = rec.result["output"]
    assert any(f["variables"] == ["temp", "yield"] for f in out["findings"])
    assert out["hypothesis_label"] == LABEL and out["spec_dataset"] is None
    (e.ws / "data").mkdir()
    (e.ws / "data" / "planted.csv").write_text(text)
    rec2 = e.run(ANALYZE_DATASET, {"path": "data/planted.csv", "include_spec_dataset": True})
    assert rec2.status == "completed", rec2.error
    out2 = rec2.result["output"]
    assert out2["dataset"]["name"] == "data/planted.csv"
    assert out2["findings"] == [
        {**f} for f in out["findings"]
    ]  # same bytes, same seed -> same findings
    assert out2["spec_dataset"] is not None
    bad = e.run(ANALYZE_DATASET, {"path": "../etc/passwd"})
    assert bad.status in ("refused", "failed") and bad.error["code"] == "path_traversal"
    (e.ws / "x.bin").write_bytes(b"\x00\x01")
    wrong = e.run(ANALYZE_DATASET, {"path": "x.bin"})
    assert wrong.error["code"] == "unsupported_file_type"
    both = e.run(ANALYZE_DATASET, {"text": "a\n1", "path": "data/planted.csv"})
    assert both.status == "refused" and both.error["code"] == "invalid_arguments"
    empty = e.run(ANALYZE_DATASET, {"text": "a,b\n"})
    assert empty.status == "failed" and empty.error["code"] == "empty"
    e.db.close()


def test_api_analyze_dataset(client: Any, auth: dict[str, str]) -> None:
    assert client.post("/api/v1/discovery/datasets/analyze", json={"text": "a"}).status_code == 401
    caps = client.get("/api/v1/discovery/capabilities", headers=auth).json()
    assert caps["data_tools"] == [ANALYZE_DATASET]
    body = {"text": planted(120), "name": "api.csv"}
    r = client.post("/api/v1/discovery/datasets/analyze", json=body, headers=auth)
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["execution"]["status"] == "completed", out
    assert out["output"]["findings"] and out["output"]["hypotheses"]
    md = client.post("/api/v1/discovery/datasets/analyze?format=markdown", json=body, headers=auth)
    assert md.status_code == 200 and md.text.startswith("# Dataset pattern report")
    bad = client.post(
        "/api/v1/discovery/datasets/analyze", json={"text": "a", "exec": "ls"}, headers=auth
    )
    assert bad.status_code == 422
