# Day 16 Programming Intelligence v0: acceptance

Date: 2026-12-04. These are offline tests only: no network, no model, no paid service.

The analysed projects are small synthetic fixtures defined in `tests/test_programming.py`
(a Python package `shop` with a CLI, a FastAPI route, a test, a YAML config containing a
password, and a TypeScript/React `web` folder with one deliberately broken file), plus this
repository itself for the resource measurements. **No analysed code was executed** in any
test: diagnoses are never reproduced and no fix is called verified.

Classification:
- **fully implemented**: met within the stated V0 scope, by code and tests;
- **partially implemented**: met with a documented restriction;
- **deferred**: not built.

## Acceptance criteria

| # | Criterion | Classification | Evidence and restriction |
|---|---|---|---|
| 1 | Inspect an authorized software project | fully implemented | `test_tools_go_through_guardian_and_persist`, `test_workspace_boundary_and_sensitive_files`, `test_programming_api`; reads only through the workspace confinement |
| 2 | Architecture representation | **partially implemented** | components, edges, cycles, important modules, entry points, routes, static flows (`test_dependency_graph_and_architecture`, `test_structure_discovery`); flows follow imports and handler calls only (no dynamic dispatch) |
| 3 | Files and dependencies | fully implemented | internal edges with lines, external imported vs declared vs locked, unresolved imports reported (`test_dependency_graph_and_architecture`) |
| 4 | Analyse supported languages | **partially implemented** | Python/JSON/YAML/TOML fully parsed; TypeScript/JavaScript/Markdown partially parsed (lexer, no type checking); level recorded per file (`test_python_parsing_symbols_imports_and_rules`, `test_typescript_and_javascript_parsing`, `test_data_files_and_parse_levels`) |
| 5 | Diagnose errors | **partially implemented** | Python tracebacks, JS stacks, tsc, mypy, ruff, pytest, vitest, messages, descriptions (`test_traceback_interpretation_and_confirmed_fix`, `test_other_report_formats`); root-cause rules cover common error kinds only |
| 6 | Confirmed vs hypotheses | fully implemented | `confirmed_static` / `suspected` / `not_supported`; `reproduced: false` everywhere (`test_root_cause_ranking_and_suspected_defects`) |
| 7 | Traceable patches | fully implemented | id, targets, original/new sha256, changes with reasons, diff, issue, expected behaviour, regressions, verification plan (`test_patch_generation_is_traceable`) |
| 8 | Stale / concurrent detection | fully implemented | `stale` on any hash change, deleted target or pre-existing created file; apply refused, user edit kept; applied patches checked against their new hashes (`test_patch_hash_validation_and_concurrent_modification`, `test_diagnose_propose_validate_and_apply`) |
| 9 | Validate changes | **partially implemented** | syntax and static delta of every changed file, re-application consistency; tests, type checks and linters are listed, not run |
| 10 | Verification reports | fully implemented (honest) | eight checks with status and limitation; `not_run` where tooling would be needed; no `verified` status (`test_verification_report_is_honest`) |
| 11 | Programming Agent | **partially implemented** | proposes programming tools from EN/AR rules, reports computed findings with record ids; verification agent flags them; cannot apply patches (`test_programming_agent_proposes_and_reports`, `test_strategy_programming_with_support`); no model-based understanding |
| 12 | Memory with correct status | fully implemented | system reference active; findings candidates ("Unverified"); user notes user-confirmed with their own subject (`test_memory_references_keep_status`, `test_programming_api`) |
| 13 | Existing and new tests pass | fully implemented | see "Test results" |
| 14 | All CI jobs pass | see the commit's CI run (recorded in the delivery report) | |

### Brief parts not covered by a criterion above

| Part | State |
|---|---|
| Secrets not exposed | sensitive files never read; `SEC001` without value; snippets redacted; patches containing secrets refused (`test_secrets_are_detected_without_exposing_values`, `test_workspace_boundary_and_sensitive_files`, the API test checks every record) |
| Never read outside the workspace | `..`, absolute and denied paths refused; symlinked files and directories skipped (`test_workspace_boundary_and_sensitive_files`; live server: `path_traversal`) |
| No modification without explicit authorization | only `programming.apply_patch` writes; refused for non-user actors; `confirm: true` required; `fs.write` per target checked by Guardian; never offered to agents |
| No execution | the library cannot import `os`, `subprocess`, `importlib`, `socket`, … (import contract); `test_base_install_and_no_execution` analyses a file whose top level would write a marker file and checks that it was not written |
| Research references | tools accept `research_id`; research view and report list programming records, never as evidence (`test_research_links_programming_records`) |
| Persistence | migration 0013 up/down (`test_migration_down_removes_the_table`); records survive a restart |
| Change planning | `plan_change` 7 steps, `executed: false` (`test_analysis_metrics_refactoring_and_plan`) |

## Defects found and fixed during acceptance

- **A user note superseded the memory reference.** Notes used the record's subject, so the
  memory engine treated them as a newer version of the system reference. Notes now have
  their own subject `programming_note:{record}:{hash}`; tests assert the reference stays
  active.
- **False `IMP001` errors on modules that exist but are never read.** Files named
  `secrets.py` match the workspace's sensitive pattern and are (correctly) not read; imports of
  them were reported as unresolvable. Such imports now resolve to the unread path without an
  error; a genuinely missing module is still reported. On this repository: 11 false errors → 0.
- **An applied patch failed `patch_consistency`.** Verification compared the files with the
  original hashes, which the applied patch had replaced. Applied patches are now checked
  against their new hashes (`applied_intact` / `changed_since_apply`).
- **A pytest summary line was not understood**, and **linter reports produced a "raised"
  hypothesis**. The summary now yields the error type without inventing a location (the test
  file is where the failure surfaced, not where it happened); the location comes from the
  static finding if the source demonstrates it. Linter/compiler reports no longer get runtime
  hypotheses. `module 'x' has no attribute 'y'` is now checked against the module's names.

## Test results

| Run | Result |
|---|---|
| Backend, full environment (`--extra scientific`) | 885 passed, 0 failed (≈ 4 min) |
| Backend, base install (`uv sync --locked`) | 782 passed, 103 skipped (scientific-only tests), 0 failed |
| `tests/test_programming.py` | 25 passed |
| Frontend (`pnpm typecheck`, `pnpm test`, `pnpm build`) | clean, 65 passed, built |
| ruff check / format, mypy (208 files) | clean |
| import-linter | 20 contracts kept (new: "Programming is a static-analysis library") |
| secret scan | 0 findings |

Coverage (statements and branches, full run): total 89%. Programming modules: `model` 100%,
`project` 91%, `languages` 91%, `api/programming` 91%, `secrets` 89%, `verify` 88%,
`dataparse` 83%, `patch` 82%, `tools/programming` 82%, `diagnose` 79%, `understand` 79%,
`pyparse` 77%, `scriptparse` 73%, `analysis` 70%, `report` 67%. About 84% of the package's
statements are executed by tests.

### Base installation

Without the `scientific` extra, the programming engine needs nothing new (standard library,
PyYAML, pydantic). `test_base_install_and_no_execution` runs it in a subprocess that blocks
NumPy, SciPy, SymPy, mpmath and Pint. The base-install suite on the final code: 782 passed,
103 skipped (scientific-only tests), 0 failed.

### End-to-end against a running server

`vector serve` (default profile, temporary data directory, workspace = a copy of the
synthetic project), driven over HTTP:

- no token → 401;
- `POST /programming/projects` → completed (13 files: 9 fully, 4 partially parsed);
- `POST /programming/diagnoses` with the NameError traceback → `confirmed_static`,
  "replace 'itemz' with 'items' on line 21", `reproduced: false`;
- `POST /programming/patches` from the diagnosis → `proposed`, one-line diff;
- the file is edited concurrently → validate `stale` with both hashes; apply → `patch_stale`,
  the user's edit is still there;
- the file is restored → apply completed, `verification_status: unverified`, file written;
- `POST /programming/verifications` with the patch → `issues_found` (the deliberately broken
  `.ts` file), `patch_consistency: passed`, type check / lint / test planning `not_run`;
- the password from `config.yaml` appears in none of the four records;
- `path: "../"` → refused, `path_traversal`;
- the server log has no errors.

Preview profile: `POST /programming/projects` → 403 (tools disabled);
`scripts/smoke_hud.mjs` → all checks passed (13 screens, websocket, no console errors, RTL,
anonymous rejection). The HUD was not changed.

## Resource measurements (CI container, not the reference Chromebook)

Inspecting this repository through `ProgrammingService` (484 files read, 9.8 MB of text, 46
skipped: 35 excluded directories, 8 over 512 KB, 3 sensitive):

| measure | value |
|---|---|
| snapshot read | 0.5 s |
| `inspect_project` end to end (read, build, store) | 3.3–3.5 s |
| model build under `tracemalloc` | 9.4 s (tracing overhead), peak traced 31 MB |
| `verify` on `backend/` | 2.6–2.7 s |
| process max RSS | 158 MB (45 MB before the analysis) |
| stored project record | 2.2 MB JSON (no trimming needed; limit 6 MB) |

Analyses run one at a time (a lock), in a worker thread, so the event loop stays responsive.
Limits: 3 000 files, 512 KB per file, 24 MB in total. On this repository: 284 files fully
parsed, 132 partially, 40 textually, 28 unsupported; 59 components, 1 182 internal edges,
3 import cycles, 23 entry points, 672 tests discovered; 0 errors after the fixes above.

## Security audit

- **Guardian.** All seven tools go through `ToolService` → Guardian: `fs.read` on the resolved
  directory plus the new catalogue entry `programming.analysis` (R0); `apply_patch`
  additionally needs `fs.write` on every target (R1). The catalogue stays fail-closed. Every
  call is audited (`authorize:tool:…`, `execute:…`); the audit chain verifies.
- **Execution.** None. The library has no file, process, network or import-machinery access
  (import contract); the service reads bytes only. No shell, no subprocess, no `eval`.
- **Writes.** Only `apply_patch`: user actor, `confirm: true`, re-validation, atomic write with
  the expected sha256 (a concurrent change → 409, nothing overwritten). Agents are never
  offered it; a call by an agent actor is refused.
- **Confinement.** Workspace rules apply unchanged: traversal, absolute paths, the data
  directory and denied roots are refused; symlinks are not followed; sensitive names are not
  read; dependency/build directories are skipped.
- **Secrets.** Not read from sensitive files; detected elsewhere without the value; every
  snippet passes through redaction; patch content with a secret is refused; the secret scan
  of the repository is clean.
- **Untrusted content.** Tool outputs keep the untrusted envelope; agents see a summary with
  `executed: false`, `reproduced: false`.
- **No new dependency, no network, no model call, no paid service.**

## Deferred

- Running tests, type checkers, linters or builds (needs an isolated, explicitly authorized
  worker with resource and network limits).
- Semantic analysis: type inference, TypeScript type checking, cross-file data flow.
- Other languages beyond textual inspection.
- Code generation, documentation generation, Git integration, automatic repair.
- Measurements on the reference Chromebook.
