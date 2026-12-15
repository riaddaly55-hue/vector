"""``git`` with a fixed argv in a repository confined to a directory tree.

Hardening (git can run programs named in its configuration, so configuration is controlled):

* system and global configuration are ignored (``GIT_CONFIG_NOSYSTEM``, ``GIT_CONFIG_GLOBAL``
  set to ``/dev/null``, a throw-away ``HOME``);
* the repository's own ``config`` is read *as a file* first and the repository is refused when
  it names anything git would execute or follow (hooks path, fsmonitor, filter/diff/merge
  drivers, pagers, editors, ssh/credential/gpg programs, includes, a worktree elsewhere);
* every call also forces ``core.hooksPath=/dev/null``, ``core.fsmonitor=false``, no signing,
  no pager and ``protocol.allow=never`` (no transport at all: nothing can be fetched or
  pushed);
* repository discovery stops at the confinement root (``GIT_CEILING_DIRECTORIES``) and the
  top level and git directory must both be inside it.

There is no push, fetch, reset --hard or clean here.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from vector.devexec.runner import ExecError, ExecLimits, ExecResult, resolve_program, run

GIT_LIMITS = ExecLimits(
    timeout_s=60.0,
    max_output_bytes=2_000_000,
    kill_after_output_bytes=32_000_000,
    cpu_s=60,
    memory_mb=1024,
    # git gets no transport at all (protocol.allow=never); a user namespace would only make
    # repository ownership checks fail where id mapping is refused
    isolate_network=False,
)
FORCED = (
    "-c", "core.hooksPath=/dev/null",
    "-c", "core.fsmonitor=false",
    "-c", "core.pager=cat",
    "-c", "commit.gpgsign=false",
    "-c", "tag.gpgsign=false",
    "-c", "protocol.allow=never",
    "-c", "credential.helper=",
    "-c", "color.ui=false",
    "-c", "advice.detachedHead=false",
)  # fmt: skip
# configuration keys (lower case) that make git execute or read something chosen by the repo
_UNSAFE = re.compile(
    r"^(core\.(fsmonitor|hookspath|sshcommand|pager|editor|askpass|gitproxy|worktree)"
    r"|filter\..*|diff\..*\.(command|textconv)|merge\..*\.driver|include\..*|includeif\..*"
    r"|gpg\..*|credential\..*|sequence\.editor|pager\..*|uploadpack\..*|receive\..*"
    r"|remote\..*\.(uploadpack|receivepack|proxy)|http\..*proxy.*|core\.alternaterefs.*)$"
)
_SAFE_VALUE = {"core.fsmonitor": {"false", "0", "no", "off"}}
_BRANCH = re.compile(r"^(?!-)(?!.*\.\.)(?!.*//)(?!.*@\{)[A-Za-z0-9._/-]{1,100}(?<![./])$")
_SHA = re.compile(r"^[0-9a-f]{40}([0-9a-f]{24})?$")


class GitError(ExecError):
    pass


@dataclass(frozen=True)
class Identity:
    name: str = "VECTOR"
    email: str = "vector@localhost"


def valid_branch(name: str) -> str:
    if not _BRANCH.match(name) or name.endswith(".lock") or name in ("HEAD", "-"):
        raise GitError("invalid_branch", f"{name!r} is not an acceptable branch name")
    return name


def valid_path(p: str) -> str:
    q = p.replace("\\", "/").strip()
    parts = q.split("/")
    if (
        not q
        or q.startswith(("/", "-", "~", ":"))
        or ".." in parts
        or ".git" in parts
        or "\x00" in q
    ):
        raise GitError("invalid_path", f"{p!r} is not a plain path inside the repository")
    return q


def _real(p: str) -> Path:
    return Path(os.path.realpath(p))


class GitRepo:
    """A repository at or above ``path``, confined to ``confine`` (the workspace root)."""

    def __init__(self, path: Path, *, confine: Path, limits: ExecLimits = GIT_LIMITS) -> None:
        self.path = Path(os.path.realpath(path))
        self.confine = Path(os.path.realpath(confine))
        self.limits = limits
        self._git = resolve_program("git")
        self.toplevel: Path | None = None
        self.git_dir: Path | None = None

    def _inside(self, p: Path) -> bool:
        return p == self.confine or p.is_relative_to(self.confine)

    def _env(self, extra: dict[str, str] | None = None) -> dict[str, str]:
        from vector.devexec.runner import scrubbed_env

        env = scrubbed_env(
            "/nonexistent", path_dirs=[os.path.dirname(self._git)], extra=extra or {}
        )
        env.update(
            GIT_CONFIG_NOSYSTEM="1",
            GIT_CONFIG_GLOBAL="/dev/null",
            GIT_CEILING_DIRECTORIES=str(self.confine.parent),
            GIT_OPTIONAL_LOCKS="0",
            GIT_PAGER="cat",
            GIT_EDITOR="true",
        )
        return env

    async def _raw(
        self, args: list[str], *, extra_env: dict[str, str] | None = None, cwd: Path | None = None
    ) -> ExecResult:
        return await run(
            [self._git, "--no-pager", *FORCED, *args],
            cwd=cwd or self.path,
            limits=self.limits,
            env=self._env(extra_env),
        )

    async def git(
        self, args: list[str], *, extra_env: dict[str, str] | None = None, check: bool = True
    ) -> ExecResult:
        if self.toplevel is None:
            await self.open()
        res = await self._raw(args, extra_env=extra_env, cwd=self.toplevel)
        if check and (res.status != "completed" or res.exit_code != 0):
            first = res.output.strip().splitlines()[-1:] or [res.status]
            raise GitError(
                "git_failed",
                f"git {args[0]} failed ({res.status}, {res.exit_code}): {first[0][:300]}",
            )
        return res

    async def open(self) -> dict[str, Any]:
        """Locate the repository and refuse unsafe ones. Returns the safety report."""
        res = await self._raw(["rev-parse", "--show-toplevel", "--absolute-git-dir"])
        if res.exit_code != 0:
            raise GitError("not_a_repository", "the directory is not inside a git repository")
        lines = res.output.strip().splitlines()
        if len(lines) < 2:
            raise GitError("not_a_repository", "git did not report the repository location")
        top, gdir = _real(lines[0]), _real(lines[1])
        if not self._inside(top) or not self._inside(gdir):
            raise GitError(
                "repository_outside_workspace",
                "the repository's top level or git directory is outside the workspace",
            )
        unsafe: list[str] = []
        for cfg in (gdir / "config", gdir / "config.worktree"):
            if not cfg.is_file():
                continue
            listed = await self._raw(
                ["config", "--file", str(cfg), "--no-includes", "--list"], cwd=gdir
            )
            if listed.exit_code != 0:
                raise GitError("unreadable_config", "the repository configuration is unreadable")
            for line in listed.output.splitlines():
                key, _, value = line.partition("=")
                key = key.strip().lower()
                if _UNSAFE.match(key) and value.strip().lower() not in _SAFE_VALUE.get(key, set()):
                    unsafe.append(key)
        if unsafe:
            raise GitError(
                "unsafe_repository_config",
                "the repository configuration names programs or files git would run or follow: "
                + ", ".join(sorted(set(unsafe))[:10]),
            )
        self.toplevel, self.git_dir = top, gdir
        return {"toplevel": str(top), "git_dir": str(gdir), "config_checked": True}

    # ---- reads ---------------------------------------------------------------------------

    async def head(self) -> dict[str, Any]:
        sha = await self.git(["rev-parse", "--verify", "-q", "HEAD"], check=False)
        branch = await self.git(["symbolic-ref", "-q", "--short", "HEAD"], check=False)
        return {
            "sha": sha.output.strip() if sha.exit_code == 0 else None,
            "branch": branch.output.strip() if branch.exit_code == 0 else None,
        }

    async def status(self) -> dict[str, Any]:
        res = await self.git(["status", "--porcelain=v1", "-z", "--untracked-files=normal"])
        entries = []
        items = res.output.split("\x00")
        i = 0
        while i < len(items):
            it = items[i]
            i += 1
            if len(it) < 4:
                continue
            x, y, p = it[0], it[1], it[3:]
            e: dict[str, Any] = {"path": p, "index": x, "worktree": y}
            if x in "RC":
                e["from"] = items[i] if i < len(items) else None
                i += 1
            entries.append(e)
        tracked = [e for e in entries if e["index"] != "?"]
        head = await self.head()
        return {
            **head,
            "entries": entries[:500],
            "changed_tracked": len(tracked),
            "untracked": len(entries) - len(tracked),
            "clean": not tracked,
            "truncated": res.truncated or len(entries) > 500,
        }

    async def diff(
        self, *, base: str | None = None, staged: bool = False, paths: list[str] | None = None
    ) -> dict[str, Any]:
        args = ["diff", "--no-ext-diff", "--no-textconv", "--no-color"]
        if staged:
            args.append("--cached")
        if base is not None:
            args.append(base if _SHA.match(base) else valid_branch(base))
        spec = ["--", *(valid_path(p) for p in paths or [])]
        res = await self.git([*args, *spec])
        stat = await self.git([*args, "--numstat", *spec])
        files = []
        for line in stat.output.splitlines():
            parts = line.split("\t")
            if len(parts) == 3:
                files.append(
                    {
                        "path": parts[2],
                        "added": int(parts[0]) if parts[0].isdigit() else None,
                        "removed": int(parts[1]) if parts[1].isdigit() else None,
                    }
                )
        return {"diff": res.output, "truncated": res.truncated, "files": files[:500]}

    async def log(self, *, limit: int = 20, ref: str | None = None) -> list[dict[str, str]]:
        args = ["log", f"-n{max(1, min(limit, 200))}", "--format=%H%x1f%an%x1f%ae%x1f%aI%x1f%s%x1e"]
        if ref is not None:
            args.append(ref if _SHA.match(ref) else valid_branch(ref))
        args.append("--")
        res = await self.git(args, check=False)
        if res.exit_code != 0:  # e.g. no commits yet
            return []
        out = []
        for rec in res.output.split("\x1e"):
            f = rec.strip("\n").split("\x1f")
            if len(f) == 5:
                out.append(
                    {"sha": f[0], "author": f[1], "email": f[2], "date": f[3], "subject": f[4]}
                )
        return out

    async def branch_exists(self, name: str) -> bool:
        res = await self.git(
            ["show-ref", "--verify", "-q", f"refs/heads/{valid_branch(name)}"], check=False
        )
        return res.exit_code == 0

    # ---- writes (callers must hold an approval) ------------------------------------------

    async def create_branch(self, name: str, start: str) -> dict[str, Any]:
        valid_branch(name)
        if not _SHA.match(start):
            raise GitError("invalid_start", "the branch start must be a full commit sha")
        if await self.branch_exists(name):
            raise GitError("branch_exists", f"branch {name} already exists")
        await self.git(["switch", "--no-guess", "-c", name, start])
        return await self.head()

    async def switch(self, name: str) -> dict[str, Any]:
        """Switch branches; git refuses when local changes would be overwritten."""
        await self.git(["switch", "--no-guess", valid_branch(name)])
        return await self.head()

    async def delete_merged_branch(self, name: str) -> None:
        await self.git(["branch", "-d", valid_branch(name)])

    async def commit(self, paths: list[str], message: str, identity: Identity) -> dict[str, Any]:
        files = [valid_path(p) for p in paths]
        if not files:
            raise GitError("nothing_to_commit", "no paths to commit")
        msg = message.replace("\x00", "").strip()
        if not msg:
            raise GitError("invalid_message", "the commit message is empty")
        for v in (identity.name, identity.email):
            if not v or any(c in v for c in "<>\n\x00"):
                raise GitError("invalid_identity", "the author identity is not acceptable")
        ident = {
            "GIT_AUTHOR_NAME": identity.name,
            "GIT_AUTHOR_EMAIL": identity.email,
            "GIT_COMMITTER_NAME": identity.name,
            "GIT_COMMITTER_EMAIL": identity.email,
        }
        await self.git(["add", "--", *files], extra_env=ident)
        await self.git(
            ["commit", "--no-verify", "--no-edit", "-q", "-m", msg[:5000], "--", *files],
            extra_env=ident,
        )
        return await self.head()
