"""Validate the master requirement catalog and generate the capability audit.

Usage (from the repository root):

    uv run --project backend python scripts/vision/catalog.py          # write generated docs
    uv run --project backend python scripts/vision/catalog.py --check  # fail if they are stale

Inputs:  docs/vision/capability-catalog.yaml, backend/src/vector/config/capabilities.yaml
Outputs: docs/vision/capability-catalog.md, docs/verification/master-capability-audit.generated.md

The completion figures are requirement-weighted (weights 1-5 in the catalog). They do not use
commits, tests, files or days. Every figure is derived from per-requirement scores that cite
evidence paths, and the formulas are printed in the generated audit.
"""

from __future__ import annotations

import argparse
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parents[2]
CATALOG = ROOT / "docs/vision/capability-catalog.yaml"
REGISTRY = ROOT / "backend/src/vector/config/capabilities.yaml"
OUT_CATALOG = ROOT / "docs/vision/capability-catalog.md"
OUT_AUDIT = ROOT / "docs/verification/master-capability-audit.generated.md"

FIELDS = ("id", "t", "src", "ws", "w", "m", "i", "v", "p", "s", "d", "reg", "ev", "gap", "sched")
SCORES = ("m", "i", "v", "p", "s", "d")
WORKSTREAMS = {
    "A": "Unified intelligence and routing",
    "B": "Memory, knowledge and agents",
    "C": "Research, scientific computing and discovery",
    "D": "Engineering, reality and simulation",
    "E": "Voice, vision, gesture and spatial",
    "F": "Guardian, platform, runtime and integrations",
    "G": "Identity, product experience and interface",
}
SCHED = ("now", "next", "later", "deferred")
M_LABEL = {0: "M0", 1: "M1", 2: "M2", 3: "M3", 4: "M4"}


class CatalogError(Exception):
    pass


def group_of(rid: str) -> str:
    return ".".join(rid.split(".")[:2])


def load() -> tuple[list[dict[str, Any]], dict[str, list[str]], set[str]]:
    data = yaml.safe_load(CATALOG.read_text(encoding="utf-8"))
    reg = yaml.safe_load(REGISTRY.read_text(encoding="utf-8"))
    entries = reg["capabilities"] if isinstance(reg, dict) else reg
    reg_ids = {c["id"] for c in entries}
    return data["requirements"], data["graph"], reg_ids


def validate(reqs: list[dict[str, Any]], graph: dict[str, list[str]], reg_ids: set[str]) -> None:
    errors: list[str] = []
    seen: set[str] = set()
    for r in reqs:
        rid = r.get("id", "?")
        missing = [f for f in FIELDS if f not in r]
        extra = [f for f in r if f not in FIELDS]
        if missing or extra:
            errors.append(f"{rid}: missing {missing} extra {extra}")
            continue
        if rid in seen:
            errors.append(f"{rid}: duplicate id")
        seen.add(rid)
        if r["ws"] not in WORKSTREAMS:
            errors.append(f"{rid}: unknown workstream {r['ws']}")
        if r["sched"] not in SCHED:
            errors.append(f"{rid}: unknown schedule {r['sched']}")
        if not (isinstance(r["w"], int) and 1 <= r["w"] <= 5):
            errors.append(f"{rid}: weight must be 1-5")
        for k in SCORES:
            val = r[k]
            if k == "m" and val == "na":
                errors.append(f"{rid}: maturity cannot be na")
            if val != "na" and not (isinstance(val, int) and 0 <= val <= 4):
                errors.append(f"{rid}: {k}={val!r} must be 0-4 or na")
        if r["m"] == 4 and r["v"] != 4:
            errors.append(f"{rid}: M4 requires verification 4")
        if r["m"] >= 2 and not r["ev"]:
            errors.append(f"{rid}: M{r['m']} needs evidence paths")
        if r["m"] >= 3 and r["v"] != "na" and r["v"] < 2:
            errors.append(f"{rid}: M3 needs verification >= 2")
        for reg_id in r["reg"]:
            if reg_id not in reg_ids:
                errors.append(f"{rid}: unknown registry id {reg_id}")
        for path in r["ev"]:
            if not (ROOT / path).exists():
                errors.append(f"{rid}: evidence path does not exist: {path}")
        if group_of(rid) not in graph:
            errors.append(f"{rid}: group {group_of(rid)} is not in the dependency graph")
    groups = {group_of(r["id"]) for r in reqs}
    for g, deps in graph.items():
        if g not in groups:
            errors.append(f"graph: {g} has no requirements")
        for dep in deps:
            if dep not in graph:
                errors.append(f"graph: {g} depends on unknown group {dep}")
    try:
        topo_waves(graph)
    except CatalogError as exc:
        errors.append(str(exc))
    if errors:
        raise CatalogError("\n".join(errors))


# --------------------------------------------------------------------------- metrics


def _wavg(items: list[dict[str, Any]], key: str) -> float:
    num = den = 0.0
    for r in items:
        if r[key] == "na":
            continue
        num += r["w"] * r[key] / 4
        den += r["w"]
    return num / den if den else 0.0


def _readiness(r: dict[str, Any]) -> int:
    return min(r[k] for k in ("m", "v", "p", "s") if r[k] != "na")


def metrics(items: list[dict[str, Any]]) -> dict[str, float]:
    total = sum(r["w"] for r in items) or 1
    return {
        "implementation": _wavg(items, "m"),
        "integration": _wavg(items, "i"),
        "verification": _wavg(items, "v"),
        "readiness": sum(r["w"] * _readiness(r) / 4 for r in items) / total,
        "cov1": sum(r["w"] for r in items if r["m"] >= 1) / total,
        "cov2": sum(r["w"] for r in items if r["m"] >= 2) / total,
        "cov3": sum(r["w"] for r in items if r["m"] >= 3) / total,
        "n": len(items),
        "weight": total,
    }


# --------------------------------------------------------------------------- graph


def topo_waves(graph: dict[str, list[str]]) -> list[list[str]]:
    remaining = {g: set(d) for g, d in graph.items()}
    waves: list[list[str]] = []
    done: set[str] = set()
    while remaining:
        wave = sorted(g for g, d in remaining.items() if d <= done)
        if not wave:
            raise CatalogError(f"graph: cycle among {sorted(remaining)}")
        waves.append(wave)
        done.update(wave)
        for g in wave:
            del remaining[g]
    return waves


def group_stats(reqs: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    by: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for r in reqs:
        by[group_of(r["id"])].append(r)
    out = {}
    for g, items in by.items():
        w = sum(r["w"] for r in items)
        active = [r for r in items if r["sched"] != "deferred"]
        out[g] = {
            "n": len(items),
            "mean_m": sum(r["w"] * r["m"] for r in items) / w,
            "remaining": sum(r["w"] * (4 - r["m"]) for r in active),
            "to_m3": sum(r["w"] * max(0, 3 - r["m"]) for r in active),
            "now": sum(1 for r in items if r["sched"] == "now"),
            "deferred": all(r["sched"] == "deferred" for r in items),
            "ws": sorted({r["ws"] for r in items}),
        }
    return out


def critical_path(
    graph: dict[str, list[str]], stats: dict[str, dict[str, Any]], key: str = "to_m3"
) -> tuple[list[str], int]:
    """Longest chain of dependent groups weighted by the effort still needed to reach M3."""
    best: dict[str, tuple[int, list[str]]] = {}
    for wave in topo_waves(graph):
        for g in wave:
            own = 0 if stats[g]["deferred"] else stats[g][key]
            prev = max((best[d] for d in graph[g]), key=lambda x: x[0], default=(0, []))
            best[g] = (prev[0] + own, [*prev[1], g])
    cost, path = max(best.values(), key=lambda x: x[0])
    return path, cost


def dependents(graph: dict[str, list[str]]) -> dict[str, set[str]]:
    rev: dict[str, set[str]] = defaultdict(set)
    for g, deps in graph.items():
        for d in deps:
            rev[d].add(g)

    def closure(g: str, seen: set[str]) -> set[str]:
        for child in rev[g]:
            if child not in seen:
                seen.add(child)
                closure(child, seen)
        return seen

    return {g: closure(g, set()) for g in graph}


# --------------------------------------------------------------------------- rendering


def pct(x: float) -> str:
    return f"{100 * x:.1f}%"


def _cell(v: Any) -> str:
    return "n/a" if v == "na" else str(v)


def _esc(text: str) -> str:
    return text.replace("|", "\\|")


def render_catalog(reqs: list[dict[str, Any]]) -> str:
    lines = [
        "# V.E.C.T.O.R. capability catalog (generated)",
        "",
        "Generated by `scripts/vision/catalog.py` from `docs/vision/capability-catalog.yaml`.",
        "Do not edit by hand. Scales are defined in the YAML header and in",
        "[the audit](../verification/master-capability-audit.md).",
        "",
        "Columns: **W** weight 1-5 · **M** maturity M0-M4 · **I** integration · **V** verification",
        "· **P** performance · **S** security · **D** demonstration (each 0-4, n/a when not",
        "applicable) · **Sched** now / next / later / deferred.",
        "",
    ]
    counts = defaultdict(int)
    for r in reqs:
        counts[r["m"]] += 1
    lines.append(
        f"{len(reqs)} requirements: "
        + ", ".join(f"{counts[m]} × {M_LABEL[m]}" for m in range(5))
        + "."
    )
    lines.append("")
    for ws, name in WORKSTREAMS.items():
        items = [r for r in reqs if r["ws"] == ws]
        if not items:
            continue
        lines += [f"## {ws}. {name}", ""]
        lines.append("| ID | Requirement | Source | W | M | I | V | P | S | D | Sched | Gap |")
        lines.append("|---|---|---|---|---|---|---|---|---|---|---|---|")
        for r in items:
            lines.append(
                f"| `{r['id']}` | {_esc(r['t'])} | {_esc(r['src'])} | {r['w']} | "
                f"{M_LABEL[r['m']]} | "
                + " | ".join(_cell(r[k]) for k in ("i", "v", "p", "s", "d"))
                + f" | {r['sched']} | {_esc(r['gap']) or '—'} |"
            )
        lines.append("")
    lines += [
        "## Deferred and future capabilities",
        "",
        "Every requirement the owner deferred, and every requirement scheduled *later* that is",
        "still at M0 or M1. They stay in the agreed scope; see",
        "[deferred-and-future-capabilities.md](deferred-and-future-capabilities.md).",
        "",
        "| ID | Requirement | M | Sched | Source |",
        "|---|---|---|---|---|",
    ]
    for r in reqs:
        if r["sched"] == "deferred" or (r["sched"] == "later" and r["m"] <= 1):
            lines.append(
                f"| `{r['id']}` | {_esc(r['t'])} | {M_LABEL[r['m']]} | {r['sched']} "
                f"| {_esc(r['src'])} |"
            )
    lines.append("")
    return "\n".join(lines)


def render_audit(reqs: list[dict[str, Any]], graph: dict[str, list[str]]) -> str:
    active = [r for r in reqs if r["sched"] != "deferred"]
    stats = group_stats(reqs)
    waves = topo_waves(graph)
    path, cost = critical_path(graph, stats)
    deps_of = dependents(graph)
    L = [
        "# Master capability audit — generated figures",
        "",
        "Generated by `scripts/vision/catalog.py`; do not edit by hand. The method and the",
        "interpretation are in [master-capability-audit.md](master-capability-audit.md).",
        "",
        "## Formulas",
        "",
        "For requirements *r* with weight *w* (1-5) and scores 0-4 (n/a excluded from that",
        "dimension's sums):",
        "",
        "- **Capability implementation** = Σ w·M / (4·Σ w)",
        "- **Cross-engine integration** = Σ w·I / (4·Σ w)",
        "- **Verification maturity** = Σ w·V / (4·Σ w)",
        "- **Production readiness** = Σ w·min(M, V, P, S) / (4·Σ w) — a requirement is only as",
        "  production-ready as its weakest of function, verification, performance and security",
        "- **Vision coverage** = share of weight with M ≥ 2 (also shown for M ≥ 1 and M ≥ 3)",
        "",
        "*In scope* excludes requirements the owner explicitly deferred (smart glasses, final Orb",
        "motion, final interface refinement). *Full vision* includes them.",
        "",
        "## Headline figures",
        "",
        "| Scope | Reqs | Implementation | Integration | Verification | Production readiness "
        "| Coverage M≥1 | Coverage M≥2 | Coverage M≥3 |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    for label, items in (("In scope", active), ("Full vision", reqs)):
        m = metrics(items)
        L.append(
            f"| {label} | {m['n']} | {pct(m['implementation'])} | {pct(m['integration'])} | "
            f"{pct(m['verification'])} | {pct(m['readiness'])} | {pct(m['cov1'])} | "
            f"{pct(m['cov2'])} | {pct(m['cov3'])} |"
        )
    L += ["", "## By workstream (in scope)", ""]
    L.append(
        "| Workstream | Reqs | Implementation | Integration | Verification | Readiness "
        "| Coverage M≥2 |"
    )
    L.append("|---|---|---|---|---|---|---|")
    for ws, name in WORKSTREAMS.items():
        items = [r for r in active if r["ws"] == ws]
        if not items:
            continue
        m = metrics(items)
        L.append(
            f"| {ws}. {name} | {m['n']} | {pct(m['implementation'])} | {pct(m['integration'])} "
            f"| {pct(m['verification'])} | {pct(m['readiness'])} | {pct(m['cov2'])} |"
        )
    L += ["", "## Maturity distribution", ""]
    L.append("| Maturity | Requirements | Weight |")
    L.append("|---|---|---|")
    for lvl in range(5):
        sel = [r for r in reqs if r["m"] == lvl]
        L.append(f"| {M_LABEL[lvl]} | {len(sel)} | {sum(r['w'] for r in sel)} |")
    L += ["", "## Dependency waves", ""]
    L.append("Groups in the same wave have no dependency on each other and can proceed in")
    L.append("parallel once the earlier waves are ready.")
    L.append("")
    for i, wave in enumerate(waves):
        L.append(f"- **Wave {i}**: " + ", ".join(f"`{g}`" for g in wave))
    L += [
        "",
        "## Critical path",
        "",
        "Longest chain of dependent groups, weighted by the effort still needed to bring every",
        "non-deferred requirement in the group to M3 (Σ w·max(0, 3−M)).",
        "",
        " → ".join(f"`{g}`" for g in path) + f"  (total {cost})",
        "",
        "## Groups ranked by leverage",
        "",
        "Leverage = number of groups that depend on it (directly or transitively). *Ready* means",
        "every direct dependency has a weighted mean maturity of at least M2.",
        "",
        "| Group | WS | Reqs | Mean M | Effort to M3 | Dependents | Ready | Sched now |",
        "|---|---|---|---|---|---|---|---|",
    ]
    rows = []
    for g in graph:
        st = stats[g]
        if st["deferred"]:
            continue
        ready = all(stats[d]["mean_m"] >= 2 for d in graph[g])
        rows.append((len(deps_of[g]), st["to_m3"], g, st, ready))
    rows.sort(key=lambda x: (-x[0], -x[1], x[2]))
    for n_dep, to3, g, st, ready in rows:
        L.append(
            f"| `{g}` | {','.join(st['ws'])} | {st['n']} | {st['mean_m']:.2f} | {to3} | {n_dep} "
            f"| {'yes' if ready else 'no'} | {st['now']} |"
        )
    L += ["", "## Requirements scheduled *now*", ""]
    L.append("| ID | Requirement | M | Gap |")
    L.append("|---|---|---|---|")
    for r in sorted(
        (r for r in reqs if r["sched"] == "now"), key=lambda r: (-r["w"], r["m"], r["id"])
    ):
        L.append(f"| `{r['id']}` | {_esc(r['t'])} | {M_LABEL[r['m']]} | {_esc(r['gap']) or '—'} |")
    L.append("")
    return "\n".join(L)


def build() -> dict[Path, str]:
    reqs, graph, reg_ids = load()
    validate(reqs, graph, reg_ids)
    return {OUT_CATALOG: render_catalog(reqs), OUT_AUDIT: render_audit(reqs, graph)}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--check", action="store_true", help="fail if generated files are stale")
    args = ap.parse_args()
    try:
        outputs = build()
    except CatalogError as exc:
        print(f"catalog invalid:\n{exc}", file=sys.stderr)
        return 1
    stale = [p for p, text in outputs.items() if not p.exists() or p.read_text("utf-8") != text]
    if args.check:
        for p in stale:
            print(f"stale: {p.relative_to(ROOT)}", file=sys.stderr)
        return 1 if stale else 0
    for p, text in outputs.items():
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
        print(f"wrote {p.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
