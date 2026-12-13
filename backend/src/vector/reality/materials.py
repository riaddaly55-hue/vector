"""Materials: how a surface looks (PBR appearance) kept apart from what it is (engineering data).

Appearance follows the glTF 2.0 metallic-roughness model and its common extensions
(clearcoat, transmission and index of refraction, emissive strength), so a scene maps to glTF
and to any physically based renderer without loss. Colours are sRGB hex strings as an artist
would give them; renderers convert to linear.

Engineering data (density, elastic modulus, Poisson ratio, yield strength) are **typical
handbook values**: each record says so and names its basis. They are adequate for mass
estimates and illustrative calculations, never for a design decision about a specific grade,
heat treatment or supplier. A material can be appearance-only (``physical`` is ``None``), and a
convincing render says nothing about engineering accuracy.
"""

from __future__ import annotations

import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

_HEX = re.compile(r"^#[0-9A-Fa-f]{6}$")

TYPICAL = "typical handbook value"
BASIS = (
    "typical room-temperature values from general engineering handbooks and producer data "
    "sheets for the named grade; actual values depend on grade, treatment and supplier"
)


class NormalDetail(BaseModel):
    """Procedural surface relief, rendered as a normal map; it never changes the geometry."""

    model_config = ConfigDict(extra="forbid")
    kind: Literal["none", "brushed", "cast", "machined"] = "none"
    strength: float = Field(0.0, ge=0.0, le=2.0)
    scale_m: float = Field(0.002, gt=0.0, le=1.0)  # size of one texture tile in metres


class Appearance(BaseModel):
    model_config = ConfigDict(extra="forbid")
    base_color: str = "#B0B0B0"
    metallic: float = Field(0.0, ge=0.0, le=1.0)
    roughness: float = Field(0.5, ge=0.0, le=1.0)
    normal: NormalDetail = NormalDetail()
    opacity: float = Field(1.0, ge=0.0, le=1.0)
    transmission: float = Field(0.0, ge=0.0, le=1.0)
    ior: float = Field(1.5, ge=1.0, le=2.5)
    clearcoat: float = Field(0.0, ge=0.0, le=1.0)
    clearcoat_roughness: float = Field(0.0, ge=0.0, le=1.0)
    emissive: str = "#000000"
    emissive_intensity: float = Field(0.0, ge=0.0, le=20.0)

    @field_validator("base_color", "emissive")
    @classmethod
    def _hex(cls, v: str) -> str:
        if not _HEX.match(v):
            raise ValueError("colours are sRGB hex strings like #A1B2C3")
        return v.upper()


class Physical(BaseModel):
    model_config = ConfigDict(extra="forbid")
    density_kg_m3: float = Field(gt=0)
    youngs_modulus_pa: float | None = Field(None, gt=0)
    poisson_ratio: float | None = Field(None, gt=0, lt=0.5)
    yield_strength_pa: float | None = Field(None, gt=0)
    status: str = TYPICAL
    basis: str = BASIS


class Material(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str = Field(pattern=r"^[a-z][a-z0-9_]{0,39}$")
    name: str = Field(min_length=1, max_length=80)
    appearance: Appearance
    physical: Physical | None = None
    note: str = ""


def _m(mid: str, name: str, app: Appearance, phys: Physical | None, note: str = "") -> Material:
    return Material(id=mid, name=name, appearance=app, physical=phys, note=note)


LIBRARY: dict[str, Material] = {
    m.id: m
    for m in (
        _m(
            "steel_1045",
            "Steel, AISI 1045 (normalised)",
            Appearance(
                base_color="#A9ADB1",
                metallic=1.0,
                roughness=0.32,
                normal=NormalDetail(kind="machined", strength=0.35, scale_m=0.004),
            ),
            Physical(
                density_kg_m3=7850,
                youngs_modulus_pa=205e9,
                poisson_ratio=0.29,
                yield_strength_pa=450e6,
            ),
        ),
        _m(
            "steel_hardened",
            "Steel, case-hardened gear steel (16MnCr5 class)",
            Appearance(
                base_color="#8E9296",
                metallic=1.0,
                roughness=0.22,
                normal=NormalDetail(kind="machined", strength=0.25, scale_m=0.003),
            ),
            Physical(
                density_kg_m3=7850,
                youngs_modulus_pa=210e9,
                poisson_ratio=0.3,
                yield_strength_pa=635e6,
            ),
            "core yield strength; the hardened case is much harder",
        ),
        _m(
            "brass_c360",
            "Brass, C36000 free-machining",
            Appearance(
                base_color="#D9B45A",
                metallic=1.0,
                roughness=0.28,
                normal=NormalDetail(kind="machined", strength=0.3, scale_m=0.004),
            ),
            Physical(
                density_kg_m3=8500,
                youngs_modulus_pa=97e9,
                poisson_ratio=0.31,
                yield_strength_pa=310e6,
            ),
        ),
        _m(
            "aluminium_6061",
            "Aluminium 6061-T6, black anodised",
            Appearance(
                base_color="#2A2C2F",
                metallic=0.6,
                roughness=0.45,
                normal=NormalDetail(kind="brushed", strength=0.4, scale_m=0.02),
            ),
            Physical(
                density_kg_m3=2700,
                youngs_modulus_pa=68.9e9,
                poisson_ratio=0.33,
                yield_strength_pa=276e6,
            ),
        ),
        _m(
            "aluminium_raw",
            "Aluminium 6061-T6, bare",
            Appearance(
                base_color="#C9CCCF",
                metallic=1.0,
                roughness=0.38,
                normal=NormalDetail(kind="brushed", strength=0.5, scale_m=0.02),
            ),
            Physical(
                density_kg_m3=2700,
                youngs_modulus_pa=68.9e9,
                poisson_ratio=0.33,
                yield_strength_pa=276e6,
            ),
        ),
        _m(
            "cast_iron",
            "Grey cast iron, EN-GJL-250",
            Appearance(
                base_color="#55585B",
                metallic=0.85,
                roughness=0.62,
                normal=NormalDetail(kind="cast", strength=0.6, scale_m=0.01),
            ),
            Physical(density_kg_m3=7200, youngs_modulus_pa=110e9, poisson_ratio=0.26),
            "brittle: no yield point; tensile strength about 250 MPa",
        ),
        _m(
            "acetal_pom",
            "Acetal (POM-C), natural",
            Appearance(base_color="#ECE8DD", metallic=0.0, roughness=0.42, clearcoat=0.2),
            Physical(
                density_kg_m3=1410,
                youngs_modulus_pa=2.8e9,
                poisson_ratio=0.35,
                yield_strength_pa=65e6,
            ),
        ),
        _m(
            "nylon_pa66",
            "Nylon PA66, black",
            Appearance(base_color="#1C1C1E", metallic=0.0, roughness=0.55),
            Physical(
                density_kg_m3=1140,
                youngs_modulus_pa=3.0e9,
                poisson_ratio=0.39,
                yield_strength_pa=80e6,
            ),
            "dry as moulded; properties fall as it absorbs moisture",
        ),
        _m(
            "acrylic_clear",
            "Acrylic (PMMA), clear",
            Appearance(
                base_color="#FFFFFF",
                metallic=0.0,
                roughness=0.04,
                transmission=0.92,
                ior=1.49,
                opacity=1.0,
            ),
            Physical(density_kg_m3=1180, youngs_modulus_pa=3.1e9, poisson_ratio=0.37),
        ),
        _m(
            "indicator_amber",
            "Indicator light (appearance only)",
            Appearance(
                base_color="#3A2A10",
                metallic=0.0,
                roughness=0.3,
                emissive="#FFA640",
                emissive_intensity=3.0,
            ),
            None,
            "appearance only: not an engineering material",
        ),
    )
}

ALIASES: dict[str, str] = {
    "steel": "steel_1045",
    "carbon steel": "steel_1045",
    "hardened steel": "steel_hardened",
    "brass": "brass_c360",
    "aluminium": "aluminium_raw",
    "aluminum": "aluminium_raw",
    "anodised aluminium": "aluminium_6061",
    "anodized aluminum": "aluminium_6061",
    "cast iron": "cast_iron",
    "iron": "cast_iron",
    "acetal": "acetal_pom",
    "pom": "acetal_pom",
    "delrin": "acetal_pom",
    "nylon": "nylon_pa66",
    "plastic": "acetal_pom",
    "acrylic": "acrylic_clear",
    "perspex": "acrylic_clear",
    "فولاذ": "steel_1045",
    "صلب": "steel_1045",
    "حديد": "cast_iron",
    "نحاس": "brass_c360",
    "نحاس أصفر": "brass_c360",
    "ألومنيوم": "aluminium_raw",
    "الومنيوم": "aluminium_raw",
    "ألمنيوم": "aluminium_raw",
    "نايلون": "nylon_pa66",
    "بلاستيك": "acetal_pom",
}


def resolve(name: str) -> Material | None:
    key = name.strip().lower()
    if key in LIBRARY:
        return LIBRARY[key]
    alias = ALIASES.get(key)
    return LIBRARY[alias] if alias else None
