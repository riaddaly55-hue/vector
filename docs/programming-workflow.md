# Programming workflow: tests, git and verified changes

Catalogue items: `programming.dev.tests`, `programming.dev.git`, `programming.dev.verify`,
`programming.dev.plan`, and the process-execution part of `guardian.policy.sandbox`.

The static engine (docs/programming.md) reads, diagnoses and proposes patches without running
anything. This layer adds the vertical slice

    repository -> analysis / diagnosis -> proposed patch -> plan
      -> (owner approves) baseline tests -> work branch -> apply -> tests -> comparison
      -> commit on the branch -> verification report -> (on request, approved) rollback

with the project's **real** test runner and the **real** `git`, each step through the
ToolService and Guardian.

## What works

| tool | what it does | Guardian |
|---|---|---|
| `programming.run_tests` | runs the project's tests (pytest / unittest / `npm test` / `go test`, detected from the files, or an allowlisted explicit command); parses counts, per-test outcomes and failures with file:line and a condensed traceback that `programming.diagnose` reads | `fs.read`, `fs.write`, `proc.exec` on the project dir, `programming.analysis`; **R3: approval every time** |
| `programming.git_status` / `git_diff` / `git_log` | branch, HEAD, changed files; unified diff with numstat; recent commits | `fs.read`, `programming.analysis`; R0 |
| `programming.git_branch` | create a branch at HEAD and switch to it | + `git.commit`, `proc.exec`; R3, approval, user only |
| `programming.git_commit` | commit exactly the files of an applied, still-intact patch, optionally on a new branch; author configurable (default `VECTOR <vector@localhost>`); never pushes | R3, approval, user only |
| `programming.workflow_plan` | from a patch, or from a diagnosis's mechanical fix (proposes the patch), builds a 9-step ordered plan with target files, the detected test command, the static change plan and blockers (patch not valid, dirty tree, detached HEAD, branch exists, no test command) | R0 (reads files and `git status`) |
| `programming.workflow_execute` | runs the plan: preflight (base branch and commit unchanged, tracked files clean) -> baseline tests -> branch `vector/<slug>-<id>` -> `apply_patch` (sha256 re-validated) -> tests -> comparison -> commit of the target files only -> verdict | R3, approval, user only |
| `programming.workflow_rollback` | switches back to the base branch (git refuses if local changes would be lost); the work branch is kept; the patch record becomes `rolled_back` (and validates again) | R3, approval, user only |

Verdicts: `verified` (tests pass after, none broken), `improved` (some fixed, some still
failing, none broken), `not_fixed`, `regressed` (a test that passed now fails, or a new failing
test), `inconclusive` (a run timed out or did not complete), `failed` (a step failed; the
record names the stage). Records are stored in `programming_record` with new kinds
`test_run`, `workflow` and `git_commit` (no migration needed: `kind` is free text). Every
workflow keeps an event log (planned, started, baseline_tests, branch_created, patch_applied,
tests, committed, rolled_back).

REST (token required): `POST /programming/test-runs`, `GET /programming/git/status|diff|log`,
`POST /programming/git/branches`, `POST /programming/patches/{id}/commit`,
`POST /programming/workflows`, `POST /programming/workflows/{id}/execute`,
`POST /programming/workflows/{id}/rollback`. Calls that run a process return
`awaiting_approval` with an approval id; the owner grants it with
`POST /guardian/approvals/{id}` and runs it with `POST /tools/executions/{id}/execute`.

## How execution is bounded (`vector.devexec`)

* **Approval.** `proc.exec` is R3. The ToolService never marks a request sandboxed, so
  Guardian's `execution_requires_approval` rule asks the owner for every run, whoever
  proposes it (agents too; a tainted proposal hits `tainted_execution`, also ASK). The writers
  are additionally refused for any proposer that is not the user.
* **Fixed argv, no shell.** The runner builds the argv itself (for pytest:
  `python -m pytest -q -rA --tb=native -p no:cacheprovider --rootdir=<project>
  --confcutdir=<project>` and `-c /dev/null` when the project has no pytest configuration, so
  no configuration or `conftest.py` above the project is loaded). Explicit commands must match
  `pytest ...`, `python -m pytest|unittest ...`, `npm test ...` or `go test ...`; arguments
  are restricted to a safe character set, no absolute paths, no `..`, and options that move
  the root, config or temp dir are refused. This is checked before the approval is requested.
* **Working directory** is the resolved project directory inside the workspace
  (`Workspace.resolve`: no traversal, sensitive names or symlink escapes).
* **Environment** is built from an allowlist (`LANG`, `PATH` of the interpreter's dir and
  the default path, a fresh temporary `HOME`/`TMPDIR`, `CI=1`, Python no-bytecode / hash seed
  / no user site). Nothing is inherited: no tokens, API keys, `VECTOR_*`, `HTTP(S)_PROXY`
  credentials or SSH agent sockets. A test asserts that a secret variable and proxy
  credentials set in the server are not visible to the child.
* **Limits.** Wall-clock timeout (run_tests up to 280 s; 120 s per run inside a workflow,
  because one tool call is limited to 300 s) that kills the whole process group; when the
  program exits, anything it left in its process group is killed too. Output is kept as head
  + tail up to the cap (default 1 MiB) and the process is killed beyond 16x the cap (at least
  1 MB). A small launcher (`python -I -S -c ...`, no `preexec_fn`) sets `RLIMIT_CPU`,
  `RLIMIT_AS` (Python runners; `RLIMIT_DATA` for node/go, which reserve address space),
  `RLIMIT_FSIZE`, `RLIMIT_CORE=0`, `RLIMIT_NOFILE`, then `execv`s the program and reports what
  it could set; the report is stored with each run.
* **Network (best-effort).** On Linux the launcher creates a new user + network namespace
  when the kernel allows unprivileged namespaces; the child then has no route at all. Where
  the kernel refuses, the child keeps the host's network and the run records
  `network: not_isolated: <reason>` (and the statement says so). Without an OS sandbox,
  network isolation is not guaranteed. npm and go are additionally told to stay offline
  (`npm_config_offline`, `GOPROXY=off`, `GOTOOLCHAIN=local`).
* **git hardening** (`vector.devexec.git`): system and global config ignored, throw-away
  HOME, discovery stops at the workspace (`GIT_CEILING_DIRECTORIES`), top level and git dir
  must be inside the workspace; the repository's own `config` is read as a file first and the
  repository is **refused** if it names anything git would run or follow (fsmonitor, hooks
  path, filter/diff/merge drivers, pager, editor, ssh/credential/gpg programs, includes,
  worktree elsewhere); every call forces `core.hooksPath=/dev/null`, `core.fsmonitor=false`,
  no signing, `protocol.allow=never` (no fetch or push is possible), `--no-ext-diff
  --no-textconv`, commits with `--no-verify`. Branch names and paths are validated before git
  sees them. There is no push, fetch, reset or clean.

## Verification

`backend/tests/test_programming_workflow.py` (real subprocesses, real git, real Guardian):

* a temporary git repo with `calc.py` (`sum(itemz)`) and a failing test: `run_tests` is
  `awaiting_approval` for the user and an agent, nothing runs before approval or after a
  denial (a marker file written by a test proves it), an off-allowlist command is refused
  before approval; once approved, pytest (`sys.executable -m pytest`) reports
  `test_total` failed at `calc.py:2` NameError, the two others passed;
* the traceback from that run feeds `programming.diagnose` -> `workflow_plan` (proposes the
  mechanical fix) -> agent execution refused (`forbidden`) -> user execution after approval:
  verdict `verified`, `fixed == ["test_calc.py::test_total"]`, nothing broken; checked
  independently with git: the work branch commit is authored by VECTOR, its parent is the
  base commit, it touches only `calc.py`, `main` still has the bug; rollback (approved) returns
  to `main` with the original file, the branch keeps the fix and the patch validates again;
* blockers (dirty tree) and the commit tool (custom author, new branch);
* timeout (a 60 s test stopped at 2 s), output cap (4 MB of output, 16 KiB stored, truncated),
  environment scrubbing, CPU and memory rlimits, no network when the namespace was created,
  background children stopped, unsafe repository config (fsmonitor, filter driver) refused
  without running it, branch/path validation, parsers for pytest / unittest / go / npm output
  and the before/after comparison, the command allowlist, and the REST endpoints.

## Limits (honest)

* **Not a file-system sandbox.** Tests run as the server's OS user and can read or write
  anything that user can (`RLIMIT_FSIZE` only bounds file sizes). That is why every run needs
  the owner's approval. A real sandbox (containers, seccomp, Landlock, gVisor) is not used.
* Network isolation depends on the kernel allowing unprivileged user namespaces; each run
  says whether it was isolated. A process that calls `setsid` escapes the process-group kill.
* The project's tests run with the server's Python unless the project has `.venv/bin/python`
  (`interpreter: auto|project_venv|vector`); missing dependencies show up as errors.
* Per-test comparison needs the runner to list tests: pytest (`-rA`), unittest (`-v`) and
  `go test -v` do; for `npm test` only the summary counts of jest/vitest-style output are
  parsed and the comparison falls back to the overall outcome (labelled as such).
* A passing test suite shows the tested behaviour only; it does not prove the program correct.
* Only one project process runs at a time per server (others get `busy`).
* Rollback switches branches; it does not delete the work branch or rewrite history.
* Not measured on the reference device.
