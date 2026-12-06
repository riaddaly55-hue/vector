"""Draft a geometry specification from a parametric design (``design.spec.v0``).

* Every design component becomes a part with the same identity (``component_id``) in a
  sub-assembly per design subsystem, under a ``device`` assembly whose envelope is the
  enclosure when the design has one.
* Dimensions are **bound** to design parameters, never invented. A binding is either given
  explicitly (``bindings``) or found by name: ``<C>_length``/``_width``/``_height`` (box x, y,
  z), ``<C>_wall``, ``<C>_radius``, ``<C>_diameter`` (halved, recorded), where ``<C>`` is the
  component's short id (``C6`` for ``A3.C6``). A bound dimension copies the parameter's value,
  unit, origin and source; for a design configuration, the values its options and variables
  set. Anything not found stays an unknown dimension with the source it needs.
* A component whose bound dimension is zero in the chosen configuration (e.g. no harvester)
  is left out, and the note says so.
* Parts are not positioned: placement is a design decision the user records (placements or
  mates). Design interfaces are copied for traceability.
"""

from __future__ import annotations

import hashlib
import json
import re
from typing import Any

from vector.concepts.dimensions import dims_of_unit
from vector.geometry.spec import LENGTH, REQUIRED

ENCLOSURE = re.compile(r"enclosure|housing|casing|case\b|shell|structure", re.I)
_ID = re.compile(r"[^A-Za-z0-9_.-]")
CONVENTION: dict[str, dict[str, tuple[str, ...]]] = {
    "box": {"x": ("length",), "y": ("width",), "z": ("height",)},
    "hollow_box": {"x": ("length",), "y": ("width",), "z": ("height",), "wall": ("wall",)},
    "cylinder": {"radius": ("radius", "diameter"), "height": ("height", "length")},
    "sphere": {"radius": ("radius", "diameter")},
    "cone": {"radius": ("radius",), "height": ("height",), "top_radius": ("top_radius",)},
}


def _gid(x: str, prefix: str) -> str:
    s = _ID.sub("_", x)
    return (s if s[:1].isalpha() else prefix + s)[:32]


def _short(cid: str) -> str:
    return cid.split(".")[-1]


def parameter_values(
    design: dict[str, Any], configuration: str | None
) -> tuple[dict[str, dict[str, Any]], list[str]]:
    """Design parameters (value, unit, origin, source) as seen by one configuration."""
    spec = design["spec"]
    notes: list[str] = []
    params = {p["name"]: dict(p) for p in spec.get("parameters", [])}
    if configuration is None:
        return params, notes
    cfg = next((c for c in design.get("configurations") or [] if c["id"] == configuration), None)
    if cfg is None:
        raise KeyError(configuration)
    for p in cfg.get("option_parameters", []):
        params[p["name"]] = {**params.get(p["name"], {}), **p}
    for v in spec.get("variables", []):
        if v["kind"] != "choice" and v["name"] in cfg.get("values", {}):
            params[v["name"]] = {
                "name": v["name"],
                "value": cfg["values"][v["name"]],
                "unit": v.get("unit"),
                "origin": "user_supplied",
                "source": {"kind": "user", "note": f"design variable level in {configuration}"},
                "set_by": f"variable {v['name']}",
            }
    notes.append(f"values of design configuration {configuration}")
    return params, notes


def bind(
    param: dict[str, Any], design_id: str, version: int, factor: float = 1.0
) -> dict[str, Any]:
    """A dimension bound to a design parameter, with its provenance."""
    unit = param.get("unit") or ""
    base = {"parameter": param["name"], "unit": unit if unit else "mm"}
    if not unit or dims_of_unit(unit) != LENGTH:
        return {
            **base,
            "value": None,
            "origin": "unknown",
            "unit": "mm",
            "required_source": f"design parameter {param['name']} is not a length "
            f"({unit or 'no unit'})",
        }
    src = dict(param.get("source") or {})
    src["ref"] = (src.get("ref") or f"design {design_id} v{version} parameter {param['name']}")[
        :1000
    ]
    if param.get("value") is None:
        return {
            **base,
            "value": None,
            "origin": "unknown",
            "required_source": param.get("required_source")
            or f"value of design parameter {param['name']}",
        }
    note = f"set by {param['set_by']}" if param.get("set_by") else ""
    if factor != 1.0:
        note = (note + "; " if note else "") + f"{param['name']} × {factor:g}"
    return {
        **base,
        "value": float(param["value"]) * factor,
        "origin": param.get("origin", "assumed"),
        "source": src,
        "note": note[:1000],
    }


def draft(
    design_id: str,
    design: dict[str, Any],
    *,
    configuration: str | None = None,
    bindings: dict[str, dict[str, Any]] | None = None,
) -> tuple[dict[str, Any], list[str], dict[str, Any]]:
    """A ``geometry.spec.v0`` draft, notes, and the design values it bound (for staleness
    checks). ``bindings``: {component id: {"kind": ..., "role": ..., "dims": {dimension:
    parameter name | {"value": ..., ...}}}}."""
    spec = design["spec"]
    version = design.get("version", 1)
    params, notes = parameter_values(design, configuration)
    bindings = bindings or {}
    comps = spec.get("components", [])
    enclosure = next(
        (c["id"] for c in comps if bindings.get(c["id"], {}).get("role") == "envelope"),
        next((c["id"] for c in comps if ENCLOSURE.search(c["name"])), None),
    )
    sub_of = {m: s["id"] for s in spec.get("subsystems", []) for m in s["components"]}
    assemblies: list[dict[str, Any]] = [
        {
            "id": "device",
            "name": "device",
            "parent": None,
            "placement": {"translation": [0.0, 0.0, 0.0]},
            "envelope": _gid(enclosure, "P") if enclosure else None,
        }
    ]
    for s in spec.get("subsystems", []):
        assemblies.append(
            {
                "id": _gid("asm_" + s["id"], "A"),
                "name": s.get("name") or s["id"],
                "parent": "device",
                "subsystem": s["id"],
                "placement": {
                    "translation": [0.0, 0.0, 0.0],
                    "source": {
                        "kind": "engineering_convention",
                        "note": "subsystem frames coincide with the device frame",
                    },
                },
            }
        )
    parts = []
    for c in comps:
        b = bindings.get(c["id"], {})
        kind = b.get("kind") or ("hollow_box" if c["id"] == enclosure else "box")
        short = _short(c["id"])
        dims: dict[str, Any] = {}
        for dname in REQUIRED.get(kind, ()) + tuple(CONVENTION.get(kind, {}).keys()):
            if dname in dims:
                continue
            given = b.get("dims", {}).get(dname)
            if isinstance(given, dict):
                dims[dname] = given
                continue
            if isinstance(given, str):
                if given in params:
                    half = 0.5 if given.endswith("_diameter") and dname == "radius" else 1.0
                    dims[dname] = bind(params[given], design_id, version, half)
                else:
                    dims[dname] = {
                        "value": None,
                        "parameter": given[:24],
                        "required_source": f"design parameter {given} (not in the design)",
                    }
                continue
            found = None
            for word in CONVENTION.get(kind, {}).get(dname, ()):
                name = f"{short}_{word}"
                if name in params:
                    found = bind(
                        params[name], design_id, version, 0.5 if word == "diameter" else 1.0
                    )
                    break
            if found is None and dname in REQUIRED.get(kind, ()):
                found = {
                    "value": None,
                    "required_source": f"{dname} of {c['name']} "
                    "(datasheet, drawing or measurement)",
                }
            if found is not None:
                dims[dname] = found
        absent = [n for n, d in dims.items() if d.get("value") == 0]
        if absent:
            notes.append(
                f"component {c['id']} ({c['name']}) is absent in this configuration "
                f"({', '.join(absent)} = 0): no part"
            )
            continue
        parts.append(
            {
                "id": _gid(c["id"], "P"),
                "name": c["name"][:200],
                "component_id": c["id"],
                "assembly": _gid("asm_" + sub_of[c["id"]], "A") if c["id"] in sub_of else "device",
                "kind": kind,
                "dims": dims,
                "role": "envelope" if c["id"] == enclosure else b.get("role") or "component",
                "placement": (
                    {
                        "translation": [0.0, 0.0, 0.0],
                        "origin": "assumed",
                        "source": {
                            "kind": "engineering_convention",
                            "note": "enclosure at the device origin",
                        },
                    }
                    if c["id"] == enclosure
                    else {"translation": None}
                ),
            }
        )
    if enclosure:  # the enclosure belongs to the device itself, so its envelope covers all
        for p in parts:
            if p["component_id"] == enclosure:
                p["assembly"] = "device"
    out = {
        "schema": "geometry.spec.v0",
        "title": f"{spec['title'][:150]} — geometry",
        "design_id": design_id,
        "design_version": version,
        "concept_id": spec.get("concept_id"),
        "configuration": configuration,
        "parts": parts,
        "assemblies": assemblies,
        "design_interfaces": [
            {"id": i["id"], "source": i["source"], "target": i["target"], "kind": i["kind"]}
            for i in spec.get("interfaces", [])
        ],
        "notes": [n[:1000] for n in notes][:20],
    }
    return out, notes, bound_values(params, out)


def bound_values(params: dict[str, dict[str, Any]], geometry: dict[str, Any]) -> dict[str, Any]:
    """{parameter: value, unit, origin} for every design parameter the geometry binds (absent
    parameters recorded as missing)."""
    names = {
        d["parameter"]
        for p in geometry.get("parts", [])
        for d in p["dims"].values()
        if d.get("parameter")
    }
    out: dict[str, Any] = {}
    for n in sorted(names):
        p = params.get(n)
        out[n] = (
            {"value": p.get("value"), "unit": p.get("unit"), "origin": p.get("origin")}
            if p is not None
            else {"missing": True}
        )
    return out


def digest(x: Any) -> str:
    return hashlib.sha256(json.dumps(x, sort_keys=True).encode()).hexdigest()[:32]
