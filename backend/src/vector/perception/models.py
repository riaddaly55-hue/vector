"""The perception model files the gateway may serve, with pinned hashes and licences.

Model weights are not committed. ``scripts/perception/fetch_perception_models.py`` downloads them
into ``<data_dir>/models/perception`` and checks each SHA-256; the gateway serves only these names
and only when the file on disk matches its hash. The browser runs them with MediaPipe Tasks Vision
(WASM, CPU delegate by default).
"""

from __future__ import annotations

from dataclasses import dataclass

BASE_URL = "https://storage.googleapis.com/mediapipe-models/"


@dataclass(frozen=True)
class ModelFile:
    name: str
    task: str  # objects | hands
    path: str  # relative to BASE_URL
    sha256: str
    size: int
    licence: str
    description: str
    default: bool = False


MODELS: tuple[ModelFile, ...] = (
    ModelFile(
        "efficientdet_lite0_fp16.tflite",
        "objects",
        "object_detector/efficientdet_lite0/float16/1/efficientdet_lite0.tflite",
        "4b59100025bea1235a84c1038879a6cccc9f6c49f5e41144e91e74d99e780993",
        7_254_339,
        "Apache-2.0",
        "EfficientDet-Lite0 (float16), 80 COCO classes, 320×320 input",
        default=True,
    ),
    ModelFile(
        "efficientdet_lite2_fp16.tflite",
        "objects",
        "object_detector/efficientdet_lite2/float16/1/efficientdet_lite2.tflite",
        "5d4ebec1029bc9907aeadb9e7b4ac9cb1da6a19d01ad375210a9ae18ba173302",
        12_138_859,
        "Apache-2.0",
        "EfficientDet-Lite2 (float16), 80 COCO classes, 448×448 input (slower, more accurate)",
    ),
    ModelFile(
        "hand_landmarker_fp16.task",
        "hands",
        "hand_landmarker/hand_landmarker/float16/1/hand_landmarker.task",
        "fbc2a30080c3c557093b5ddfc334698132eb341044ccee322ccf8bcf3607cde1",
        7_819_105,
        "Apache-2.0",
        "MediaPipe Hand Landmarker (palm detector + 21 landmarks, up to 2 hands)",
        default=True,
    ),
)
BY_NAME = {m.name: m for m in MODELS}
