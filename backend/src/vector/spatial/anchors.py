"""AR anchors: named points and planes fixed in a reference frame, and their projection into
a camera view so the browser can draw overlays.

The reference frame is named by ``frame``. In this version it is a calibration target's frame
(``target:<name>``, metres, the target on Z = 0; with the corner ordering used here the
camera sits on the target's -Z side, so a point "above" the target has negative Z). An anchor
is "world-anchored" exactly as far as that target is the world. There is no tracker here: a
view's pose comes from :func:`vector.spatial.pose.estimate_pose` on that same target, or from
the caller.

Storage is :class:`AnchorStore` over the application's database (table ``spatial_anchor``);
nothing else is stored, and never any image.
"""

from __future__ import annotations

import json
import math
import re
import secrets
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, Literal

from vector.spatial import linalg as la
from vector.spatial.camera import Camera, Pose, SpatialComputeError

Kind = Literal["point", "plane"]
FRAME = re.compile(r"^[a-z]+:[A-Za-z0-9_.-]{1,64}$")
MAX_ANCHORS = 2000


@dataclass(frozen=True)
class Anchor:
    id: str
    name: str
    kind: Kind
    frame: str
    position: tuple[float, float, float]
    normal: tuple[float, float, float] | None = None  # planes only, unit
    extent_m: float | None = None  # planes only: half the side of the drawn square
    sigma_m: float | None = None
    note: str = ""
    actor: str = "user:owner"
    created_at: str = ""
    version: int = 1
    meta: dict[str, Any] = field(default_factory=dict)

    def validate(self) -> None:
        if not FRAME.match(self.frame):
            raise SpatialComputeError("frame must look like 'target:<name>'")
        if not (1 <= len(self.name) <= 80):
            raise SpatialComputeError("anchor name must be 1..80 characters")
        if not all(math.isfinite(c) and abs(c) < 1e4 for c in self.position):
            raise SpatialComputeError("anchor position must be finite (|x| < 10 km)")
        if self.kind == "plane":
            if self.normal is None or self.extent_m is None:
                raise SpatialComputeError("a plane anchor needs a normal and an extent")
            if abs(la.norm(self.normal) - 1.0) > 1e-6:
                raise SpatialComputeError("plane normal must be a unit vector")
            if not (0.0 < self.extent_m <= 100.0):
                raise SpatialComputeError("plane extent must be in (0, 100] m")
        elif self.normal is not None or self.extent_m is not None:
            raise SpatialComputeError("a point anchor has no normal or extent")
        if self.sigma_m is not None and not (0.0 <= self.sigma_m < 1e3):
            raise SpatialComputeError("sigma must be non-negative")

    def as_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "kind": self.kind,
            "frame": self.frame,
            "position": list(self.position),
            "normal": None if self.normal is None else list(self.normal),
            "extent_m": self.extent_m,
            "sigma_m": self.sigma_m,
            "note": self.note,
            "actor": self.actor,
            "created_at": self.created_at,
            "version": self.version,
            "meta": self.meta,
        }


def new_anchor(
    *,
    name: str,
    kind: Kind,
    frame: str,
    position: Sequence[float],
    normal: Sequence[float] | None = None,
    extent_m: float | None = None,
    sigma_m: float | None = None,
    note: str = "",
    actor: str = "user:owner",
    meta: dict[str, Any] | None = None,
    now: datetime | None = None,
) -> Anchor:
    n: tuple[float, float, float] | None = None
    if normal is not None:
        ln = la.norm(normal)
        if ln < 1e-9:
            raise SpatialComputeError("plane normal must be non-zero")
        n = (normal[0] / ln, normal[1] / ln, normal[2] / ln)
    a = Anchor(
        id="anc_" + secrets.token_hex(8),
        name=name.strip(),
        kind=kind,
        frame=frame,
        position=(float(position[0]), float(position[1]), float(position[2])),
        normal=n,
        extent_m=extent_m,
        sigma_m=sigma_m,
        note=note[:300],
        actor=actor,
        created_at=(now or datetime.now(UTC)).isoformat(),
        meta=dict(meta or {}),
    )
    a.validate()
    return a


def plane_corners(a: Anchor) -> list[tuple[float, float, float]]:
    """The four corners of the square drawn for a plane anchor (counter-clockwise about n)."""
    if a.kind != "plane" or a.normal is None or a.extent_m is None:
        raise SpatialComputeError("not a plane anchor")
    n = list(a.normal)
    helper = [1.0, 0.0, 0.0] if abs(n[0]) < 0.9 else [0.0, 1.0, 0.0]
    t1 = la.cross(n, helper)
    l1 = la.norm(t1)
    t1 = [x / l1 for x in t1]
    t2 = la.cross(n, t1)
    e = a.extent_m
    o = a.position
    out: list[tuple[float, float, float]] = []
    for s1, s2 in ((1, 1), (-1, 1), (-1, -1), (1, -1)):
        out.append(
            (
                o[0] + e * (s1 * t1[0] + s2 * t2[0]),
                o[1] + e * (s1 * t1[1] + s2 * t2[1]),
                o[2] + e * (s1 * t1[2] + s2 * t2[2]),
            )
        )
    return out


def _proj(cam: Camera, pose: Pose, p: Sequence[float]) -> dict[str, Any]:
    (u, v), z = cam.project(pose, p)
    if z <= 1e-6:
        return {"pixel": None, "depth_m": z, "in_front": False, "in_image": False}
    inside = cam.width > 0 and cam.height > 0 and 0 <= u < cam.width and 0 <= v < cam.height
    return {"pixel": [u, v], "depth_m": z, "in_front": True, "in_image": inside}


def project_anchor(cam: Camera, pose: Pose, a: Anchor) -> dict[str, Any]:
    """Where an anchor appears in a view. Points behind the camera get ``pixel: None``; a plane
    reports its corner polygon and whether all corners are in front (drawable as a polygon)."""
    out: dict[str, Any] = {"id": a.id, "name": a.name, "kind": a.kind, "frame": a.frame}
    centre = _proj(cam, pose, a.position)
    out.update(centre)
    if a.kind == "plane":
        corners = [_proj(cam, pose, c) for c in plane_corners(a)]
        out["corners"] = [c["pixel"] for c in corners]
        out["drawable"] = all(c["in_front"] for c in corners)
        n = la.matvec(pose.rotation(), list(a.normal or (0.0, 0.0, 1.0)))
        cpos = pose.apply(a.position)
        out["facing_camera"] = (n[0] * cpos[0] + n[1] * cpos[1] + n[2] * cpos[2]) < 0
    else:
        out["drawable"] = centre["in_front"]
    if a.sigma_m is not None and centre["in_front"]:
        out["sigma_px"] = a.sigma_m * max(cam.fx, cam.fy) / centre["depth_m"]
    return out


# ---- storage ----------------------------------------------------------------------------------


class AnchorStore:
    """Anchors in the ``spatial_anchor`` table (migration ``*_spatial``).

    ``store`` is the application's database (``vector.persistence.sqlite.Database``) or any
    object with the same ``transaction()`` / ``read()`` context managers whose unit of work
    exposes the SQLite connection as ``conn``. SQL here uses the portable subset (ADR-0015).
    """

    def __init__(self, store: Any, *, clock: Callable[[], datetime] | None = None) -> None:
        self.store = store
        self._clock = clock or (lambda: datetime.now(UTC))

    @staticmethod
    def _row(r: Sequence[Any]) -> Anchor:
        state = json.loads(r[5])
        return Anchor(
            id=r[0],
            name=r[1],
            kind=r[2],
            frame=r[3],
            position=tuple(state["position"]),
            normal=None if state.get("normal") is None else tuple(state["normal"]),
            extent_m=state.get("extent_m"),
            sigma_m=state.get("sigma_m"),
            note=state.get("note", ""),
            actor=r[4],
            created_at=r[6],
            version=int(r[7]),
            meta=state.get("meta", {}),
        )

    _COLS = "id, name, kind, frame, actor, state, created_at, version"

    def create(self, a: Anchor) -> Anchor:
        a.validate()
        state = {
            "position": list(a.position),
            "normal": None if a.normal is None else list(a.normal),
            "extent_m": a.extent_m,
            "sigma_m": a.sigma_m,
            "note": a.note,
            "meta": a.meta,
        }
        now = self._clock().isoformat()
        with self.store.transaction() as uow:
            (count,) = uow.conn.execute("SELECT count(*) FROM spatial_anchor").fetchone()
            if count >= MAX_ANCHORS:
                raise SpatialComputeError(f"anchor limit reached ({MAX_ANCHORS})")
            uow.conn.execute(
                "INSERT INTO spatial_anchor (id, name, kind, frame, actor, state, created_at, "
                "updated_at, version) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 1)",
                (
                    a.id,
                    a.name,
                    a.kind,
                    a.frame,
                    a.actor,
                    json.dumps(state, sort_keys=True),
                    a.created_at or now,
                    now,
                ),
            )
        got = self.get(a.id)
        assert got is not None
        return got

    def get(self, anchor_id: str) -> Anchor | None:
        with self.store.read() as uow:
            r = uow.conn.execute(
                f"SELECT {self._COLS} FROM spatial_anchor WHERE id = ?",  # noqa: S608
                (anchor_id,),
            ).fetchone()
        return None if r is None else self._row(r)

    def list(self, *, frame: str | None = None, limit: int = 200) -> list[Anchor]:
        limit = max(1, min(limit, MAX_ANCHORS))
        with self.store.read() as uow:
            if frame is None:
                rows = uow.conn.execute(
                    f"SELECT {self._COLS} FROM spatial_anchor "  # noqa: S608
                    "ORDER BY created_at, id LIMIT ?",
                    (limit,),
                ).fetchall()
            else:
                rows = uow.conn.execute(
                    f"SELECT {self._COLS} FROM spatial_anchor WHERE frame = ? "  # noqa: S608
                    "ORDER BY created_at, id LIMIT ?",
                    (frame, limit),
                ).fetchall()
        return [self._row(r) for r in rows]

    def delete(self, anchor_id: str) -> bool:
        with self.store.transaction() as uow:
            cur = uow.conn.execute("DELETE FROM spatial_anchor WHERE id = ?", (anchor_id,))
            return bool(cur.rowcount == 1)
