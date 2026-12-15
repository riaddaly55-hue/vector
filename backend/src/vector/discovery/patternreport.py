"""Surviving dataset patterns as discovery hypotheses, and the pattern report.

Each surviving finding (and each flagged anomaly) becomes a *group of competing hypotheses* in
the shape the Discovery Engine uses (``vector.discovery.hypotheses``): the pattern itself, a
common-cause (confounding) alternative and an artifact alternative, each labelled
:data:`vector.discovery.hypotheses.LABEL` with status ``proposed`` and ``verification:
untested`` (nothing was tested on new data). The evidence numbers travel with the hypothesis;
they describe the analysed data only.
"""

from __future__ import annotations

from typing import Any

from vector.discovery.datasets import Table
from vector.discovery.hypotheses import LABEL
from vector.discovery.patterns import Options, analyze

SCHEMA = "discovery.patterns.report.v0"
MAX_SPEC_COLUMNS = 20
MAX_SPEC_VALUES = 20_000


def _g(x: Any, fmt: str = ".3g") -> str:
    return "n/a" if x is None else format(x, fmt)


def _evidence(f: dict[str, Any]) -> dict[str, Any]:
    h = f.get("holdout") or {}
    return {
        "finding": f["id"],
        "measure": f["measure"],
        "effect_name": f["effect_name"],
        "effect": f["effect"],
        "ci95_bootstrap": f["ci95_bootstrap"],
        "n": f["n"],
        "p_perm_discovery_half": f["p_perm"],
        "q_bh": f["q_bh"],
        "permutations": f["permutations"],
        "holdout_effect": h.get("effect_holdout_half"),
        "holdout_p": h.get("p_holdout"),
    }


def _numbers(f: dict[str, Any]) -> str:
    h = f.get("holdout") or {}
    ci = f["ci95_bootstrap"]
    ci_s = f"[{ci[0]:.3g}, {ci[1]:.3g}]" if ci else "n/a"
    return (
        f"{f['effect_name']} = {f['effect']:.3g} (95% bootstrap CI {ci_s}, n = {f['n']}); "
        f"permutation p = {f['p_perm']:.3g} on the discovery half, BH q = {f['q_bh']:.3g}; "
        f"hold-out {h.get('effect_holdout_half', 0.0):.3g} (p = {_g(h.get('p_holdout'))})"
    )


class _Out:
    def __init__(self, ref: str) -> None:
        self.ref = ref
        self.hyps: list[dict[str, Any]] = []
        self.groups: list[dict[str, Any]] = []

    def group(self, question: str, findings: list[str], members: list[dict[str, Any]]) -> None:
        gid = f"DHG{len(self.groups) + 1}"
        ids = []
        for m in members:
            hid = f"DH{len(self.hyps) + 1}"
            ids.append(hid)
            self.hyps.append(
                {
                    "id": hid,
                    "group": gid,
                    "label": LABEL,
                    "statement": m["statement"],
                    "domain": "data",
                    "rule": m["rule"],
                    "gaps": [],
                    "supporting": [],
                    "conflicting": [],
                    "assumptions": m.get("assumptions", []),
                    "predictions": m.get("predictions", []),
                    "variables": m.get("variables", []),
                    "explanations": m.get("explanations", []),
                    "models": [],
                    "compatible_with": [],
                    "status": "proposed",
                    "verification": "untested",
                    "findings": findings,
                    "evidence": m.get("evidence", []),
                    "provenance": [
                        {
                            "source": "computation",
                            "ref": self.ref,
                            "note": "pattern found by discovery.analyze_dataset (dataset search)",
                        }
                    ],
                }
            )
        for hid in ids:
            h = next(x for x in self.hyps if x["id"] == hid)
            h["competing_with"] = [x for x in ids if x != hid]
        self.groups.append({"id": gid, "question": question, "findings": findings, "members": ids})


def _artifact(variables: list[str], what: str) -> dict[str, Any]:
    return {
        "rule": "data_pattern_artifact",
        "statement": f"The {what} is an artifact of how the data were collected, measured or "
        "processed (selection, instrument change, data-entry or coding errors)",
        "variables": variables,
        "predictions": [
            {
                "kind": "replication",
                "items": [],
                "expected": "fails",
                "statement": "the pattern is absent in data collected with a different "
                "procedure or instrument",
            }
        ],
        "explanations": ["selection effect", "measurement or instrument artifact", "data errors"],
    }


def hypotheses(result: dict[str, Any]) -> dict[str, Any]:
    ref = f"discovery.analyze_dataset:{result['dataset']['sha256'][:16]}"
    out = _Out(ref)
    by_key: dict[tuple[str, tuple[str, ...]], list[dict[str, Any]]] = {}
    for f in result["findings"]:
        fam = "series" if f["kind"] in ("trend", "change_point") else f["kind"]
        by_key.setdefault((fam, tuple(f["variables"])), []).append(f)
    for (fam, variables), fs in by_key.items():
        fids = [f["id"] for f in fs]
        ev = [_evidence(f) for f in fs]
        v = list(variables)
        if fam == "association":
            a, b = v
            signed = [f for f in fs if f["measure"] in ("pearson", "spearman")]
            confs = sorted(
                {
                    c["variable"]
                    for f in signed
                    for c in f["details"].get("measured_confounder_candidates", [])
                }
            )
            if signed:
                sign = "positive" if signed[0]["effect"] > 0 else "negative"
                word = "increases" if sign == "positive" else "decreases"
                main = {
                    "rule": "data_pattern_association",
                    "statement": f"{b} {word} as {a} increases in the population this dataset "
                    f"represents ({_numbers(signed[0])})",
                    "predictions": [
                        {
                            "kind": "sign",
                            "variables": [a, b],
                            "expected": sign,
                            "statement": f"in new data covering both, {b} {word} as {a} increases",
                        }
                    ],
                }
            else:
                main = {
                    "rule": "data_pattern_association",
                    "statement": f"{a} and {b} are associated in the population this dataset "
                    f"represents ({_numbers(fs[0])})",
                    "predictions": [
                        {
                            "kind": "replication",
                            "items": [],
                            "statement": f"new data show the same {a}–{b} association",
                        }
                    ],
                }
            main.update(
                {
                    "variables": v,
                    "evidence": ev,
                    "assumptions": ["the rows are a representative sample of the population"],
                    "explanations": ["a direct mechanism", "reverse direction", "a common cause"],
                }
            )
            conf = {
                "rule": "data_pattern_confounding",
                "statement": f"A common cause produces the {a}–{b} association"
                + (f" (measured candidates: {', '.join(confs)})" if confs else ""),
                "variables": [*v, *confs],
                "evidence": [
                    c
                    for f in signed
                    for c in f["details"].get("measured_confounder_candidates", [])
                ],
                "predictions": [
                    {
                        "kind": "condition_dependence",
                        "items": [],
                        "statement": f"the {a}–{b} association weakens or vanishes when the "
                        "common cause is held fixed",
                    }
                ],
                "explanations": ["confounding by a measured or unmeasured variable"],
            }
            out.group(
                f"What explains the {a}–{b} association?",
                fids,
                [main, conf, _artifact(v, f"{a}–{b} association")],
            )
        elif fam == "series":
            x = v[0]
            members: list[dict[str, Any]] = []
            for f in fs:
                if f["kind"] == "trend":
                    up = f["effect"] > 0
                    d = f["details"]
                    sen = d.get("sen_slope")
                    members.append(
                        {
                            "rule": "data_pattern_trend",
                            "statement": f"{x} {'rises' if up else 'falls'} gradually over "
                            f"{d.get('sen_slope_per', 'time')} ({_numbers(f)}; Sen slope "
                            f"{_g(sen)} per unit)",
                            "variables": [x],
                            "evidence": [_evidence(f), {"mann_kendall": d.get("mann_kendall")}],
                            "predictions": [
                                {
                                    "kind": "replication",
                                    "items": [],
                                    "statement": f"later observations continue the "
                                    f"{'increase' if up else 'decrease'} of {x}",
                                }
                            ],
                            "assumptions": ["the trend is monotonic over the observed period"],
                        }
                    )
                else:
                    d = f["details"]
                    members.append(
                        {
                            "rule": "data_pattern_change_point",
                            "statement": f"{x} changed abruptly at {d['split_at']} (mean "
                            f"{d['mean_before']:.4g} -> {d['mean_after']:.4g}; {_numbers(f)})",
                            "variables": [x],
                            "evidence": [_evidence(f)],
                            "predictions": [
                                {
                                    "kind": "replication",
                                    "items": [],
                                    "statement": f"a recorded event or condition change near "
                                    f"{d['split_at']} accounts for the shift in {x}",
                                }
                            ],
                            "explanations": ["an intervention, regime or condition change"],
                        }
                    )
            if not any(f["kind"] == "change_point" for f in fs):
                members.append(
                    {
                        "rule": "data_pattern_fluctuation",
                        "statement": f"The apparent trend in {x} is a slow fluctuation or "
                        "serial dependence, not a lasting change",
                        "variables": [x],
                        "predictions": [
                            {
                                "kind": "replication",
                                "items": [],
                                "expected": "fails",
                                "statement": f"over a longer period {x} returns to earlier levels",
                            }
                        ],
                    }
                )
            members.append(_artifact([x], f"change in {x}"))
            out.group(f"How and why does {x} change over time?", fids, members)
    for an in result.get("anomalies", []):
        x = an["variable"]
        rows = ", ".join(str(r["row"]) for r in an["rows"][:5])
        base = {
            "variables": [x],
            "evidence": [{"anomaly": an["id"], "rows": an["rows"][:5], "method": an["method"]}],
        }
        out.group(
            f"What explains the extreme {x} value(s) in row(s) {rows}?",
            [an["id"]],
            [
                {
                    **base,
                    "rule": "data_anomaly_genuine",
                    "statement": f"The extreme {x} value(s) in row(s) {rows} record a genuine "
                    "unusual event or unit",
                    "predictions": [
                        {
                            "kind": "replication",
                            "items": [],
                            "statement": "re-measurement or the original record confirms the value",
                        }
                    ],
                },
                {
                    **base,
                    "rule": "data_anomaly_error",
                    "statement": f"The extreme {x} value(s) in row(s) {rows} are measurement, "
                    "unit or data-entry errors",
                    "predictions": [
                        {
                            "kind": "replication",
                            "items": [],
                            "expected": "fails",
                            "statement": "the original record shows a different value",
                        }
                    ],
                },
            ],
        )
    return {"hypotheses": out.hyps, "groups": out.groups, "label": LABEL}


def spec_dataset(table: Table, result: dict[str, Any]) -> dict[str, Any] | None:
    """The numeric columns behind the findings as a ``discovery.problem.v0`` dataset
    (observational design), so a discovery project can be started from them. None when no
    numeric column is involved."""
    names: list[str] = []
    for f in result["findings"]:
        for v in f["variables"]:
            c = table.column(v)
            if c is not None and c.kind == "numeric" and v not in names:
                names.append(v)
    names = names[:MAX_SPEC_COLUMNS]
    if not names:
        return None
    rows = min(table.rows, MAX_SPEC_VALUES // len(names))
    cols = {n: table.column(n) for n in names}
    return {
        "id": "D" + result["dataset"]["sha256"][:12],
        "name": str(result["dataset"].get("name") or "dataset")[:200],
        "columns": {n: c.values[:rows] for n, c in cols.items() if c is not None},
        "units": {n: c.unit for n, c in cols.items() if c is not None and c.unit},
        "conditions": f"first {rows} of {table.rows} rows" if rows < table.rows else "",
        "provenance": [
            {
                "source": "computation",
                "ref": f"discovery.analyze_dataset:{result['dataset']['sha256'][:16]}",
            }
        ],
        "design": "observational",
    }


def markdown(result: dict[str, Any], hyps: dict[str, Any], limit: int = 60_000) -> str:
    d, m = result["dataset"], result["method"]
    lines = [
        "# Dataset pattern report",
        "",
        "> Findings are patterns in the analysed data. Hypotheses below are proposals, not facts "
        "or discoveries.",
        "",
        "## Dataset",
        f"- source: {d.get('name')} ({d.get('format')}, {d.get('bytes')} bytes, sha256 "
        f"`{d.get('sha256', '')[:16]}`)",
        f"- rows loaded {d.get('rows_loaded')}, analysed {d.get('rows_analysed')}; columns "
        f"{d.get('columns')}" + (" (truncated)" if d.get("truncated") else ""),
        "",
        "## Profile",
        "| column | kind | unit | n | missing | summary |",
        "|---|---|---|---|---|---|",
    ]
    for c in result["profile"]["columns"]:
        if c["kind"] == "numeric":
            summ = (
                f"mean {_g(c['mean'])}, sd {_g(c['sd'])}, median {_g(c['median'])}, "
                f"range [{_g(c['min'])}, {_g(c['max'])}], outliers (robust z) "
                f"{c['outliers']['robust_z_count']}"
            )
        elif c["kind"] == "datetime":
            summ = f"{c['min']} .. {c['max']}"
        else:
            summ = f"{c.get('distinct', 0)} distinct"
        lines.append(
            f"| {c['name']} | {c['kind']} | {c['unit'] or ''} | {c['n']} | {c['missing']} | "
            f"{summ} |"
        )
    lines += [
        "",
        "## Method",
        f"- {m['tests']} tests in one family; Benjamini-Hochberg FDR {m['alpha_fdr']:g}",
        f"- seeded permutation tests (seed {m['seed']}, up to {m['max_permutations']} "
        f"permutations; {m['permutation_stopping']})",
        f"- {m['holdout']}; replication needs p < {m['replication_alpha']:g} in the same direction",
        f"- percentile bootstrap ({m['bootstrap_replicates']} resamples); minimum n "
        f"{m['min_n']}; time axis: {m['time_axis']}",
        "",
        "## Findings that survived verification (ranked by effect strength)",
    ]
    if not result["findings"]:
        lines.append("None: no pattern passed the FDR level and the hold-out replication.")
    for f in result["findings"]:
        lines.append(f"- **{f['id']}** {f['statement']}: {_numbers(f)}")
        for c in f["details"].get("measured_confounder_candidates", []):
            lines.append(
                f"  - measured confounder candidate {c['variable']}: partial r = "
                f"{_g(c['partial_r'])}"
            )
        if f["details"].get("competing_descriptions"):
            lines.append(
                "  - competes with "
                + ", ".join(f["details"]["competing_descriptions"])
                + " as a description of the same series"
            )
    sc = result["status_counts"]
    lines += [
        "",
        "## Tests that did not survive",
        ", ".join(f"{k}: {v}" for k, v in sorted(sc.items()) if k != "survived") or "none",
    ]
    if result["anomalies"]:
        lines += ["", "## Anomalies (flagged observations)"]
        for a in result["anomalies"]:
            rows = ", ".join(f"row {r['row']} = {r['value']:.4g}" for r in a["rows"][:5])
            lines.append(f"- {a['id']} {a['variable']}: {a['count']} flagged ({rows})")
    lines += ["", "## Discovery hypotheses (proposed, untested)"]
    for g in hyps["groups"]:
        lines.append(f"### {g['id']}: {g['question']}")
        for hid in g["members"]:
            h = next(x for x in hyps["hypotheses"] if x["id"] == hid)
            lines.append(f"- {h['id']} [{h['label']}] {h['statement']}")
    lines += ["", "## Warnings"]
    lines += [f"- {w}" for w in [*result["statements"], *result["warnings"]]]
    text = "\n".join(lines) + "\n"
    return text if len(text) <= limit else text[: limit - 40] + "\n\n… (report truncated)\n"


def run(table: Table, opt: Options | None = None) -> dict[str, Any]:
    """Profile, mine, verify, turn survivors into hypotheses and write the report."""
    result = analyze(table, opt)
    hyps = hypotheses(result)
    return {
        **result,
        "report_schema": SCHEMA,
        "hypotheses": hyps["hypotheses"],
        "hypothesis_groups": hyps["groups"],
        "hypothesis_label": LABEL,
        "spec_dataset": spec_dataset(table, result),
        "markdown": markdown(result, hyps),
    }
