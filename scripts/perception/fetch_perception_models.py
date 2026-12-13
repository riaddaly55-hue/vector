#!/usr/bin/env python3
"""Download and verify the pinned perception models (ADR-0026).

    uv run --project backend python scripts/perception/fetch_perception_models.py
    uv run --project backend python scripts/perception/fetch_perception_models.py --all
    uv run --project backend python scripts/perception/fetch_perception_models.py --verify-only
    uv run --project backend python scripts/perception/fetch_perception_models.py --dest DIR

The model table (names, URLs, sizes, SHA-256, licences) is ``vector.perception.models``: the same
table the gateway serves from, so the two cannot disagree. By default only the default models
(EfficientDet-Lite0 and the Hand Landmarker) are fetched into ``<data_dir>/models/perception``
(``$XDG_DATA_HOME/vector/models/perception``). A file that fails verification is deleted and the
script exits non-zero; it never leaves an unverified model behind. Weights are not committed.

The WASM runtime and the OCR language data come from npm packages (``@mediapipe/tasks-vision``,
``tesseract.js-core``, ``@tesseract.js-data/{eng,ara}``) pinned in ``frontend/pnpm-lock.yaml``
and bundled by Vite; nothing else is downloaded at run time.
"""

from __future__ import annotations

import argparse
import hashlib
import sys
import urllib.request
from pathlib import Path

from vector.kernel.config import load_settings
from vector.perception.models import BASE_URL, MODELS, ModelFile

CHUNK = 1 << 20


def sha256_of(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(CHUNK), b""):
            h.update(block)
    return h.hexdigest()


def verify(path: Path, m: ModelFile) -> str | None:
    if not path.is_file():
        return "missing"
    if path.stat().st_size != m.size:
        return f"size {path.stat().st_size} != {m.size}"
    got = sha256_of(path)
    return None if got == m.sha256 else f"sha256 {got[:12]}… != {m.sha256[:12]}…"


def fetch(dest: Path, m: ModelFile) -> None:
    path = dest / m.name
    if verify(path, m) is None:
        print(f"ok        {m.name}")
        return
    tmp = path.with_suffix(path.suffix + ".part")
    url = BASE_URL + m.path
    print(f"download  {m.name} ({m.size / 1e6:.1f} MB, {m.licence}) from {url}")
    with urllib.request.urlopen(url, timeout=60) as r, tmp.open("wb") as f:  # noqa: S310
        while block := r.read(CHUNK):
            f.write(block)
    why = verify(tmp, m)
    if why is not None:
        tmp.unlink(missing_ok=True)
        raise SystemExit(f"FAILED    {m.name}: {why}; nothing kept")
    tmp.replace(path)
    print(f"verified  {m.name}")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("--dest", type=Path, help="target directory")
    ap.add_argument("--all", action="store_true", help="also fetch the optional models")
    ap.add_argument("--verify-only", action="store_true")
    ap.add_argument("--list", action="store_true")
    a = ap.parse_args()
    if a.list:
        for m in MODELS:
            print(f"{m.name:34} {m.task:8} {m.size / 1e6:6.1f} MB  {m.licence}  "
                  f"{'default' if m.default else 'optional'}  {m.description}")
        return 0
    s = load_settings()
    dest: Path = a.dest or s.perception_models_dir or (s.data_dir / "models" / "perception")
    dest.mkdir(parents=True, exist_ok=True)
    chosen = [m for m in MODELS if a.all or m.default]
    bad = 0
    for m in chosen:
        if a.verify_only:
            why = verify(dest / m.name, m)
            print(f"{'ok' if why is None else 'BAD':9} {m.name}{'' if why is None else ': ' + why}")
            bad += why is not None
        else:
            fetch(dest, m)
    print(f"directory: {dest}")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
