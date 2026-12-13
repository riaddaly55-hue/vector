"""Relations between detected objects, computed from their boxes in the picture.

Two kinds, never mixed:

* ``image_plane``: a fact about the picture (A is left of B *in the image*, the boxes overlap). It
  says nothing about the room: two objects that look side by side may be metres apart in depth.
* ``heuristic``: an interpretation with a stated assumption (A *appears to be on* B: its bottom edge
  rests in the top band of B's box and it overlaps B horizontally). Depth is unknown, so this can be
  wrong; the assumption travels with the relation.
"""

from __future__ import annotations

import math
from dataclasses import asdict, dataclass
from typing import Literal

from vector.perception.observation import Box, DetectedObject

Kind = Literal["image_plane", "heuristic"]
MAX_OBJECTS = 12  # relations are computed among the most confident objects only (bounded pairs)

# objects that commonly hold other objects (COCO labels); used only by the "on top of" heuristic
SUPPORTS = frozenset(
    {
        "dining table",
        "desk",
        "table",
        "bed",
        "couch",
        "bench",
        "chair",
        "toilet",
        "sink",
        "refrigerator",
        "oven",
        "suitcase",
    }
)
ON_ASSUMPTION = (
    "assumes the camera is roughly level and the objects touch; the image does not show depth"
)


@dataclass(frozen=True)
class Relation:
    subject: str
    predicate: str
    target: str
    kind: Kind
    confidence: float
    basis: str

    def as_dict(self) -> dict[str, object]:
        return asdict(self)


def _h_overlap(a: Box, b: Box) -> float:
    return max(0.0, min(a.right, b.right) - max(a.x, b.x))


def _v_overlap(a: Box, b: Box) -> float:
    return max(0.0, min(a.bottom, b.bottom) - max(a.y, b.y))


def iou(a: Box, b: Box) -> float:
    inter = _h_overlap(a, b) * _v_overlap(a, b)
    union = a.area + b.area - inter
    return inter / union if union > 0 else 0.0


def contained(a: Box, b: Box) -> float:
    """Fraction of a's area that lies inside b."""
    return (_h_overlap(a, b) * _v_overlap(a, b)) / a.area


def gap(a: Box, b: Box) -> float:
    dx = max(0.0, max(a.x, b.x) - min(a.right, b.right))
    dy = max(0.0, max(a.y, b.y) - min(a.bottom, b.bottom))
    return math.hypot(dx, dy)


def _pair(a: DetectedObject, b: DetectedObject) -> list[Relation]:
    out: list[Relation] = []
    A, B = a.box, b.box
    conf = round(min(a.score, b.score), 3)
    ho, vo = _h_overlap(A, B), _v_overlap(A, B)
    if A.right <= B.x + 0.25 * min(A.w, B.w) and ho < 0.3 * min(A.w, B.w):
        out.append(Relation(a.id, "left_of", b.id, "image_plane", conf, "box centres and edges"))
    if A.bottom <= B.y + 0.25 * min(A.h, B.h) and vo < 0.3 * min(A.h, B.h):
        out.append(Relation(a.id, "above", b.id, "image_plane", conf, "box centres and edges"))
    inside = contained(A, B)
    if inside >= 0.9 and A.area < B.area:
        out.append(
            Relation(
                a.id,
                "inside_box_of",
                b.id,
                "image_plane",
                conf,
                f"{inside:.0%} of the box lies inside the other",
            )
        )
    elif iou(A, B) >= 0.05:
        out.append(Relation(a.id, "overlaps", b.id, "image_plane", conf, f"IoU {iou(A, B):.2f}"))
    size = (A.w + A.h + B.w + B.h) / 4
    if gap(A, B) < 0.5 * size and iou(A, B) < 0.05:
        out.append(Relation(a.id, "near", b.id, "image_plane", conf, "small gap"))
    if (
        b.label in SUPPORTS
        and a.label not in SUPPORTS
        and A.w < B.w
        and B.y - 0.1 * B.h <= A.bottom <= B.y + 0.45 * B.h
        and ho >= 0.5 * A.w
    ):
        out.append(
            Relation(a.id, "appears_on", b.id, "heuristic", round(conf * 0.6, 3), ON_ASSUMPTION)
        )
    return out


def relations(objects: list[DetectedObject]) -> list[Relation]:
    top = sorted(objects, key=lambda o: -o.score)[:MAX_OBJECTS]
    out: list[Relation] = []
    for i, a in enumerate(top):
        for b in top[i + 1 :]:
            out += _pair(a, b)
            out += [r for r in _pair(b, a) if r.predicate not in ("near", "overlaps")]
    return out


def layout(objects: list[DetectedObject]) -> dict[str, list[str]]:
    """Each object's cell in a 3×3 grid of the picture (top/middle/bottom × left/centre/right)."""
    cols, rows = ("left", "centre", "right"), ("top", "middle", "bottom")
    out: dict[str, list[str]] = {}
    for o in objects:
        c = cols[min(2, int(o.box.cx * 3))]
        r = rows[min(2, int(o.box.cy * 3))]
        out.setdefault(f"{r}-{c}", []).append(o.id)
    return out
