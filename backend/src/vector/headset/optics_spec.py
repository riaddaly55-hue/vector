"""Request for the display optics calculation; the ray tracing itself runs in the forge worker
(``vector.forge.ops.optics``, Optiland)."""

from __future__ import annotations

import math
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

Num = Annotated[float, Field(allow_inf_nan=False)]

#: index at 587.6 nm, Abbe number, density g/cm³ (catalogue values; checked against Optiland's
#: glass data in the tests where it has the material)
GLASSES = {
    "pmma": (1.4918, 57.4, 1.19),
    "polycarbonate": (1.5855, 29.9, 1.20),
    "coc": (1.5333, 56.2, 1.02),
    "n-bk7": (1.5168, 64.17, 2.51),
    "n-sf11": (1.7847, 25.68, 3.22),
    "n-lak22": (1.6511, 55.89, 3.77),
}
Glass = Literal["pmma", "polycarbonate", "coc", "n-bk7", "n-sf11", "n-lak22"]


class OpticsSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: Literal["singlet", "aspheric", "eyepiece", "birdbath", "combiner"] = "aspheric"
    focal_mm: Num = Field(40.0, ge=5, le=500)
    lens_mm: Num = Field(45.0, ge=3, le=300, description="clear diameter of lens or mirror")
    glass: Glass = "pmma"
    eye_relief_mm: Num = Field(15.0, ge=2, le=1000, description="eye pupil to the first surface")
    pupil_mm: Num = Field(4.0, ge=1, le=8)
    display_w_mm: Num = Field(45.0, ge=1, le=400)
    display_h_mm: Num = Field(45.0, ge=1, le=400)
    pixels_w: int = Field(1440, ge=16, le=16384)
    pixels_h: int = Field(1440, ge=16, le=16384)
    image_m: Num = Field(2.0, ge=0.1, le=1000, description="distance of the virtual image")
    tilt_deg: Num = Field(25.0, ge=5, le=45, description="combiner: tilt of the mirror")
    splitter_r: Num = Field(0.5, ge=0.02, le=0.98, description="reflectance, birdbath splitter")
    mirror_r: Num = Field(0.5, ge=0.02, le=1, description="reflectance of the curved mirror")
    display_nits: Num = Field(500.0, ge=0.1, le=1e7)
    ambient_nits: Num = Field(100.0, ge=0, le=1e6, description="luminance of the scene behind")

    @model_validator(mode="after")
    def _fits(self) -> OpticsSpec:
        if self.kind in ("singlet", "aspheric") and self.lens_mm > 2.2 * self.focal_mm:
            raise ValueError("lens_mm may be at most 2.2 times the focal length for a single lens")
        if self.kind == "birdbath" and self.focal_mm < 0.5 * self.lens_mm:
            raise ValueError("birdbath: the focal length must be at least half the mirror diameter")
        return self


def see_through(s: OpticsSpec) -> tuple[float, float]:
    """Share of display light and of outside light that reaches the eye."""
    if s.kind == "birdbath":
        return s.splitter_r * s.mirror_r * (1 - s.splitter_r), (1 - s.splitter_r) * (1 - s.mirror_r)
    if s.kind == "combiner":
        return s.mirror_r, 1 - s.mirror_r
    n = GLASSES[s.glass][0]
    faces = 6 if s.kind == "eyepiece" else 2
    return (1 - ((n - 1) / (n + 1)) ** 2) ** faces, 0.0


def simple_fov(size_mm: float, focal_mm: float) -> float:
    """Full angle in degrees without distortion."""
    return math.degrees(2 * math.atan(size_mm / 2 / focal_mm))
