"""Silero VAD (MIT) on ONNX Runtime: speech probability per 32 ms frame at 16 kHz.

The model is the upstream ``silero_vad.onnx`` (v5 interface: ``input`` [1, 576] = 64 samples of
context + 512 new samples, ``state`` [2, 1, 128], ``sr``), pinned by SHA-256 in the voice manifest.
It runs locally, on one thread, in well under a millisecond per frame.
"""

from __future__ import annotations

import importlib
from pathlib import Path
from typing import Any

from vector.voice.audio import FRAME_SAMPLES, SAMPLE_RATE
from vector.voice.ports import Location, VoiceUnavailable

CONTEXT = 64


class SileroVad:
    location: Location = "local"

    def __init__(self, model_path: Path, threads: int = 1) -> None:
        try:
            self._np: Any = importlib.import_module("numpy")
            ort: Any = importlib.import_module("onnxruntime")
        except ImportError as exc:
            raise VoiceUnavailable("vad", "dependency_missing", str(exc)) from exc
        if not model_path.is_file():
            raise VoiceUnavailable("vad", "model_missing", str(model_path))
        so = ort.SessionOptions()
        so.intra_op_num_threads = threads
        so.inter_op_num_threads = 1
        self._sess: Any = ort.InferenceSession(
            str(model_path), sess_options=so, providers=["CPUExecutionProvider"]
        )
        self._sr = self._np.array(SAMPLE_RATE, dtype=self._np.int64)
        self.reset()

    def reset(self) -> None:
        np = self._np
        self._state = np.zeros((2, 1, 128), dtype=np.float32)
        self._context = np.zeros((1, CONTEXT), dtype=np.float32)

    def probability(self, frame: bytes) -> float:
        np = self._np
        if len(frame) != FRAME_SAMPLES * 2:
            raise ValueError(f"VAD frames are {FRAME_SAMPLES} samples of PCM16")
        x = (np.frombuffer(frame, dtype="<i2").astype(np.float32) / 32768.0).reshape(1, -1)
        inp = np.concatenate([self._context, x], axis=1)
        out, self._state = self._sess.run(
            None, {"input": inp, "state": self._state, "sr": self._sr}
        )
        self._context = inp[:, -CONTEXT:]
        return float(out[0][0])
