"""A small on-disk cache for Earth data under ``<data_dir>/earth/cache``.

Each entry is two files named by the SHA-256 of its key: the body (``.bin``) and its metadata
(``.json``: key, source URL, layer, fetch time, size, SHA-256 of the body). Writes are atomic
(temporary file + rename). An entry is *fresh* until its layer's refresh interval has passed;
a stale entry is still served when a refresh fails, and the result then says so. The cache
holds at most ``max_bytes`` in total; the oldest entries are removed first.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import tempfile
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

DEFAULT_MAX_BYTES = 512 * 1_048_576
MAX_ENTRY_BYTES = 40 * 1_048_576


@dataclass(frozen=True)
class Entry:
    key: str
    body: bytes
    meta: dict[str, Any]
    age_s: float
    fresh: bool


class EarthCache:
    def __init__(
        self,
        root: Path,
        *,
        max_bytes: int = DEFAULT_MAX_BYTES,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self.root = root
        self.max_bytes = max_bytes
        self.clock = clock

    def _paths(self, key: str) -> tuple[Path, Path]:
        h = hashlib.sha256(key.encode()).hexdigest()[:40]
        return self.root / f"{h}.bin", self.root / f"{h}.json"

    def drop(self, key: str) -> None:
        """Forget an entry whose body failed to parse, so it is never served again."""
        for p in self._paths(key):
            p.unlink(missing_ok=True)

    def get(self, key: str, ttl_s: float) -> Entry | None:
        body_p, meta_p = self._paths(key)
        try:
            meta = json.loads(meta_p.read_text(encoding="utf-8"))
            body = body_p.read_bytes()
        except (OSError, ValueError):
            return None
        if not isinstance(meta, dict) or meta.get("key") != key:
            return None
        if meta.get("sha256") != hashlib.sha256(body).hexdigest():
            return None  # a damaged entry is treated as absent
        age = max(0.0, self.clock() - float(meta.get("fetched_at_epoch", 0)))
        return Entry(key=key, body=body, meta=meta, age_s=age, fresh=age < ttl_s)

    def put(self, key: str, body: bytes, meta: dict[str, Any]) -> dict[str, Any]:
        if len(body) > MAX_ENTRY_BYTES:
            raise ValueError(f"cache entry larger than {MAX_ENTRY_BYTES} bytes")
        self.root.mkdir(parents=True, exist_ok=True)
        body_p, meta_p = self._paths(key)
        now = self.clock()
        full = {
            **meta,
            "key": key,
            "bytes": len(body),
            "sha256": hashlib.sha256(body).hexdigest(),
            "fetched_at_epoch": now,
            "fetched_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now)),
        }
        self._atomic(body_p, body)
        self._atomic(meta_p, json.dumps(full, sort_keys=True).encode())
        self._evict()
        return full

    def _atomic(self, path: Path, data: bytes) -> None:
        fd, tmp = tempfile.mkstemp(dir=self.root, prefix=".tmp-")
        try:
            with os.fdopen(fd, "wb") as fh:
                fh.write(data)
            os.replace(tmp, path)
        except BaseException:
            with contextlib.suppress(OSError):
                os.unlink(tmp)
            raise

    def _evict(self) -> None:
        entries: list[tuple[float, int, Path, Path]] = []
        total = 0
        for meta_p in self.root.glob("*.json"):
            body_p = meta_p.with_suffix(".bin")
            try:
                meta = json.loads(meta_p.read_text(encoding="utf-8"))
                size = body_p.stat().st_size
            except (OSError, ValueError):
                continue
            total += size
            entries.append((float(meta.get("fetched_at_epoch", 0)), size, body_p, meta_p))
        entries.sort()
        while total > self.max_bytes and entries:
            _, size, body_p, meta_p = entries.pop(0)
            for p in (body_p, meta_p):
                with contextlib.suppress(OSError):
                    p.unlink()
            total -= size

    def stats(self) -> dict[str, Any]:
        n, total = 0, 0
        if self.root.is_dir():
            for p in self.root.glob("*.bin"):
                n += 1
                with contextlib.suppress(OSError):
                    total += p.stat().st_size
        return {"entries": n, "bytes": total, "max_bytes": self.max_bytes}
