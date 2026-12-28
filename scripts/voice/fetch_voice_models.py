#!/usr/bin/env python3
"""Download and verify the pinned voice models (standard library only).

    python3 scripts/voice/fetch_voice_models.py                # the product runtime (voice-runtime)
    python3 scripts/voice/fetch_voice_models.py --set kokoro-en --set piper-low-power
    python3 scripts/voice/fetch_voice_models.py --verify-only  # re-check files already on disk
    python3 scripts/voice/fetch_voice_models.py --list
    python3 scripts/voice/fetch_voice_models.py --lock scripts/memory/embedding-models.lock.json

Every file in ``voice-models.lock.json`` is pinned to a Hugging Face repository revision and
verified against its byte size and SHA-256. Files are downloaded from
``https://huggingface.co/<repo>/resolve/<revision>/<path>`` (or, for entries with
``"host": "github"``, ``https://raw.githubusercontent.com/<repo>/<commit>/<path>``) into a staging
directory: by default
``$XDG_DATA_HOME/vector/models/voice`` (``~/.local/share/vector/models/voice``). On the reference
Chromebook, point ``--dest`` at the USB drive (ADR-0007). A file that fails verification is deleted
and the script exits non-zero: it never leaves an unverified model behind and never substitutes
another one. Weights are not committed to Git.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

LOCK = Path(__file__).with_name("voice-models.lock.json")
HF = "https://huggingface.co"
DEFAULT_SET = "voice-runtime"
GITHUB_RAW = "https://raw.githubusercontent.com"
CHUNK = 1 << 20
TRIES = 6


def default_dest(subdir: str = "voice") -> Path:
    base = os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local" / "share")
    return Path(base) / "vector" / "models" / subdir


def local_path(dest: Path, entry: dict) -> Path:
    path = dest / entry["repo"].replace("/", "__") / entry["path"]
    # the lock file is trusted input, but a path must never escape the staging directory
    if dest.resolve() not in path.resolve().parents:
        raise SystemExit(f"refusing path outside the staging directory: {entry['path']}")
    return path


def sha256_of(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(CHUNK), b""):
            h.update(block)
    return h.hexdigest()


def verify(path: Path, entry: dict) -> str | None:
    """Return None when the file matches the lock entry, else the reason it does not."""
    if not path.is_file():
        return "missing"
    size = path.stat().st_size
    if size != entry["bytes"]:
        return f"size {size} != {entry['bytes']}"
    digest = sha256_of(path)
    if digest != entry["sha256"]:
        return f"sha256 {digest} != {entry['sha256']}"
    return None


def _open(req: urllib.request.Request):
    """The request, tried again after a pause when the host is busy (429, 503) or the line broke."""
    for attempt in range(TRIES):
        try:
            return urllib.request.urlopen(req, timeout=120)  # noqa: S310 - https checked by caller
        except urllib.error.HTTPError as exc:
            if exc.code not in (429, 500, 502, 503, 504) or attempt == TRIES - 1:
                raise
            asked = exc.headers.get("Retry-After", "")
            wait = min(int(asked), 120) if asked.isdigit() else 5 * 2**attempt
        except OSError:
            if attempt == TRIES - 1:
                raise
            wait = 5 * 2**attempt
        print(f"  the host is busy; trying again in {wait} s", flush=True)
        time.sleep(wait)
    raise OSError("unreachable")


def download(entry: dict, path: Path) -> None:
    if entry.get("host", "huggingface") == "github":
        url = f"{GITHUB_RAW}/{entry['repo']}/{entry['revision']}/{entry['path']}"
    else:
        url = f"{HF}/{entry['repo']}/resolve/{entry['revision']}/{entry['path']}"
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_name(path.name + ".part")
    if not url.startswith("https://"):
        raise SystemExit(f"refusing non-https URL {url}")
    req = urllib.request.Request(url, headers={"User-Agent": "vector-voice-fetch/1"})  # noqa: S310
    total, done, shown = entry["bytes"], 0, 0
    with _open(req) as resp, part.open("wb") as out:
        for block in iter(lambda: resp.read(CHUNK), b""):
            out.write(block)
            done += len(block)
            if done > total:
                break  # more than the pinned size: refused by the check that follows
            step = 100 * done // total // 10
            if step > shown and total > 20 * CHUNK:
                shown = step
                print(f"  {shown * 10} %", end="\n" if shown == 10 else "", flush=True)
    os.replace(part, path)


def main() -> int:
    pre = argparse.ArgumentParser(add_help=False)
    pre.add_argument("--lock", type=Path, default=LOCK)
    lock_path: Path = pre.parse_known_args()[0].lock
    lock = json.loads(lock_path.read_text(encoding="utf-8"))
    default_set = lock.get("default_set", DEFAULT_SET)
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument(
        "--set",
        action="append",
        choices=sorted(lock["sets"]),
        help=f"model set (default {default_set})",
    )
    ap.add_argument("--lock", type=Path, default=LOCK, help="lock file (default: the voice lock)")
    ap.add_argument(
        "--dest",
        type=Path,
        default=default_dest(lock.get("dest_subdir", "voice")),
        help="staging directory",
    )
    ap.add_argument(
        "--verify-only", action="store_true", help="check files on disk, download nothing"
    )
    ap.add_argument("--list", action="store_true", help="list the sets and exit")
    args = ap.parse_args()

    if args.list:
        for name, meta in lock["sets"].items():
            files = [f for f in lock["files"] if f["set"] == name]
            size = sum(f["bytes"] for f in files) / 1e6
            print(f"{name:16s} {len(files):2d} files {size:7.1f} MB  {meta['license']}")
            print(f"{'':16s} {meta['role']}")
        return 0

    sets = args.set or [default_set]
    dest: Path = args.dest
    dest.mkdir(parents=True, exist_ok=True)
    entries = [f for f in lock["files"] if f["set"] in sets]
    failures = 0
    records = []
    for entry in entries:
        path = local_path(dest, entry)
        problem = verify(path, entry)
        if problem and not args.verify_only:
            mb = entry["bytes"] / 1e6
            print(
                f"download {entry['repo']}@{entry['revision'][:12]} {entry['path']} ({mb:.1f} MB)"
            )
            try:
                download(entry, path)
            except OSError as exc:  # network errors are reported, never papered over
                print(f"  ERROR {exc}", file=sys.stderr)
            problem = verify(path, entry)
            if problem and path.exists():
                path.unlink()  # never keep an unverified model
        status = "ok" if problem is None else f"FAILED: {problem}"
        print(f"{status:>8s}  {entry['set']}: {entry['path']}")
        failures += problem is not None
        records.append({**entry, "local": str(path), "verified": problem is None})

    manifest = dest / "manifest.json"
    manifest.write_text(
        json.dumps(
            {
                "verified_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                "sets": sets,
                "files": records,
            },
            indent=1,
        ),
        encoding="utf-8",
    )
    print(f"{len(entries) - failures}/{len(entries)} files verified; manifest {manifest}")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
