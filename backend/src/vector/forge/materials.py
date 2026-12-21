"""Materials database for the engineering tools (capability 7). Pure data; no heavy imports.

Typical room-temperature properties of engineering materials (metals and alloys, polymers,
composites, fibres and textiles, elastomers, adhesives, and soft matter: biopolymers, hydrogels and
polymer-solution formers for polymer, rheology and adhesion studies). Each material names its source. Values were transcribed from
the named datasheets and handbooks (typical / nominal values, not minimum design allowables).
For a design that must be certified, use the supplier's certified values. ``cost_usd_kg`` is an
**indicative** bulk price for comparison only, not a quote.

Properties (SI-flavoured units, named in the field):

* ``density_kg_m3``, ``youngs_modulus_gpa``, ``poisson``;
* ``yield_strength_mpa`` (0.2 % offset; for brittle materials and fibres: the tensile
  strength), ``ultimate_strength_mpa``, ``elongation_pct``;
* ``fatigue_strength_mpa`` (and the cycle count it refers to, ``fatigue_cycles``);
* ``thermal_conductivity_w_mk``, ``specific_heat_j_kgk``, ``cte_um_mk`` (10⁻⁶/K) and
  ``max_service_c``;
* adhesives: ``lap_shear_mpa`` on the named substrate.

Missing values are ``None`` (unknown), never guessed.
"""

# ruff: noqa: E501  (data tables: one material per entry)
from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field
from typing import Any

SOURCES: dict[str, str] = {
    "asm-matweb": "ASM Aerospace Specification Metals / MatWeb material datasheet (typical properties)",
    "mmpds": "MMPDS-17, Metallic Materials Properties Development and Standardization (typical values)",
    "ashby": "M. F. Ashby, Materials Selection in Mechanical Design, 5th ed. (2017), data tables "
    "(mid-range typical values)",
    "callister": "W. D. Callister, Materials Science and Engineering, 10th ed., Appendix B",
    "dupont-kevlar": "DuPont, Kevlar Aramid Fiber Technical Guide (Kevlar 49 yarn)",
    "dsm-dyneema": "DSM (Avient), Dyneema SK75 fibre datasheet",
    "toray-t700": "Toray, T700S carbon fibre datasheet; laminate values from Ashby (quasi-isotropic)",
    "sabic-ultem": "SABIC, ULTEM 1000 resin datasheet",
    "henkel-ea9394": "Henkel, LOCTITE EA 9394 AERO technical data sheet",
    "3m-dp420": "3M, Scotch-Weld DP420 technical data sheet",
    "3m-vhb": "3M, VHB tape 4910 technical data sheet",
    "gosline1999": "Gosline J. M. et al., The mechanical design of spider silks, "
    "J. Exp. Biol. 202 (1999) 3295-3303 (Araneus diadematus dragline)",
    "kuo-ma2001": "Kuo C. K. and Ma P. X., Ionically crosslinked alginate hydrogels, "
    "Biomaterials 22 (2001) 511-521 (modulus range)",
    "polymer-handbook": "J. E. Mark (ed.), Physical Properties of Polymers Handbook, 2nd ed. (2007)",
    "prusa-filament": "Prusament PLA / PETG technical data sheets (printed specimen values)",
    "basf-tpu": "BASF, Elastollan 1195A TPU datasheet",
    "indicative": "indicative bulk price for comparison only (no quote)",
}


@dataclass(frozen=True)
class Material:
    id: str
    name: str
    category: (
        str  # metal | polymer | composite | fibre | textile | elastomer | adhesive | bio | foam
    )
    source: str
    density_kg_m3: float
    youngs_modulus_gpa: float | None = None
    poisson: float | None = None
    yield_strength_mpa: float | None = None
    ultimate_strength_mpa: float | None = None
    elongation_pct: float | None = None
    fatigue_strength_mpa: float | None = None
    fatigue_cycles: float | None = None
    thermal_conductivity_w_mk: float | None = None
    specific_heat_j_kgk: float | None = None
    cte_um_mk: float | None = None
    max_service_c: float | None = None
    lap_shear_mpa: float | None = None
    cost_usd_kg: float | None = None
    processes: tuple[str, ...] = ()  # cnc, sheet, cast, fdm, sla, sls, mjf, layup, weave, ...
    notes: str = ""
    tags: tuple[str, ...] = field(default=())

    def as_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["source_text"] = SOURCES.get(self.source, self.source)
        d["cost_source"] = SOURCES["indicative"] if self.cost_usd_kg is not None else None
        return d


M = Material
# fmt: off
_ALL: list[Material] = [
    # ---- aluminium -------------------------------------------------------------------------
    M("al6061-t6", "Aluminium 6061-T6", "metal", "asm-matweb", 2700, 68.9, 0.33, 276, 310, 12,
      96.5, 5e8, 167, 896, 23.6, 150, cost_usd_kg=4.0, processes=("cnc", "sheet", "extrude"),
      tags=("aluminium", "structural")),
    M("al7075-t6", "Aluminium 7075-T6", "metal", "asm-matweb", 2810, 71.7, 0.33, 503, 572, 11,
      159, 5e8, 130, 960, 23.4, 120, cost_usd_kg=7.0, processes=("cnc",),
      tags=("aluminium", "high-strength", "aerospace")),
    M("al2024-t3", "Aluminium 2024-T3", "metal", "asm-matweb", 2780, 73.1, 0.33, 345, 483, 18,
      138, 5e8, 121, 875, 23.2, 120, cost_usd_kg=6.0, processes=("cnc", "sheet"),
      tags=("aluminium", "aerospace", "fatigue")),
    M("al5052-h32", "Aluminium 5052-H32", "metal", "asm-matweb", 2680, 70.3, 0.33, 193, 228, 12,
      117, 5e8, 138, 880, 23.8, 150, cost_usd_kg=4.0, processes=("sheet", "cnc"),
      tags=("aluminium", "formable")),
    # ---- titanium --------------------------------------------------------------------------
    M("ti6al4v", "Titanium Ti-6Al-4V (Grade 5, annealed)", "metal", "asm-matweb", 4430, 113.8,
      0.342, 880, 950, 14, 510, 1e7, 6.7, 526, 8.6, 400, cost_usd_kg=35.0,
      processes=("cnc", "slm"), notes="fatigue: unnotched, Kt=1, R=0.1",
      tags=("titanium", "high-strength", "biocompatible")),
    M("ti-cp2", "Titanium CP Grade 2", "metal", "asm-matweb", 4510, 105, 0.37, 275, 345, 20,
      None, None, 16.4, 523, 8.6, 300, cost_usd_kg=25.0, processes=("cnc", "sheet"),
      tags=("titanium", "corrosion")),
    # ---- steels ----------------------------------------------------------------------------
    M("steel-4130", "Steel AISI 4130 (normalized)", "metal", "asm-matweb", 7850, 205, 0.29, 435,
      670, 25.5, None, None, 42.7, 477, 12.2, 400, cost_usd_kg=3.0,
      processes=("cnc", "tube", "weld"), tags=("steel", "chromoly", "tube")),
    M("steel-4340", "Steel AISI 4340 (Q&T 425 °C)", "metal", "asm-matweb", 7850, 205, 0.29, 1365,
      1469, 10, None, None, 44.5, 475, 12.3, 400, cost_usd_kg=4.0, processes=("cnc",),
      tags=("steel", "high-strength", "shafts")),
    M("steel-1018", "Steel AISI 1018 (cold drawn)", "metal", "asm-matweb", 7870, 205, 0.29, 370,
      440, 15, None, None, 51.9, 486, 12.0, 400, cost_usd_kg=1.5, processes=("cnc", "weld"),
      tags=("steel", "mild")),
    M("ss304", "Stainless steel 304 (annealed)", "metal", "asm-matweb", 8000, 193, 0.29, 215, 505,
      70, 241, 1e8, 16.2, 500, 17.3, 870, cost_usd_kg=4.5, processes=("cnc", "sheet", "weld"),
      tags=("stainless", "corrosion")),
    M("ss316l", "Stainless steel 316L (annealed)", "metal", "asm-matweb", 8000, 193, 0.3, 170, 485,
      40, None, None, 16.3, 500, 16.0, 870, cost_usd_kg=6.0, processes=("cnc", "sheet", "slm"),
      tags=("stainless", "biocompatible")),
    M("ss17-4ph", "Stainless steel 17-4PH (H1025)", "metal", "asm-matweb", 7800, 196, 0.27, 1000,
      1070, 12, None, None, 18.3, 460, 10.8, 315, cost_usd_kg=8.0, processes=("cnc", "slm"),
      tags=("stainless", "high-strength")),
    # ---- other metals -----------------------------------------------------------------------
    M("mg-az31b", "Magnesium AZ31B (sheet, H24)", "metal", "asm-matweb", 1770, 45, 0.35, 220, 290,
      15, 90, 1e7, 96, 1000, 26, 120, cost_usd_kg=6.0, processes=("cnc", "sheet"),
      notes="flammable as fine chips/powder", tags=("magnesium", "lightweight")),
    M("cu-c110", "Copper C110 (annealed)", "metal", "asm-matweb", 8890, 115, 0.31, 69, 220, 50,
      None, None, 388, 385, 17.0, 200, cost_usd_kg=10.0, processes=("cnc", "sheet"),
      tags=("copper", "conductor", "thermal")),
    M("inconel718", "Inconel 718 (aged)", "metal", "asm-matweb", 8190, 200, 0.29, 1034, 1241, 12,
      None, None, 11.4, 435, 13.0, 650, cost_usd_kg=40.0, processes=("cnc", "slm"),
      tags=("nickel", "high-temperature")),
    M("nitinol", "Nitinol (superelastic, austenite)", "metal", "callister", 6450, 75, 0.33, 560,
      1000, 15, None, None, 18, 320, 11, 100, cost_usd_kg=400.0, processes=("wire",),
      notes="shape-memory alloy; elastic modulus differs strongly between phases",
      tags=("smart", "actuator")),
    # ---- composites -------------------------------------------------------------------------
    M("cfrp-qi", "CFRP T700/epoxy, quasi-isotropic laminate", "composite", "toray-t700", 1550, 50,
      0.3, 600, 600, 1.2, 300, 1e6, 5, 1000, 2.0, 120, cost_usd_kg=40.0, processes=("layup",),
      notes="in-plane typical; strength = laminate first-ply failure is lower; brittle",
      tags=("carbon", "lightweight", "stiff")),
    M("cfrp-ud", "CFRP T700/epoxy, unidirectional (fibre direction)", "composite", "toray-t700",
      1550, 135, 0.3, 2550, 2550, 1.7, None, None, 7, 1000, 0.0, 120, cost_usd_kg=40.0,
      processes=("layup", "pultrude"), tags=("carbon", "unidirectional")),
    M("gfrp-qi", "GFRP E-glass/epoxy, quasi-isotropic", "composite", "ashby", 1900, 20, 0.3, 300,
      300, 2, None, None, 0.4, 1000, 12, 120, cost_usd_kg=8.0, processes=("layup",),
      tags=("glass", "insulator")),
    M("aramid-epoxy", "Aramid (Kevlar 49)/epoxy, quasi-isotropic", "composite", "ashby", 1380,
      28, 0.3, 450, 450, 1.8, None, None, 0.5, 1100, 4, 120, cost_usd_kg=45.0,
      processes=("layup",), tags=("aramid", "impact")),
    # ---- engineering polymers ----------------------------------------------------------------
    M("pa12-sls", "Nylon PA12 (SLS printed)", "polymer", "polymer-handbook", 1010, 1.7, 0.4, 48,
      48, 20, None, None, 0.23, 1700, 110, 80, cost_usd_kg=70.0, processes=("sls", "mjf"),
      tags=("nylon", "printable")),
    M("pa66", "Nylon PA66 (dry as moulded)", "polymer", "ashby", 1140, 2.9, 0.4, 80, 85, 60, None,
      None, 0.25, 1670, 80, 100, cost_usd_kg=3.5, processes=("mould", "cnc"),
      notes="absorbs water: stiffness and strength drop when conditioned",
      tags=("nylon", "bearing")),
    M("pom", "Acetal POM homopolymer", "polymer", "ashby", 1420, 3.1, 0.35, 70, 70, 30, None,
      None, 0.31, 1460, 110, 90, cost_usd_kg=3.0, processes=("cnc", "mould"),
      tags=("low-friction", "gears")),
    M("peek", "PEEK (unfilled)", "polymer", "ashby", 1300, 3.7, 0.4, 100, 100, 30, None, None,
      0.25, 1340, 47, 250, cost_usd_kg=90.0, processes=("cnc", "mould", "fdm"),
      tags=("high-temperature", "biocompatible")),
    M("pei-ultem1000", "PEI (ULTEM 1000)", "polymer", "sabic-ultem", 1270, 3.6, 0.36, 110, 110,
      60, None, None, 0.22, 2000, 56, 170, cost_usd_kg=40.0, processes=("cnc", "fdm", "mould"),
      tags=("flame-retardant", "high-temperature")),
    M("pc", "Polycarbonate", "polymer", "ashby", 1200, 2.4, 0.37, 62, 66, 110, None, None, 0.2,
      1250, 68, 120, cost_usd_kg=3.5, processes=("cnc", "mould", "sheet"),
      tags=("impact", "transparent", "visor")),
    M("abs", "ABS (moulded)", "polymer", "ashby", 1050, 2.2, 0.35, 40, 43, 20, None, None, 0.17,
      1400, 90, 80, cost_usd_kg=2.5, processes=("mould", "fdm"), tags=("printable",)),
    M("pla-printed", "PLA (FDM printed, XY)", "polymer", "prusa-filament", 1240, 2.3, 0.36, 57,
      57, 3, None, None, 0.13, 1800, 68, 50, cost_usd_kg=25.0, processes=("fdm",),
      notes="printed in-plane; through layers (Z) about half the strength",
      tags=("printable", "prototype")),
    M("petg-printed", "PETG (FDM printed, XY)", "polymer", "prusa-filament", 1270, 1.9, 0.38, 47,
      47, 6, None, None, 0.2, 1200, 68, 68, cost_usd_kg=25.0, processes=("fdm",),
      tags=("printable", "tough")),
    M("uhmwpe", "UHMW polyethylene", "polymer", "ashby", 935, 0.7, 0.46, 22, 40, 300, None, None,
      0.41, 1900, 200, 80, cost_usd_kg=6.0, processes=("cnc",), tags=("low-friction", "wear")),
    # ---- fibres and textiles -----------------------------------------------------------------
    M("kevlar49", "Kevlar 49 aramid fibre", "fibre", "dupont-kevlar", 1440, 112, None, 3000, 3000,
      2.4, None, None, 0.04, 1420, -2.0, 160, cost_usd_kg=40.0, processes=("weave",),
      notes="tensile values of yarn; UV and moisture degrade it", tags=("aramid", "textile")),
    M("dyneema-sk75", "Dyneema SK75 UHMWPE fibre", "fibre", "dsm-dyneema", 975, 116, None, 3600,
      3600, 3.6, None, None, 20, 1850, -12, 70, cost_usd_kg=60.0, processes=("weave", "braid"),
      notes="creeps under sustained load; low melting point (~145 °C)",
      tags=("uhmwpe", "textile", "cut-resistant")),
    M("nylon66-fibre", "Nylon 6,6 industrial fibre", "fibre", "ashby", 1140, 5, None, 900, 900,
      18, None, None, 0.25, 1670, 80, 100, cost_usd_kg=5.0, processes=("weave",),
      tags=("textile", "elastic")),
    M("cordura-500d", "Nylon 6,6 Cordura 500D woven fabric", "textile", "ashby", 1140, None,
      None, None, None, None, None, None, 0.25, 1670, None, 100, cost_usd_kg=15.0,
      processes=("sew",), notes="areal density ~ 220 g/m²; strength is per width (N/5 cm)",
      tags=("textile", "abrasion")),
    M("spandex", "Spandex / elastane fibre", "fibre", "polymer-handbook", 1210, 0.03, None, 60,
      60, 600, None, None, None, None, None, 120, cost_usd_kg=8.0, processes=("knit",),
      tags=("elastic", "textile", "garment")),
    # ---- elastomers ---------------------------------------------------------------------------
    M("tpu-95a", "TPU 95A (Elastollan 1195A)", "elastomer", "basf-tpu", 1210, 0.06, 0.48, None,
      50, 500, None, None, 0.2, 1800, 150, 80, cost_usd_kg=6.0, processes=("fdm", "mould"),
      notes="modulus is the 100 % secant value region (approx.)",
      tags=("elastomer", "printable", "padding")),
    M("silicone-50a", "Silicone rubber, Shore 50A", "elastomer", "ashby", 1150, 0.002, 0.49, None,
      7, 400, None, None, 0.2, 1300, 250, 200, cost_usd_kg=10.0, processes=("cast", "mould"),
      tags=("elastomer", "skin-contact")),
    M("natural-rubber", "Natural rubber (vulcanized)", "elastomer", "ashby", 930, 0.0015, 0.49,
      None, 25, 700, None, None, 0.13, 1880, 220, 80, cost_usd_kg=2.5, processes=("mould",),
      tags=("elastomer",)),
    M("neoprene", "Neoprene (polychloroprene)", "elastomer", "ashby", 1240, 0.003, 0.49, None, 15,
      400, None, None, 0.19, 2140, 200, 100, cost_usd_kg=4.0, processes=("mould", "sheet"),
      tags=("elastomer", "padding")),
    # ---- foams -------------------------------------------------------------------------------
    M("eva-foam", "EVA foam (closed cell, ~100 kg/m³)", "foam", "ashby", 100, 0.003, 0.1, None, 1,
      None, None, None, 0.04, 2000, None, 60, cost_usd_kg=8.0, processes=("cut",),
      tags=("padding", "comfort")),
    M("pu-foam-rigid", "Rigid PU foam (~70 kg/m³)", "foam", "ashby", 70, 0.02, 0.3, 0.5, 0.5, 5,
      None, None, 0.025, 1400, 70, 100, cost_usd_kg=5.0, processes=("cast", "cut"),
      tags=("insulation", "core")),
    # ---- adhesives -----------------------------------------------------------------------------
    M("ea9394", "LOCTITE EA 9394 AERO epoxy paste", "adhesive", "henkel-ea9394", 1360, 4.2, None,
      None, 46, None, None, None, None, None, None, 177, lap_shear_mpa=29, cost_usd_kg=150.0,
      notes="lap shear on etched aluminium at 24 °C", tags=("epoxy", "structural-adhesive")),
    M("dp420", "3M Scotch-Weld DP420 epoxy", "adhesive", "3m-dp420", 1100, None, None, None, None,
      None, None, None, None, None, None, 120, lap_shear_mpa=31, cost_usd_kg=120.0,
      notes="overlap shear on etched aluminium at room temperature",
      tags=("epoxy", "structural-adhesive", "tough")),
    M("vhb-4910", "3M VHB 4910 acrylic foam tape", "adhesive", "3m-vhb", 960, None, None, None,
      None, None, None, None, None, None, None, 90, lap_shear_mpa=0.48, cost_usd_kg=None,
      notes="dynamic overlap shear on stainless steel", tags=("tape", "pressure-sensitive")),
    M("cyanoacrylate", "Cyanoacrylate (ethyl, general purpose)", "adhesive", "polymer-handbook",
      1060, None, None, None, None, None, None, None, None, None, None, 80, lap_shear_mpa=20,
      cost_usd_kg=100.0, notes="lap shear on steel (typical); brittle, poor peel",
      tags=("instant", "soft-matter")),
    # ---- soft matter: biopolymers, hydrogels and fibres (polymer / rheology / adhesion science) --
    M("spider-silk-dragline", "Spider dragline silk (Araneus diadematus)", "bio", "gosline1999",
      1300, 10, None, 1100, 1100, 27, None, None, None, None, None, None,
      notes="toughness ~160 MJ/m³; natural fibre, properties vary with humidity and species",
      tags=("silk", "bio", "soft-matter")),
    M("silkworm-silk", "Silkworm silk (Bombyx mori, degummed)", "bio", "gosline1999", 1300, 7,
      None, 600, 600, 18, None, None, None, None, None, None, notes="toughness ~70 MJ/m³",
      tags=("silk", "bio", "soft-matter")),
    M("alginate-gel", "Calcium alginate hydrogel (2 % w/v)", "bio", "kuo-ma2001", 1020, 0.0001,
      0.45, None, 0.1, None, None, None, 0.6, 4000, None, 50,
      notes="modulus 1-1000 kPa depending on concentration and crosslinking; mostly water",
      tags=("hydrogel", "soft-matter")),
    M("pva", "Polyvinyl alcohol film (dry)", "polymer", "polymer-handbook", 1270, 2.5, None, None,
      55, 200, None, None, 0.2, 1650, 70, 60,
      notes="water-soluble; properties drop sharply with humidity",
      tags=("water-soluble", "soft-matter")),
    M("peo", "Polyethylene oxide (high molecular weight)", "polymer", "polymer-handbook", 1210,
      0.4, None, None, 15, 700, None, None, 0.2, 2000, 150, 50,
      notes="aqueous solutions are strongly shear-thinning and viscoelastic",
      tags=("shear-thinning", "soft-matter")),
]

# fmt: on

_BY_ID = {m.id: m for m in _ALL}
_ALIASES = {
    "aluminium": "al6061-t6",
    "aluminum": "al6061-t6",
    "6061": "al6061-t6",
    "7075": "al7075-t6",
    "titanium": "ti6al4v",
    "ti64": "ti6al4v",
    "steel": "steel-4130",
    "stainless": "ss304",
    "carbon fibre": "cfrp-qi",
    "carbon fiber": "cfrp-qi",
    "cfrp": "cfrp-qi",
    "pla": "pla-printed",
    "petg": "petg-printed",
    "nylon": "pa12-sls",
    "kevlar": "kevlar49",
    "dyneema": "dyneema-sk75",
    "tpu": "tpu-95a",
    "silicone": "silicone-50a",
    "spider silk": "spider-silk-dragline",
    "magnesium": "mg-az31b",
    "copper": "cu-c110",
    "peek": "peek",
    "polycarbonate": "pc",
}


def _norm(text: str) -> str:
    t = text.strip().lower()
    for word, short in (("aluminium", "al"), ("aluminum", "al"), ("stainless steel", "ss")):
        t = t.replace(word, short)
    return re.sub(r"[^a-z0-9]", "", t)


_BY_NORM = {_norm(m.id): m for m in _ALL}


def get(key: str) -> Material | None:
    """By id, alias, or a spelling that differs only in case, spaces and punctuation
    ("Ti-6Al-4V", "steel 4340", "aluminium 6061-T6")."""
    k = key.strip().lower()
    hit = _BY_ID.get(k) or _BY_ID.get(_ALIASES.get(k, ""))
    if hit is not None:
        return hit
    n = _norm(key)
    if not n:
        return None
    if n in _BY_NORM:
        return _BY_NORM[n]
    names = [m for m in _ALL if _norm(m.name).startswith(n)]
    return names[0] if len(names) == 1 else None


def all_materials() -> list[Material]:
    return list(_ALL)


PROPERTY_UNITS = {
    "density_kg_m3": "kg/m^3",
    "youngs_modulus_gpa": "GPa",
    "yield_strength_mpa": "MPa",
    "ultimate_strength_mpa": "MPa",
    "fatigue_strength_mpa": "MPa",
    "thermal_conductivity_w_mk": "W/(m*K)",
    "specific_heat_j_kgk": "J/(kg*K)",
    "cte_um_mk": "um/(m*K)",
    "max_service_c": "degC",
    "lap_shear_mpa": "MPa",
    "cost_usd_kg": "USD/kg",
    "cost_per_m3": "USD/m^3",
    "elongation_pct": "%",
}

# Ashby performance indices (larger is better): name -> (numerator property, exponent n,
# denominator property, exponent m); index = P^n / Q^m
# fmt: off
INDICES: dict[str, tuple[str, float, str, float, str]] = {
    "stiff_light_tie": ("youngs_modulus_gpa", 1.0, "density_kg_m3", 1.0, "E/ρ: tie, given stiffness"),
    "stiff_light_beam": ("youngs_modulus_gpa", 0.5, "density_kg_m3", 1.0, "E^½/ρ: beam, given stiffness"),
    "stiff_light_panel": ("youngs_modulus_gpa", 1 / 3, "density_kg_m3", 1.0, "E^⅓/ρ: plate, given stiffness"),
    "strong_light_tie": ("yield_strength_mpa", 1.0, "density_kg_m3", 1.0, "σy/ρ: tie, given strength"),
    "strong_light_beam": ("yield_strength_mpa", 2 / 3, "density_kg_m3", 1.0, "σy^⅔/ρ: beam, given strength"),
    "strong_cheap_beam": ("yield_strength_mpa", 2 / 3, "cost_per_m3", 1.0, "σy^⅔/(Cρ): beam, cheap"),
    "spring": ("yield_strength_mpa", 2.0, "youngs_modulus_gpa", 1.0, "σy²/E: elastic energy storage"),
    "heat_spreader": ("thermal_conductivity_w_mk", 1.0, "density_kg_m3", 1.0, "k/ρ: light heat spreader"),
}
# fmt: on


def _value(m: Material, prop: str) -> float | None:
    if prop == "cost_per_m3":
        return m.cost_usd_kg * m.density_kg_m3 if m.cost_usd_kg is not None else None
    v = getattr(m, prop, None)
    return float(v) if isinstance(v, int | float) else None


def select(
    index: str,
    *,
    categories: list[str] | None = None,
    minimum: dict[str, float] | None = None,
    maximum: dict[str, float] | None = None,
    limit: int = 10,
) -> dict[str, Any]:
    """Ashby-style selection: screen by limits, rank by a performance index."""
    if index not in INDICES:
        raise KeyError(f"unknown index {index!r}; known: {sorted(INDICES)}")
    num, n, den, mexp, text = INDICES[index]
    ranked: list[dict[str, Any]] = []
    excluded: list[dict[str, str]] = []
    for mat in _ALL:
        if categories and mat.category not in categories:
            continue
        reason = None
        for prop, lo in (minimum or {}).items():
            v = _value(mat, prop)
            if v is None or v < lo:
                reason = f"{prop} {'unknown' if v is None else v} < {lo}"
                break
        for prop, hi in (maximum or {}).items():
            if reason:
                break
            v = _value(mat, prop)
            if v is None or v > hi:
                reason = f"{prop} {'unknown' if v is None else v} > {hi}"
        p, q = _value(mat, num), _value(mat, den)
        if reason is None and (p is None or q is None or q <= 0 or p <= 0):
            reason = f"{num} or {den} unknown"
        if reason:
            excluded.append({"id": mat.id, "reason": reason})
            continue
        assert p is not None and q is not None
        ranked.append(
            {
                "id": mat.id,
                "name": mat.name,
                "category": mat.category,
                "index": p**n / q**mexp,
                "numerator": p,
                "denominator": q,
                "source": mat.source,
            }
        )
    ranked.sort(key=lambda r: -r["index"])
    return {
        "index": index,
        "formula": text,
        "units": f"({PROPERTY_UNITS.get(num, num)})^{n:g} / ({PROPERTY_UNITS.get(den, den)})^{mexp:g}",
        "ranked": ranked[:limit],
        "screened_out": excluded,
        "method": "Ashby performance index over the screened candidates (M. F. Ashby, "
        "Materials Selection in Mechanical Design)",
    }
