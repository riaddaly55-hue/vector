"""``perception.observation.v1``: what the camera pipeline established about one moment.

An observation is produced by the browser (the frames never leave it) and contains only structured
results: object boxes with labels and scores, hand summaries, recognised text and the models that
produced them. There is deliberately no field that can carry pixels, crops or recordings
(``extra="forbid"`` everywhere), and every list and string is bounded.

Coordinates are **normalised image coordinates** (``image_2d``): origin at the top-left of the frame
as the user sees it, x to the right, y down, both in [0, 1]. ``frame.mirrored`` says whether the
displayed frame was mirrored (a selfie view); boxes are always given in the displayed orientation.
A box is a position in the picture, not a position in the room.
"""

from __future__ import annotations

from datetime import datetime
from typing import Final, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

SCHEMA: Final = "perception.observation.v1"
MAX_OBJECTS = 100
MAX_TEXT_BLOCKS = 60
EPS = 1e-6

Processing = Literal["local_browser"]
FingerState = Literal["extended", "curled", "unknown"]


class _M(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Box(_M):
    """Axis-aligned box in normalised image coordinates."""

    x: float = Field(ge=0.0, le=1.0)
    y: float = Field(ge=0.0, le=1.0)
    w: float = Field(gt=0.0, le=1.0)
    h: float = Field(gt=0.0, le=1.0)

    @model_validator(mode="after")
    def _inside(self) -> Box:
        if self.x + self.w > 1.0 + 1e-3 or self.y + self.h > 1.0 + 1e-3:
            raise ValueError("box extends outside the frame")
        return self

    @property
    def cx(self) -> float:
        return self.x + self.w / 2

    @property
    def cy(self) -> float:
        return self.y + self.h / 2

    @property
    def right(self) -> float:
        return self.x + self.w

    @property
    def bottom(self) -> float:
        return self.y + self.h

    @property
    def area(self) -> float:
        return self.w * self.h


class Point2(_M):
    x: float = Field(ge=-0.5, le=1.5)  # landmarks may sit slightly outside the frame
    y: float = Field(ge=-0.5, le=1.5)


class DetectedObject(_M):
    id: str = Field(min_length=1, max_length=24, pattern=r"^[a-z0-9_]+$")
    label: str = Field(min_length=1, max_length=60)
    score: float = Field(ge=0.0, le=1.0)
    box: Box
    model: str = Field(min_length=1, max_length=60)


class HandOrientation(_M):
    """Estimated from the landmarks.

    ``roll_deg`` is the wrist→middle-finger direction in the image plane (0 = fingers up).
    ``facing`` comes from the handedness and the winding of the palm points.
    """

    roll_deg: float = Field(ge=-180.0, le=180.0)
    facing: Literal["camera", "away", "unknown"] = "unknown"
    status: Literal["estimated"] = "estimated"


class HandObservation(_M):
    id: str = Field(min_length=1, max_length=24, pattern=r"^[a-z0-9_]+$")
    handedness: Literal["left", "right", "unknown"]
    handedness_score: float = Field(ge=0.0, le=1.0)
    presence_score: float = Field(ge=0.0, le=1.0)
    box: Box
    palm_center: Point2
    fingers: dict[str, FingerState] = Field(default_factory=dict, max_length=5)
    gesture: str | None = Field(default=None, max_length=40)
    gesture_score: float | None = Field(default=None, ge=0.0, le=1.0)
    orientation: HandOrientation | None = None
    # wrist-to-middle-fingertip length from the model's world landmarks: an estimate in metres
    # relative to the hand, not a measured distance in the room
    span_m_estimate: float | None = Field(default=None, gt=0.0, le=0.5)

    @field_validator("fingers")
    @classmethod
    def _finger_names(cls, v: dict[str, FingerState]) -> dict[str, FingerState]:
        allowed = {"thumb", "index", "middle", "ring", "pinky"}
        bad = set(v) - allowed
        if bad:
            raise ValueError(f"unknown finger names: {sorted(bad)}")
        return v


class TextBlock(_M):
    text: str = Field(min_length=1, max_length=2000)
    language: Literal["en", "ar", "mixed", "unknown"] = "unknown"
    confidence: float = Field(ge=0.0, le=1.0)
    box: Box | None = None


class ModelRef(_M):
    task: Literal["objects", "hands", "ocr"]
    name: str = Field(min_length=1, max_length=80)
    version: str = Field(min_length=1, max_length=40)
    sha256: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    licence: str = Field(min_length=1, max_length=40)
    delegate: Literal["cpu", "gpu", "wasm"] = "cpu"


class FrameInfo(_M):
    width: int = Field(ge=16, le=8192)
    height: int = Field(ge=16, le=8192)
    mirrored: bool = False
    captured_at: datetime


class Quality(_M):
    """Signals that explain recognition problems (calibration diagnostics)."""

    brightness: float | None = Field(default=None, ge=0.0, le=1.0)
    contrast: float | None = Field(default=None, ge=0.0, le=1.0)
    frames_analysed: int = Field(default=1, ge=1, le=10_000)


class Observation(_M):
    schema_: Literal["perception.observation.v1"] = Field(SCHEMA, alias="schema")
    request_id: str | None = Field(default=None, max_length=64)
    frame: FrameInfo
    objects: list[DetectedObject] = Field(default_factory=list, max_length=MAX_OBJECTS)
    hands: list[HandObservation] = Field(default_factory=list, max_length=2)
    text: list[TextBlock] = Field(default_factory=list, max_length=MAX_TEXT_BLOCKS)
    models: list[ModelRef] = Field(default_factory=list, max_length=8)
    detector_threshold: float = Field(default=0.4, ge=0.05, le=0.99)
    timings_ms: dict[str, float] = Field(default_factory=dict, max_length=16)
    quality: Quality = Quality()
    processing: Processing = "local_browser"

    model_config = ConfigDict(extra="forbid", frozen=True, populate_by_name=True)

    @model_validator(mode="after")
    def _unique_ids(self) -> Observation:
        ids = [o.id for o in self.objects] + [h.id for h in self.hands]
        if len(ids) != len(set(ids)):
            raise ValueError("object and hand ids must be unique")
        for k, v in self.timings_ms.items():
            if len(k) > 40 or not (0.0 <= v < 600_000.0):
                raise ValueError("invalid timing entry")
        return self

    def label_counts(self) -> dict[str, int]:
        out: dict[str, int] = {}
        for o in self.objects:
            out[o.label] = out.get(o.label, 0) + 1
        return out

    def summary(self) -> dict[str, object]:
        """Counts only: what the audit log may record."""
        return {
            "objects": len(self.objects),
            "hands": len(self.hands),
            "text_blocks": len(self.text),
            "processing": self.processing,
        }
