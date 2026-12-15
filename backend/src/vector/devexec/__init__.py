"""Bounded execution of development commands (project tests, ``git``) for the programming
workflow.

This package only *starts* processes; it decides nothing. Every caller reaches it through a
Guardian-checked tool (``vector.tools.programming_workflow``), which needs the user's approval
for anything that runs project code. What the runner enforces itself:

* a fixed argv (never a shell), resolved to an absolute executable;
* a working directory given by the caller (the tools confine it to the workspace);
* a scrubbed environment built from an allowlist (no tokens, keys or proxy credentials);
* a wall-clock timeout that kills the whole process group, and an output size cap;
* CPU, memory, file-size, core-dump and open-file rlimits (POSIX ``resource``);
* on Linux, a new user + network namespace when the kernel allows unprivileged namespaces,
  so the child has no network. When the kernel refuses, the child still has the host's
  network and the result says so (``network: not_isolated``): network isolation is
  best-effort, not a guarantee, without an OS sandbox.

It is **not** a file-system sandbox: the child can read and write whatever the operating
system user can. See docs/programming-workflow.md.
"""

from __future__ import annotations

from vector.devexec.runner import ExecError, ExecLimits, ExecResult, run, scrubbed_env

__all__ = ["ExecError", "ExecLimits", "ExecResult", "run", "scrubbed_env"]
