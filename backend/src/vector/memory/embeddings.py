"""Local sentence embeddings for semantic memory retrieval.

The model is a pinned ONNX export of multilingual-e5-small (MIT licence, 384 dimensions,
Arabic and English among ~100 languages). It runs on the CPU through ONNX Runtime, so no text
leaves the device and no paid service is used. Weights are never committed to Git:
``scripts/voice/fetch_voice_models.py --lock scripts/memory/embedding-models.lock.json`` downloads
these exact files and checks their size and SHA-256; this module checks them again before the
first load and refuses a file that differs. There is no fallback model.

NumPy, ONNX Runtime and ``tokenizers`` come with the optional ``voice`` extra. Without them, or
without the files, ``load_embedder`` returns ``None`` with the reason, and retrieval stays lexical.
"""

from __future__ import annotations

import hashlib
import importlib
import importlib.util
import threading
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

MODEL_REPO = "Xenova/multilingual-e5-small"
MODEL_REVISION = "761b726dd34fb83930e26aab4e9ac3899aa1fa78"
DIMENSIONS = 384
MAX_TOKENS = 256  # memories are capped at 500 characters; queries are short
FILES: dict[str, tuple[int, str]] = {
    "tokenizer.json": (
        17082730,
        "0b44a9d7b51c3c62626640cda0e2c2f70fdacdc25bbbd68038369d14ebdf4c39",
    ),
    "onnx/model_quantized.onnx": (
        118308185,
        "f80102d3f2a1229f387d3c81909990d8945513e347b0eab049f7de3c6f98c193",
    ),
}
_CHUNK = 1 << 20

Kind = Literal["query", "passage"]


def model_dir(models_dir: Path) -> Path:
    return models_dir / MODEL_REPO.replace("/", "__")


def runtime_installed() -> bool:
    return all(
        importlib.util.find_spec(m) is not None for m in ("numpy", "onnxruntime", "tokenizers")
    )


def verify_files(base: Path) -> str | None:
    """None when every pinned file is present with its size and SHA-256, else the reason."""
    for rel, (size, sha) in FILES.items():
        path = base / rel
        if not path.is_file():
            return f"missing {path}"
        if path.stat().st_size != size:
            return f"{rel}: size {path.stat().st_size} != {size}"
        h = hashlib.sha256()
        with path.open("rb") as fh:
            for block in iter(lambda: fh.read(_CHUNK), b""):
                h.update(block)
        if h.hexdigest() != sha:
            return f"{rel}: sha256 differs from the pinned file"
    return None


@dataclass(frozen=True)
class EmbedderStatus:
    available: bool
    detail: str


class E5Embedder:
    """Mean-pooled, L2-normalised multilingual-e5-small embeddings (``query:``/``passage:``
    prefixes, as the model was trained). Thread-safe; the session is created once."""

    model = f"{MODEL_REPO}@{MODEL_REVISION[:12]}"
    dimensions = DIMENSIONS

    def __init__(self, base: Path, *, threads: int = 2) -> None:
        # optional extra, imported only here (no type stubs)
        ort: Any = importlib.import_module("onnxruntime")
        tok_mod: Any = importlib.import_module("tokenizers")

        tok = tok_mod.Tokenizer.from_file(str(base / "tokenizer.json"))
        tok.enable_truncation(MAX_TOKENS)
        tok.enable_padding()
        self._tok = tok
        opts = ort.SessionOptions()
        opts.intra_op_num_threads = threads
        opts.inter_op_num_threads = 1
        self._session = ort.InferenceSession(
            str(base / "onnx" / "model_quantized.onnx"),
            sess_options=opts,
            providers=["CPUExecutionProvider"],
        )
        self._inputs = {i.name for i in self._session.get_inputs()}
        self._lock = threading.Lock()

    def embed(self, texts: Sequence[str], kind: Kind) -> list[list[float]]:
        np: Any = importlib.import_module("numpy")  # optional extra (voice)

        if not texts:
            return []
        prefixed = [f"{kind}: {t}" for t in texts]
        out: list[list[float]] = []
        with self._lock:
            for start in range(0, len(prefixed), 32):
                enc = self._tok.encode_batch(prefixed[start : start + 32])
                ids = np.array([e.ids for e in enc], dtype=np.int64)
                mask = np.array([e.attention_mask for e in enc], dtype=np.int64)
                feed: dict[str, Any] = {"input_ids": ids, "attention_mask": mask}
                if "token_type_ids" in self._inputs:
                    feed["token_type_ids"] = np.zeros_like(ids)
                hidden = self._session.run(None, feed)[0]
                summed = (hidden * mask[..., None]).sum(axis=1)
                vecs = summed / np.maximum(mask.sum(axis=1, keepdims=True), 1)
                vecs = vecs / np.maximum(np.linalg.norm(vecs, axis=1, keepdims=True), 1e-12)
                out.extend(vecs.astype(np.float32).tolist())
        return out


def load_embedder(models_dir: Path, *, threads: int = 2) -> tuple[E5Embedder | None, str]:
    """The embedder, or ``None`` and the reason it is unavailable (never a substitute)."""
    if not runtime_installed():
        return None, "unavailable: install the voice extra (numpy, onnxruntime, tokenizers)"
    base = model_dir(models_dir)
    problem = verify_files(base)
    if problem is not None:
        return None, (
            f"unavailable: embedding model not verified ({problem}); run "
            "scripts/voice/fetch_voice_models.py --lock scripts/memory/embedding-models.lock.json"
        )
    try:
        return E5Embedder(base, threads=threads), "available"
    except Exception as exc:  # a broken runtime is reported, not hidden
        return None, f"unavailable: the embedding model failed to load ({type(exc).__name__})"
