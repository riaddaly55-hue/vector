"""Traceable geometry report (Markdown)."""

from __future__ import annotations

from typing import Any

from vector.geometry.checks import NOTE
from vector.geometry.export import NOT_CAD

TITLES = (
    "Source design and concept",
    "Conventions",
    "Assembly hierarchy",
    "Parts and dimensions",
    "Missing geometry",
    "Placement and mates",
    "Interference",
    "Clearance and containment",
    "Design interfaces",
    "Volume cross-check",
    "Design changes (staleness)",
    "Visualisation export",
    "Limitations",
    "Version history",
)
HEAD = (
    "> This report describes a geometric model of idealised primitives derived from a design "
    "model. Nothing here has been built, measured or validated; the export is for viewing, not "
    "a CAD or manufacturing model; and passing the checks is not manufacturability."
)
MAX_CHARS = 120_000


def _v(x: Any) -> str:
    return "—" if x is None else f"{x:.6g}" if isinstance(x, float) else str(x)


def markdown(state: dict[str, Any]) -> str:
    spec, links = state["spec"], state["links"]
    ch = state.get("checks") or {}
    S: list[list[str]] = [[] for _ in TITLES]
    S[0] += [
        f"Design: {links.get('design_id') or 'none (stand-alone geometry)'}, design version "
        f"{_v(links.get('design_version'))}, configuration "
        f"{links.get('configuration') or 'base values'}",
        f"Concept: {links.get('concept_id') or 'not linked'}",
        f"Geometry version {state['version']} ({state['status']})",
    ]
    S[1] += [
        "Right-handed, Z up; lengths in metres internally, each dimension in its own unit.",
        "Primitives centred on their local origin; cylinders, cones and extrusions along local Z.",
        "Placement: rotate about the parent's X, then Y, then Z (degrees), then translate.",
        "glTF export: metres, Y up (one root node rotates −90° about X).",
    ]
    tree: dict[str, list[str]] = {}
    for a in spec.get("assemblies", []):
        tree.setdefault(a.get("parent") or "root", []).append(f"[{a['id']}]")
    for p in spec.get("parts", []):
        tree.setdefault(p["assembly"], []).append(p["id"])

    def walk(node: str, depth: int, seen: set[str]) -> None:
        for child in tree.get(node, []):
            S[2].append("  " * depth + f"- {child}")
            cid = child.strip("[]")
            if child.startswith("[") and cid not in seen and depth < 10:
                walk(cid, depth + 1, seen | {cid})

    S[2].append("- root")
    walk("root", 1, set())
    S[3] += [
        "| Part | Component | Kind | Status | Dimensions (value unit, origin, parameter) |",
        "|---|---|---|---|---|",
    ]
    rows = {r["id"]: r for r in ch.get("parts", [])}
    for p in spec.get("parts", []):
        dims = "; ".join(
            f"{n}={_v(d.get('value'))} {d.get('unit', '')} ({d.get('origin')}"
            f"{', ' + d['parameter'] if d.get('parameter') else ''})"
            for n, d in p["dims"].items()
        )
        S[3].append(
            f"| {p['id']} | {p.get('component_id') or '—'} | {p['kind']} | "
            f"{rows.get(p['id'], {}).get('status', 'unchecked')} | {dims} |"
        )
    for m in ch.get("missing_dimensions", []):
        S[4].append(f"- {m['part']}.{m['dimension']}: {m['required_source']}")
    if not S[4]:
        S[4].append("No missing dimensions." if ch else "Not checked yet.")
    for p in ch.get("parts", []):
        if p.get("placed_by"):
            S[5].append(f"- {p['id']}: placed by {p['placed_by']}")
        elif p["status"] in ("unplaced",):
            S[5].append(f"- {p['id']}: no position")
    for m in ch.get("mates", []):
        res = f", residual {_v(m.get('residual_m'))} m" if "residual_m" in m else ""
        S[5].append(f"- mate {m['id']}: {m.get('status')}{res} {m.get('reason', '')}".rstrip())
    counts = ch.get("pair_counts", {})
    S[6].append(
        "Pair outcomes: " + (", ".join(f"{k} {v}" for k, v in sorted(counts.items())) or "none")
    )
    for p in ch.get("interference", []):
        S[6].append(
            f"- {p['a']} / {p['b']}: {p['outcome']} ({p['method']}"
            f"{', exact' if p.get('exact') else ', not exact'})"
        )
    if ch.get("aabb_overlap_without_interference"):
        S[6].append(
            "Bounding boxes overlap without interference (not collisions): "
            + ", ".join(f"{a}/{b}" for a, b in ch["aabb_overlap_without_interference"][:30])
        )
    for r in ch.get("rules", []):
        d = r.get("distance_mm") or ([r.get("margin_mm")] if "margin_mm" in r else [])
        S[7].append(
            f"- {r['id']} ({r['kind']}{', implied by envelope' if r.get('implied') else ''}): "
            f"{r['a']} / {r['b']} ≥ {_v(r['min_mm'])} mm → {r['status']}"
            f"{' (measured ' + ', '.join(_v(x) for x in d) + ' mm)' if d else ''}"
            f"{' — ' + r['reason'] if r.get('reason') else ''}"
        )
    for i in ch.get("interfaces", []):
        S[8].append(
            f"- {i['id']} ({i['kind']}): {i['source']} → {i['target']}"
            f"{' — realised by a mate' if i['realised_by_mate'] else ' — no geometric mate'}"
        )
    vc = state.get("volume_check")
    if vc:
        S[9].append(
            f"Independent re-computation through {vc.get('tool')}: {vc.get('status')} "
            f"(execution {vc.get('execution_id')}); max relative difference "
            f"{_v(vc.get('max_relative_difference'))}"
        )
    else:
        S[9].append("Not run.")
    st = state.get("staleness") or {}
    S[10].append(f"Status: {st.get('status', 'not checked')}")
    for c in st.get("changed_parameters", []):
        S[10].append(f"- {c['parameter']}: {c['was']} → {c['now']}")
    if st.get("stale"):
        S[10].append(st.get("statement", ""))
    ex = state.get("export")
    S[11].append(
        f"glTF: {ex['meshes']} meshes, {ex['triangles']} triangles, {ex['document_bytes']} bytes, "
        f"sha256 {ex['sha256']}; parts not drawn: {', '.join(ex['parts_not_drawn']) or 'none'}"
        if ex
        else "Not exported yet."
    )
    S[11].append(NOT_CAD)
    S[12] += [
        NOTE,
        "No CAD kernel: no exact B-rep, fillets, booleans, STEP export, tolerances, "
        "mass properties beyond volume, or drawings.",
    ]
    for v in state.get("versions", []):
        S[13].append(
            f"- v{v['version']} ({v['at'][:19]}, {v['actor']}, "
            f"design v{_v(v.get('design_version'))}): "
            f"{v['reason']}{'; changes ' + ', '.join(v['diff']) if v.get('diff') else ''}"
        )
    out = [f"# Geometry report: {spec['title']}", "", HEAD, ""]
    for i, t in enumerate(TITLES):
        out += [f"## {i + 1}. {t}", "", *S[i], ""]
    return "\n".join(out)[:MAX_CHARS]
