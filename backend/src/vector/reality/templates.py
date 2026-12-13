"""Assembly templates: a validated structured request in, a complete scene document out.

``gear_train`` builds a row of meshing external spur gears (two gears = the gear pair), each on
its own shaft between two side plates on a base plate:

* gear *i* sits at ``x_i`` on the line of centres, with ``x_{i+1} − x_i = m(z_i + z_{i+1})/2``
  (the standard centre distance; a pair may request a larger one);
* every shaft turns about world +Y on a revolute joint to the ground; each gear is rigidly
  mounted on its shaft;
* gear *i+1* is coupled to gear *i* with ratio ``−z_i/z_{i+1}`` and starts at
  ``q⁰_{i+1} = π + π/z_{i+1} − (z_i/z_{i+1})·q⁰_i``, so a tooth space faces the driving tooth;
* the first shaft is driven at a constant speed.

Critical values (tooth counts, module) must come from the request; nothing here invents them.
Non-critical values the request leaves out get stated defaults, recorded as ``default`` with the
reason, and every value derived from others is recorded with its formula. The frame (plates,
base, shaft diameter, clearances) is proportioned from the gears; it is a support for the
demonstration, not a designed housing (no bearings, fasteners or load analysis).
"""

from __future__ import annotations

import math
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from vector.reality import gears as G
from vector.reality import materials as MAT
from vector.reality.scene import (
    Component,
    Driver,
    Explode,
    GearCoupling,
    Generator,
    Joint,
    Parameter,
    SceneDocument,
    Template,
    Transform,
)

Source = Literal["user", "default", "assumed_by_request", "derived"]
MM = 0.001
SQ = math.sqrt(0.5)
ROT_X_NEG_90 = (-SQ, 0.0, 0.0, SQ)  # local +Z -> world +Y (gears, shafts)
ROT_X_POS_90 = (SQ, 0.0, 0.0, SQ)  # local +Y -> world +Z (side plates)

DEFAULTS = {
    "pressure_angle_deg": (20.0, "ISO 53 standard basic rack pressure angle"),
    "face_width_modules": (8.0, "face width of 8 modules, within the usual 6–12 range"),
    "backlash_modules": (0.05, "circular backlash allowance of 0.05 module per gear"),
    "driver_rpm": (12.0, "a slow demonstration speed for the driving gear"),
}


class GearTrainRequest(BaseModel):
    """What a user (or Core, from a sentence) asked for. Lengths in mm, angles in degrees."""

    model_config = ConfigDict(extra="forbid")
    name: str = Field("Gear assembly", min_length=1, max_length=120)
    teeth: list[int] = Field(min_length=2, max_length=12)
    module_mm: float = Field(gt=0)
    pressure_angle_deg: float | None = None
    face_width_mm: float | None = None
    backlash_mm: float | None = None
    shaft_diameter_mm: float | None = None
    centre_distance_mm: float | None = None  # pairs only; default: standard
    driver_rpm: float | None = None
    gear_materials: list[str] = Field(default_factory=list, max_length=12)
    frame_material: str | None = None
    sources: dict[str, Source] = Field(default_factory=dict)

    @field_validator("teeth")
    @classmethod
    def _teeth(cls, v: list[int]) -> list[int]:
        if any(not 6 <= z <= 400 for z in v):
            raise ValueError("every gear needs between 6 and 400 teeth")
        return v

    @model_validator(mode="after")
    def _checks(self) -> GearTrainRequest:
        if not 0.2 <= self.module_mm <= 50:
            raise ValueError("module must be between 0.2 and 50 mm")
        if self.centre_distance_mm is not None and len(self.teeth) != 2:
            raise ValueError("a centre distance can only be given for a gear pair")
        if self.driver_rpm is not None and not 0 < abs(self.driver_rpm) <= 6000:
            raise ValueError("driver speed must be between 0 and 6000 rpm")
        for m in [*self.gear_materials, *([self.frame_material] if self.frame_material else [])]:
            if MAT.resolve(m) is None:
                raise ValueError(f"unknown material {m!r}")
        return self


class TemplateError(ValueError):
    pass


def _src(req: GearTrainRequest, key: str, given: bool) -> Source:
    if not given:
        return "default"
    return req.sources.get(key, "user")


def build_gear_train(req: GearTrainRequest) -> tuple[SceneDocument, list[G.PairAnalysis]]:
    """Build the scene, or raise :class:`TemplateError` if any pair would not mesh."""
    m = req.module_mm * MM
    n = len(req.teeth)
    pa_deg = (
        req.pressure_angle_deg
        if req.pressure_angle_deg is not None
        else DEFAULTS["pressure_angle_deg"][0]
    )
    if not 14.5 <= pa_deg <= 30:
        raise TemplateError("pressure angle must be between 14.5° and 30°")
    face_mm = (
        req.face_width_mm
        if req.face_width_mm is not None
        else DEFAULTS["face_width_modules"][0] * req.module_mm
    )
    backlash_mm = (
        req.backlash_mm
        if req.backlash_mm is not None
        else DEFAULTS["backlash_modules"][0] * req.module_mm
    )
    rpm = req.driver_rpm if req.driver_rpm is not None else DEFAULTS["driver_rpm"][0]
    alpha = math.radians(pa_deg)
    face, backlash = face_mm * MM, backlash_mm * MM

    dims = [G.dimensions(G.GearSpec(z, m, alpha, face, 0.0, backlash)) for z in req.teeth]
    root_min = min(d.root_radius for d in dims)
    if req.shaft_diameter_mm is not None:
        shaft_d = req.shaft_diameter_mm * MM
    else:
        # a third of the smallest pitch diameter, keeping at least 3 modules of rim, in 0.5 mm steps
        pitch_min = min(d.pitch_radius for d in dims) * 2
        raw = min(pitch_min / 3, 2 * (root_min - 3 * m))
        shaft_d = max(0.5 * MM, math.floor(raw / (0.5 * MM)) * 0.5 * MM)
    if shaft_d <= 0 or shaft_d / 2 >= root_min - G.MIN_RIM_MODULES * m:
        raise TemplateError(
            f"shaft diameter {shaft_d / MM:.2f} mm leaves too little rim under the smallest gear's "
            f"teeth (root diameter {2 * root_min / MM:.2f} mm)"
        )
    specs = [G.GearSpec(z, m, alpha, face, shaft_d, backlash) for z in req.teeth]

    # centre distances and pair checks
    xs = [0.0]
    analyses: list[G.PairAnalysis] = []
    errors: list[str] = []
    for i in range(n - 1):
        cd = req.centre_distance_mm * MM if req.centre_distance_mm is not None else None
        pa = G.analyse_pair(specs[i], specs[i + 1], cd)
        analyses.append(pa)
        if not pa.meshed:
            errors += [f"gears {i + 1}–{i + 2}: {e}" for e in pa.errors]
        a = float(pa.values.get("centre_distance_m", m * (req.teeth[i] + req.teeth[i + 1]) / 2))
        xs.append(xs[-1] + a)
    if errors:
        raise TemplateError("; ".join(errors))

    # frame proportions (a demonstration support, not a designed housing)
    ra_max = max(d.tip_radius for d in dims)
    gap = max(1.0 * MM, 0.25 * face)
    plate_t = max(3.0 * MM, 1.5 * m)
    base_t = max(4.0 * MM, 2.0 * m)
    clearance = max(5.0 * MM, 2.0 * m)
    axis_z = base_t + ra_max + clearance
    margin = max(6.0 * MM, 3.0 * m)
    x_min = xs[0] - dims[0].tip_radius - margin
    x_max = xs[-1] + dims[-1].tip_radius + margin
    plate_w = x_max - x_min
    cx = (x_min + x_max) / 2
    plate_top = axis_z + max(8.0 * MM, 2.0 * shaft_d)
    plate_h = plate_top - base_t
    plate_y = face / 2 + gap + plate_t / 2
    protrude = max(4.0 * MM, shaft_d)
    shaft_len = 2 * (plate_y + plate_t / 2) + 2 * protrude
    hole_d = shaft_d + max(0.1 * MM, 0.01 * shaft_d)

    # parameters
    params: list[Parameter] = []
    for i, z in enumerate(req.teeth):
        params.append(
            Parameter(
                id=f"z{i + 1}",
                label=f"Gear {i + 1} teeth",
                kind="count",
                value=z,
                si=float(z),
                source=_src(req, "teeth", True),
                minimum=6,
                maximum=400,
            )
        )
    params += [
        Parameter(
            id="module",
            label="Module",
            kind="length",
            value=req.module_mm,
            unit="mm",
            si=m,
            source=_src(req, "module_mm", True),
            minimum=0.2,
            maximum=50,
        ),
        Parameter(
            id="pressure_angle",
            label="Pressure angle",
            kind="angle",
            value=pa_deg,
            unit="deg",
            si=alpha,
            source=_src(req, "pressure_angle_deg", req.pressure_angle_deg is not None),
            minimum=14.5,
            maximum=30,
            note="" if req.pressure_angle_deg is not None else DEFAULTS["pressure_angle_deg"][1],
        ),
        Parameter(
            id="face_width",
            label="Face width",
            kind="length",
            value=round(face_mm, 6),
            unit="mm",
            si=face,
            source=_src(req, "face_width_mm", req.face_width_mm is not None),
            minimum=0.1,
            maximum=500,
            note="" if req.face_width_mm is not None else DEFAULTS["face_width_modules"][1],
        ),
        Parameter(
            id="backlash",
            label="Backlash allowance (per gear)",
            kind="length",
            value=round(backlash_mm, 6),
            unit="mm",
            si=backlash,
            source=_src(req, "backlash_mm", req.backlash_mm is not None),
            minimum=0,
            maximum=0.2 * req.module_mm,
            note="" if req.backlash_mm is not None else DEFAULTS["backlash_modules"][1],
        ),
        Parameter(
            id="shaft_diameter",
            label="Shaft diameter",
            kind="length",
            value=round(shaft_d / MM, 6),
            unit="mm",
            si=shaft_d,
            source=_src(req, "shaft_diameter_mm", req.shaft_diameter_mm is not None),
            minimum=0.5,
            maximum=500,
            formula=""
            if req.shaft_diameter_mm is not None
            else "min(d_min/3, d_f,min − 6m), in 0.5 mm steps",
        ),
        Parameter(
            id="driver_speed",
            label="Driver speed (gear 1)",
            kind="speed",
            value=rpm,
            unit="rpm",
            si=rpm * 2 * math.pi / 60,
            source=_src(req, "driver_rpm", req.driver_rpm is not None),
            minimum=-6000,
            maximum=6000,
            note="" if req.driver_rpm is not None else DEFAULTS["driver_rpm"][1],
        ),
    ]
    for i in range(n - 1):
        a = xs[i + 1] - xs[i]
        params.append(
            Parameter(
                id=f"centre_distance_{i + 1}_{i + 2}",
                label=f"Centre distance {i + 1}–{i + 2}",
                kind="length",
                value=round(a / MM, 9),
                unit="mm",
                si=a,
                source="user" if req.centre_distance_mm is not None else "derived",
                editable=n == 2,
                formula="m·(z1 + z2)/2" if req.centre_distance_mm is None else "",
            )
        )
    overall = 1.0
    for i in range(n - 1):
        overall *= -req.teeth[i] / req.teeth[i + 1]
    params.append(
        Parameter(
            id="ratio_overall",
            label=f"Speed ratio ω{n}/ω1",
            kind="ratio",
            value=overall,
            si=overall,
            source="derived",
            editable=False,
            formula=" · ".join(f"(−z{i + 1}/z{i + 2})" for i in range(n - 1)),
        )
    )
    params.append(
        Parameter(
            id="output_speed",
            label=f"Gear {n} speed",
            kind="speed",
            value=rpm * overall,
            unit="rpm",
            si=rpm * overall * 2 * math.pi / 60,
            source="derived",
            editable=False,
            formula=f"driver speed · ω{n}/ω1",
        )
    )

    # materials
    gear_mats = [MAT.resolve(x) for x in req.gear_materials] or [
        MAT.LIBRARY["steel_1045"],
        MAT.LIBRARY["brass_c360"],
    ]
    frame_mat = (
        MAT.resolve(req.frame_material) if req.frame_material else MAT.LIBRARY["aluminium_6061"]
    )
    used = {
        mt.id: mt
        for mt in [
            *gear_mats,
            frame_mat,
            MAT.LIBRARY["acrylic_clear"],
            MAT.LIBRARY["steel_hardened"],
        ]
        if mt
    }
    # every library material is offered to the editor, so a material change needs no new entry
    materials = {**MAT.LIBRARY, **used}

    common = ["module", "pressure_angle", "face_width", "backlash"]
    comps: list[Component] = []
    joints: list[Joint] = []
    couplings: list[GearCoupling] = []
    centre_ids = [f"centre_distance_{i + 1}_{i + 2}" for i in range(n - 1)]
    comps.append(
        Component(
            id="base",
            name="Base plate",
            role="base",
            generator=Generator(
                type="box",
                params={
                    "x_m": plate_w + 2 * margin,
                    "y_m": 2 * (plate_y + plate_t / 2) + 2 * margin,
                    "z_m": base_t,
                },
            ),
            transform=Transform(translation=(cx, 0.0, base_t / 2)),
            material=frame_mat.id if frame_mat else "aluminium_6061",
            explode=Explode(direction=(0, 0, -1), distance=2 * base_t + margin),
            depends_on=[*[f"z{i + 1}" for i in range(n)], "module", "face_width", *centre_ids],
            metadata={"note": "support for the demonstration, not a designed housing"},
        )
    )
    for side, y, mat in (
        ("rear", plate_y, frame_mat.id if frame_mat else "aluminium_6061"),
        ("front", -plate_y, "acrylic_clear"),
    ):
        holes = [{"x_m": x - cx, "y_m": axis_z - (base_t + plate_h / 2), "d_m": hole_d} for x in xs]
        comps.append(
            Component(
                id=f"plate_{side}",
                name=f"{side.capitalize()} side plate",
                role="frame",
                generator=Generator(
                    type="plate",
                    params={
                        "width_m": plate_w,
                        "height_m": plate_h,
                        "thickness_m": plate_t,
                        "chamfer_m": min(plate_h, plate_w) * 0.08,
                        "holes": holes,
                    },
                ),
                transform=Transform(
                    translation=(cx, y, base_t + plate_h / 2), rotation=ROT_X_POS_90
                ),
                material=mat,
                explode=Explode(direction=(0, 1 if y > 0 else -1, 0), distance=4 * plate_t + face),
                depends_on=[
                    *[f"z{i + 1}" for i in range(n)],
                    "module",
                    "face_width",
                    "shaft_diameter",
                    *centre_ids,
                ],
                metadata={"bearing": "plain hole, idealised: no bearing is modelled"},
            )
        )
    q0 = [0.0]
    for i in range(1, n):
        q0.append(G.initial_phase(req.teeth[i]) - req.teeth[i - 1] / req.teeth[i] * q0[i - 1])
    for i, (z, _spec) in enumerate(zip(req.teeth, specs, strict=True)):
        k = i + 1
        comps.append(
            Component(
                id=f"shaft_{k}",
                name=f"Shaft {k}",
                role="shaft",
                generator=Generator(
                    type="shaft", params={"diameter_m": shaft_d, "length_m": shaft_len}
                ),
                transform=Transform(translation=(xs[i], 0.0, axis_z), rotation=ROT_X_NEG_90),
                material="steel_hardened",
                explode=Explode(direction=(0, -1, 0), distance=shaft_len),
                depends_on=["shaft_diameter", "face_width", "module", *centre_ids],
            )
        )
        gm = gear_mats[i % len(gear_mats)]
        comps.append(
            Component(
                id=f"gear_{k}",
                name=f"Gear {k} ({z} teeth)" + (" — driver" if i == 0 else ""),
                role="gear",
                parent=f"shaft_{k}",
                generator=Generator(
                    type="spur_gear",
                    params={
                        "teeth": z,
                        "module_m": m,
                        "pressure_angle_rad": alpha,
                        "face_width_m": face,
                        "bore_m": shaft_d,
                        "backlash_m": backlash,
                    },
                ),
                material=gm.id if gm else "steel_1045",
                explode=Explode(direction=(0, 0, 1), distance=2 * dims[i].tip_radius + face),
                depends_on=[f"z{k}", *common, "shaft_diameter"],
                metadata={"teeth": z},
            )
        )
        joints.append(
            Joint(
                id=f"j_shaft_{k}",
                type="revolute",
                parent=None,
                child=f"shaft_{k}",
                origin=(xs[i], 0.0, axis_z),
                axis=(0.0, 1.0, 0.0),
                initial=q0[i],
            )
        )
    for i in range(n - 1):
        couplings.append(
            GearCoupling(
                id=f"mesh_{i + 1}_{i + 2}",
                driver_joint=f"j_shaft_{i + 1}",
                driven_joint=f"j_shaft_{i + 2}",
                driver_gear=f"gear_{i + 1}",
                driven_gear=f"gear_{i + 2}",
                teeth_driver=req.teeth[i],
                teeth_driven=req.teeth[i + 1],
                centre_distance_m=xs[i + 1] - xs[i],
            )
        )
    doc = SceneDocument(
        name=req.name,
        description=(
            f"{n} meshing external spur gears "
            f"({', '.join(str(z) for z in req.teeth)} teeth, module "
            f"{req.module_mm:g} mm, pressure angle {pa_deg:g}°) on shafts between two side plates."
        ),
        template=Template(id="gear_train"),
        parameters=params,
        materials=materials,
        components=comps,
        joints=joints,
        couplings=couplings,
        drivers=[Driver(joint="j_shaft_1", rate=rpm * 2 * math.pi / 60)],
    )
    return doc, analyses


def request_from_scene(doc: SceneDocument) -> GearTrainRequest:
    """Recover the request a gear-train scene was built from (to rebuild it after an edit)."""
    if doc.template is None or doc.template.id != "gear_train":
        raise TemplateError("the scene was not built from the gear_train template")
    p = {x.id: x for x in doc.parameters}
    n = sum(1 for k in p if k.startswith("z") and k[1:].isdigit())
    sources: dict[str, Source] = {}

    def given(pid: str, key: str) -> bool:
        if p[pid].source in ("user", "assumed_by_request"):
            sources[key] = p[pid].source
            return True
        return False

    gears = [doc.component(f"gear_{i + 1}").material for i in range(n)]
    cd = p.get("centre_distance_1_2")
    return GearTrainRequest(
        name=doc.name,
        teeth=[int(p[f"z{i + 1}"].value) for i in range(n)],
        module_mm=float(p["module"].value),
        pressure_angle_deg=float(p["pressure_angle"].value)
        if given("pressure_angle", "pressure_angle_deg")
        else None,
        face_width_mm=float(p["face_width"].value)
        if given("face_width", "face_width_mm")
        else None,
        backlash_mm=float(p["backlash"].value) if given("backlash", "backlash_mm") else None,
        shaft_diameter_mm=float(p["shaft_diameter"].value)
        if given("shaft_diameter", "shaft_diameter_mm")
        else None,
        centre_distance_mm=float(cd.value) if cd is not None and cd.source == "user" else None,
        driver_rpm=float(p["driver_speed"].value) if given("driver_speed", "driver_rpm") else None,
        gear_materials=gears,
        frame_material=doc.component("base").material,
        sources={
            "teeth": p["z1"].source if p["z1"].source != "derived" else "user",
            "module_mm": p["module"].source if p["module"].source != "derived" else "user",
            **sources,
        },
    )
