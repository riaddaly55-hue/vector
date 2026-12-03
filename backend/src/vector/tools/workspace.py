"""Workspace confinement for file tools.

Paths are always relative to one configured workspace root. Each access:
1. rejects absolute paths, ``~``, NUL bytes, ``..`` components and sensitive names
   (keys, credentials, ``.ssh``, ``.git`` internals, environment files);
2. resolves symlinks and checks the real path is inside the root (symlink escapes fail);
3. opens with ``O_NOFOLLOW`` and re-checks the opened descriptor's real location, so a
   path swapped for a symlink between check and use is caught;
4. writes atomically (temporary file in the same directory, ``fsync``, ``os.replace``)
   under a per-path lock, with optional optimistic concurrency (expected sha256).
"""

from __future__ import annotations

import contextlib
import fnmatch
import hashlib
import os
import stat
import threading
from collections.abc import Iterator
from pathlib import Path, PurePosixPath

from vector.tools.models import ToolError

SENSITIVE = (
    ".ssh",
    ".gnupg",
    ".aws",
    ".azure",
    ".kube",
    ".docker",
    ".netrc",
    ".npmrc",
    ".pypirc",
    ".git",
    ".env",
    ".env.*",
    "*.pem",
    "*.key",
    "*.p12",
    "*.pfx",
    "*.keystore",
    "id_rsa*",
    "id_ed25519*",
    "id_ecdsa*",
    "credentials*",
    "*.kdbx",
    "secrets.*",
    "token",
    "*.token",
    "cookies*",
    "login data*",
)
TEXT_SUFFIXES = frozenset(
    {
        ".txt",
        ".md",
        ".markdown",
        ".csv",
        ".tsv",
        ".json",
        ".yaml",
        ".yml",
        ".toml",
        ".ini",
        ".cfg",
        ".xml",
        ".html",
        ".htm",
        ".css",
        ".py",
        ".js",
        ".ts",
        ".tsx",
        ".jsx",
        ".sql",
        ".rs",
        ".go",
        ".java",
        ".c",
        ".h",
        ".cpp",
        ".hpp",
        ".sh",
        ".tex",
        ".bib",
        ".log",
        ".rst",
        "",
    }
)
_PROC = Path("/proc/self/fd")


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class Workspace:
    def __init__(self, root: Path, *, deny: tuple[Path, ...] = ()) -> None:
        self.root = Path(os.path.realpath(root))
        self.deny = tuple(Path(os.path.realpath(d)) for d in deny)  # e.g. the data directory
        self._locks: dict[str, threading.Lock] = {}
        self._guard = threading.Lock()

    # ---- path checks ---------------------------------------------------------------------

    def _clean(self, rel: str) -> PurePosixPath:
        if not isinstance(rel, str) or "\x00" in rel:
            raise ToolError("invalid_path", "path contains invalid characters")
        rel = rel.replace("\\", "/").strip()
        if rel in ("", "."):
            return PurePosixPath(".")
        p = PurePosixPath(rel)
        if p.is_absolute() or rel.startswith("~") or (len(rel) > 1 and rel[1] == ":"):
            raise ToolError("path_outside_workspace", "paths must be relative to the workspace")
        if any(part == ".." for part in p.parts):
            raise ToolError("path_traversal", "'..' is not allowed in workspace paths")
        for part in p.parts:
            low = part.lower()
            if any(fnmatch.fnmatch(low, pat) for pat in SENSITIVE):
                raise ToolError(
                    "sensitive_path",
                    f"access to {part!r} is not allowed (credentials, keys, "
                    "repository internals and environment files are excluded)",
                )
        return p

    def _inside(self, real: Path) -> bool:
        if not (real == self.root or real.is_relative_to(self.root)):
            return False
        return not any(real == d or real.is_relative_to(d) for d in self.deny)

    def resolve(self, rel: str) -> Path:
        """Real path inside the workspace, or a structured error."""
        p = self._clean(rel)
        real = Path(os.path.realpath(self.root / p))
        if not self._inside(real):
            raise ToolError(
                "path_outside_workspace",
                "the path resolves outside the workspace (symlink escape or excluded directory)",
            )
        return real

    def relative(self, real: Path) -> str:
        r = real.relative_to(self.root).as_posix()
        return r or "."

    def _verify_fd(self, fd: int, expected: Path) -> None:
        link = _PROC / str(fd)
        if link.exists():
            actual = Path(os.readlink(link))
            if not self._inside(actual):
                raise ToolError("path_outside_workspace", "the file moved outside the workspace")
        else:  # no /proc: compare identities
            st, cur = os.fstat(fd), os.stat(expected, follow_symlinks=False)
            if (st.st_dev, st.st_ino) != (cur.st_dev, cur.st_ino):
                raise ToolError("concurrent_change", "the file changed while it was opened")

    @contextlib.contextmanager
    def open_read(self, rel: str) -> Iterator[tuple[int, os.stat_result, Path]]:
        real = self.resolve(rel)
        try:
            fd = os.open(real, os.O_RDONLY | os.O_NOFOLLOW | getattr(os, "O_CLOEXEC", 0))
        except FileNotFoundError as exc:
            raise ToolError("not_found", "no such file in the workspace", status=404) from exc
        except OSError as exc:
            raise ToolError("unreadable", f"cannot open: {exc.strerror}") from exc
        try:
            self._verify_fd(fd, real)
            st = os.fstat(fd)
            if not stat.S_ISREG(st.st_mode):
                raise ToolError("not_a_file", "the path is not a regular file")
            yield fd, st, real
        finally:
            os.close(fd)

    def read_bytes(self, rel: str, limit: int) -> tuple[bytes, os.stat_result, Path]:
        with self.open_read(rel) as (fd, st, real):
            if st.st_size > limit:
                raise ToolError(
                    "file_too_large",
                    f"file is {st.st_size} bytes; limit {limit}",
                    size=st.st_size,
                    limit=limit,
                )
            chunks, total = [], 0
            while chunk := os.read(fd, 65536):
                total += len(chunk)
                if total > limit:
                    raise ToolError("file_too_large", "file grew beyond the limit while reading")
                chunks.append(chunk)
            return b"".join(chunks), st, real

    # ---- writes ----------------------------------------------------------------------------

    def lock(self, real: Path) -> threading.Lock:
        with self._guard:
            return self._locks.setdefault(str(real), threading.Lock())

    def write_atomic(
        self,
        rel: str,
        data: bytes,
        *,
        mode: str,
        expected_sha256: str | None,
    ) -> tuple[Path, str | None]:
        """Returns (real path, previous sha256 or None). ``mode``: create | overwrite."""
        p = self._clean(rel)
        if p == PurePosixPath("."):
            raise ToolError("invalid_path", "a file name is required")
        parent = self.resolve(str(p.parent)) if str(p.parent) != "." else self.root
        if not parent.is_dir():
            raise ToolError("parent_missing", "the parent directory does not exist", status=404)
        target = parent / p.name
        if not self._inside(target):
            raise ToolError("path_outside_workspace", "the path resolves outside the workspace")
        with self.lock(target):
            previous: str | None = None
            try:
                st = os.lstat(target)
            except FileNotFoundError:
                st = None
            if st is not None:
                if stat.S_ISLNK(st.st_mode):
                    raise ToolError("symlink_refused", "writing through a symlink is not allowed")
                if not stat.S_ISREG(st.st_mode):
                    raise ToolError("not_a_file", "the path exists and is not a regular file")
                if mode == "create":
                    raise ToolError(
                        "already_exists", "the file exists (use mode=overwrite)", status=409
                    )
                current, _, _ = self.read_bytes(self.relative(target), 1 << 30)
                previous = sha256_bytes(current)
                if expected_sha256 is None:
                    raise ToolError(
                        "expected_sha256_required",
                        "overwriting needs the sha256 "
                        "of the version you read (prevents lost updates)",
                        status=409,
                        current_sha256=previous,
                    )
                if previous != expected_sha256:
                    raise ToolError(
                        "concurrent_modification",
                        "the file changed since it was read",
                        status=409,
                        current_sha256=previous,
                    )
            elif mode == "overwrite":
                raise ToolError(
                    "not_found", "the file does not exist (use mode=create)", status=404
                )
            tmp = parent / f".{p.name}.vx-{os.getpid()}-{threading.get_ident()}.tmp"
            fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
            try:
                with os.fdopen(fd, "wb") as fh:
                    fh.write(data)
                    fh.flush()
                    os.fsync(fh.fileno())
                if os.path.realpath(parent) != str(parent):
                    raise ToolError("concurrent_change", "the directory moved during the write")
                os.replace(tmp, target)
            finally:
                with contextlib.suppress(FileNotFoundError):
                    os.unlink(tmp)
            return target, previous

    def mkdir(self, rel: str, *, parents: bool) -> tuple[Path, bool]:
        p = self._clean(rel)
        target = self.root / p
        real_parent = self.resolve(str(p.parent)) if str(p.parent) != "." else self.root
        if not self._inside(Path(os.path.realpath(target))) and not parents:
            raise ToolError("path_outside_workspace", "the path resolves outside the workspace")
        if target.is_symlink():
            raise ToolError("symlink_refused", "the path is a symlink")
        if target.exists():
            if target.is_dir():
                return Path(os.path.realpath(target)), False
            raise ToolError("already_exists", "a file with that name exists", status=409)
        if not parents and not real_parent.is_dir():
            raise ToolError("parent_missing", "the parent directory does not exist", status=404)
        # create one level at a time, re-checking each level stays inside
        cur = self.root
        for part in p.parts:
            cur = cur / part
            if cur.is_symlink() or not self._inside(Path(os.path.realpath(cur))):
                raise ToolError("path_outside_workspace", "the path resolves outside the workspace")
            if not cur.exists():
                os.mkdir(cur, 0o755)
        return Path(os.path.realpath(target)), True
