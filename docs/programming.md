# Programming Intelligence v0 (Day 16)

`vector.programming` reads a software project **statically** and produces structured, versioned
records:

- a project model: structure, modules, dependencies, architecture, entry points, routes, tests,
  docs and configuration;
- code analysis: findings, metrics, refactoring recommendations, change plans;
- diagnoses: traceback or error interpretation, root causes ranked by evidence, proposed
  corrections, the tests that would confirm them;
- patch proposals: bound to the sha256 of every target file;
- verification reports: what was checked, what was not, and why.

> **Nothing is executed.** No analysed code is run, imported or written by the engine. A
> diagnosis is never "reproduced"; a passing syntax or static check does not prove that a
> program is correct; an applied patch stays `unverified` until the project's own tests are
> run in the project's environment. Every record, tool output and report says so.

The only path that writes files is `programming.apply_patch`. It is a separate tool, refused
for any actor other than the user, requires `confirm: true`, is checked by Guardian for
`fs.write` on every target, re-validates the patch first and writes each file atomically with
the recorded original sha256 as the expected content. No agent definition lists it.

## Architecture

```
agent / API / research ──► ToolService ──► Guardian (fs.read on the directory + programming.analysis R0;
                               │                      apply: + fs.write per target, R1)
                               ▼  programming.* handler
                     ProgrammingService (vector.tools.programming)
                       - reads the directory through the confined Workspace into an in-memory Snapshot
                       - one analysis at a time (asyncio lock + worker thread), bounded sizes
                       - persists records in programming_record (migration 0013)
                               │  Snapshot (paths, sha256, text)
                               ▼
                     vector.programming (pure library: no file, process, network or storage access)
                       languages · pyparse · scriptparse · dataparse · secrets · project
                       analysis · diagnose · patch · verify · report · understand
```

An import contract enforces the library boundary: `vector.programming` may not import Guardian,
persistence, tools, agents, the API, `os`, `subprocess`, `socket`, `urllib`, `http`,
`importlib`, `shutil`, `multiprocessing`, `ctypes`, `pickle`, `runpy` or `code`. It only
receives text.

### Package layout

| module | role |
|---|---|
| `model.py` | schema ids (`programming.{project,analysis,diagnosis,patch,verification}.v0`), `Snapshot`, `SourceFile`, strict pydantic models (`Loc`, `Symbol`, `Import`, `Issue`, `Route`, `FileInfo`) |
| `languages.py` | language by suffix, parse level, file role (source, test, config, docs, data) |
| `pyparse.py` | Python via `ast`: symbols, signatures, calls, complexity, imports, routes, entry points, rules |
| `scriptparse.py` | TypeScript/JavaScript lexer (template literals, regex vs division, JSX): imports, exports, declarations, calls, tests, routes, balance |
| `dataparse.py` | JSON (JSONC for tsconfig/devcontainer/.vscode), YAML, TOML, Markdown |
| `secrets.py` | secret detection without reproducing values; redaction of every snippet |
| `project.py` | `ProjectModel`: resolution, graph, components, cycles, dependencies, flows |
| `analysis.py` | scoped findings, metrics, refactoring rules, change plans |
| `diagnose.py` | report parsing, frame mapping, hypothesis generators, ranking |
| `patch.py` | `PatchRequest`, exact-anchor edits, build, validate |
| `verify.py` | static checks and the project's own tooling (listed, not run) |
| `report.py` | text and Markdown for every record kind |
| `understand.py` | English/Arabic requests → proposed tool calls (rules) |

## Languages and parse levels

Every file records **how** it was understood; nothing is claimed beyond that.

| level | languages | meaning |
|---|---|---|
| `fully_parsed` | Python (`ast`), JSON, YAML, TOML | a real parser produced a syntax tree / data |
| `partially_parsed` | TypeScript, JavaScript (`.ts .tsx .js .jsx .mjs .cjs`), Markdown | a lexer recognises tokens, nesting and top-level declarations; **no type checking and no full grammar** |
| `textually_inspected` | other text; any file whose parser failed | lines only (secrets, size) |
| `unsupported` | binary or undecodable | not read beyond the byte check |

A Python file with a syntax error is `textually_inspected` with a `PY000` error at the parser's
location. TypeScript and JavaScript findings are lexical (rules listed under Code analysis). They do not replace `tsc` or ESLint, which `programming.verify`
lists as commands to run.

No optional dependency is needed: the engine uses the standard library, PyYAML and pydantic,
which the base installation already has.

## Project inspection (`programming.project.v0`)

Built from a snapshot read through the workspace:

- **Files**: language, parse level, parser, role, sha256, size, lines, module name, symbols
  (name, kind, qualified name, line range, parameters, required parameters, decorators,
  calls, complexity, annotation coverage, exported), imports (module, names, line, resolved
  path or external), routes, issues, entry point, tests.
- **Packages and modules**: Python packages through `__init__.py` chains.
- **Internal dependencies**: resolved imports as edges with the line. JS/TS resolution covers
  extensions, `index` files, `.js` → `.ts`, `tsconfig` `paths` aliases and directory packages.
  An internal import that cannot be resolved is reported (`IMP001`), never guessed.
- **External dependencies**: imported vs declared (`pyproject.toml`, `requirements*.txt`,
  `package.json`), with lock-file presence; Node built-ins and the Python standard library are
  excluded. `DEP001` imported but undeclared; `DEP003` declared but not in the lock file.
- **Architecture**: components (one per directory) with file counts, languages, roles,
  `depends_on` / `used_by` edge counts; import cycles (Tarjan, `IMP002`); important modules
  (most imported).
- **Entry points**: declared scripts (`[project.scripts]`, `package.json` `bin`/`scripts`),
  `if __name__ == "__main__"` guards, conventional files (`main.*`, `index.*`, `app.*`).
- **API boundaries**: FastAPI/Flask-style decorators (`@app.get("/x")`) and Express-style
  calls (`app.get("/x", ...)`).
- **Tests**: test files and test functions; test targets (which source files each test
  imports).
- **Docs and configuration**: Markdown headings and broken relative links (`MD002`); config
  files with parse status.
- **Static execution flows**: from each entry point, the files reached through resolved
  imports (breadth-first, 4 levels, bounded steps); from each route, its handler and the
  symbols it calls. They are *static*: dynamic dispatch, plugins and reflection are not
  followed, and the record says so in `limitations`.

### Workspace boundary and secrets

The service reads only through `Workspace` (the Day 11 confinement):

- the path must be a directory inside the workspace; `..`, absolute paths outside it, the data
  directory and denied roots are refused;
- symlinks (files and directories) are skipped, never followed;
- sensitive names (`.env*`, `*.key`, `*.pem`, `id_*`, `secrets.*`, `.git`, `*token*` …) are
  skipped and **never read**;
- build and dependency directories (`node_modules`, `.venv`, `dist`, `build`, caches …) are
  skipped;
- limits: 3 000 files, 512 KB per file, 24 MB in total; each skipped entry is listed with its
  reason, and truncation is recorded.

Secrets inside readable files (for example a password in `config.yaml`) are reported as
`SEC001` **without the value**, and every snippet stored or returned passes through the kernel
redaction plus the programming rules. A patch whose new content contains a secret is refused
(`secret_in_content`).

## Code analysis (`programming.analysis.v0`)

`programming.analyze_code` takes an optional scope (paths or directories) and returns:

- issue counts by severity, category and rule; the issues (suppressed ones marked, e.g.
  `# noqa`, `// eslint-disable-next-line`, `@ts-expect-error`);
- metrics: files, lines, symbols, average and maximum complexity, annotation coverage;
- refactoring recommendations with the measured value and its threshold: `RF001` function over
  80 lines, `RF002` complexity over 15, `RF003` more than 7 parameters, `RF004` file over 1 000
  lines, `RF005` duplicated 8-line blocks, `RF006` import cycle;
- with an objective and targets, a **change plan**: 7 steps (understand, locate, related code,
  design, edits, tests, verification), risks, the affected tests and dependents;
  `executed: false`.

Python rules: `PY000` syntax error, `PY100` bare `except:`, `PY101` swallowed exception,
`PY102` mutable default, `PY103` unused import, `PY104` `eval`/`exec`, `PY105` `== None`,
`PY106` shell execution, `PY107` unreachable statement, `PY108` redefinition, `PY110` `is` with
a literal, `PY111` f-string without placeholders, `PY112` undefined name (skipped when a star
import or a module `__getattr__` makes the answer unknowable). TypeScript/JavaScript:
`SC001`/`SC002` balance and lexer errors, `JS100` loose equality, `JS101` `debugger`, `JS102`
`eval`/`new Function`, `JS103` `console.log`, `JS104` `var`, `JS105` empty `catch`, `TS100`
explicit `any`, `TS101` `@ts-ignore`.

## Diagnosis (`programming.diagnosis.v0`)

`programming.diagnose` takes an error text and/or a description. Its nine recorded stages
follow the brief:

1. **understand**: the report kind (Python traceback, JS stack, TypeScript compiler, mypy,
   ruff, pytest, vitest, a plain error message or a description) and the error type/message;
2. **locate files**: every frame mapped to a project file by path suffix:
   `mapped`, `ambiguous` (several candidates, listed), `external` (site-packages, node
   internals) or `unmapped`;
3. **related functions**: the enclosing symbol of each mapped frame, its callers and callees;
4. **root causes**: hypothesis generators by error kind, for example:
   - NameError: names in scope, closest defined names (scope-aware), mechanical correction;
   - TypeError arity: call-site arguments compared with the signature;
   - `NoneType` attribute: functions on the path that can return `None`;
   - missing attribute, import errors, static findings in the failing function;
   - a description only: symbols named in the report;
5. **inspect code**: the source line at each mapped frame is compared with the frame's text;
   a mismatch is recorded as evidence *against* (the file may have changed);
6. **rank by evidence**: each hypothesis carries its evidence items (`supports` true/false)
   and a score; hypotheses are sorted by score;
7. **propose correction**: a description, and mechanical edits only when they are exact
   (e.g. replace one name on one line);
8. **explain**: why the evidence points there;
9. **define tests**: the regression test to write and the existing tests that import the code.

**Statuses** (never more than the evidence allows):

| status | meaning |
|---|---|
| `confirmed_static` | the current source itself demonstrates the defect (the undefined name is undefined; the call passes fewer arguments than the signature requires) |
| `suspected` | indirect evidence (a function on the path can return `None`) |
| `not_supported` | the claim could not be tied to the source (e.g. the frame line does not match) |

`reproduced` is always `false`: V0 runs no code. A frame that cannot be located produces no
invented location.

## Patches (`programming.patch.v0`)

A patch is a **proposal**. `programming.propose_patch` accepts explicit edits or a diagnosis
hypothesis with a mechanical correction. A record contains:

- `patch_id`, the related issue, diagnosis and hypothesis;
- `target_files`: path, `original_sha256`, `new_sha256`, created or not;
- `changes`: id, path, kind (`replace`, `insert_after`, `create`), line, reason, enclosing
  symbol;
- a unified diff;
- expected behaviour;
- potential regressions: the caller's, plus automatic ones (signature changes, files that
  import the changed code, no tests found);
- a verification plan;
- affected tests;
- a validation: syntax of every changed file and the static-finding delta (introduced and
  removed).

Edits need an exact anchor: `old_text` must occur once (or be chosen by `line_hint`); otherwise
`anchor_not_found` / `anchor_ambiguous`. Paths must be relative and inside the project. A patch
that introduces a syntax error is stored as `invalid`.

**Stale and concurrent changes.** `programming.validate_patch` re-reads every target: if any
sha256 differs from the recorded original, a target was deleted, or a file to be created now
exists, the patch is `stale` with the conflicts listed. Otherwise the edits are re-applied in
memory and must give the same content (`consistent`) and pass syntax → `valid`. Applying
re-validates first and passes the original sha256 to the workspace's atomic write, which
refuses (409) if the file changed in between. A user's concurrent change is never overwritten.

Statuses: `proposed`, `invalid`, `valid`, `stale`, `applied` (verification `unverified`),
`partially_applied` (only if a write fails mid-way; the record lists what was written).

## Verification (`programming.verification.v0`)

`programming.verify` reports eight checks, each with status, detail and limitation:

| check | V0 |
|---|---|
| `syntax` | done: every parsed file; `failed` lists the files |
| `static_analysis` | done: the rules above |
| `type_check` | **not_run**: the project's type checker is listed (e.g. `uv run mypy`, `pnpm typecheck`); annotation coverage is reported |
| `lint` | **not_run**: the project's linter is listed |
| `test_discovery` | done: test files and functions |
| `test_planning` | **not_run**: which tests to run for the changed files, and the command |
| `dependency_consistency` | done: imported vs declared vs locked |
| `patch_consistency` | done when a patch is given: its validation |

Overall: `issues_found`, `incomplete` (something could not be checked) or
`static_checks_passed`. There is no `verified` status: static checks cannot establish
correctness. Running the listed commands needs an isolated, explicitly authorized worker with
resource and network limits; it is deferred.

## Tools

| tool | capabilities | risk | side effect |
|---|---|---|---|
| `programming.inspect_project` | `fs.read` (directory), `programming.analysis` | R0 | compute |
| `programming.analyze_code` | same | R0 | compute |
| `programming.diagnose` | same | R0 | compute |
| `programming.propose_patch` | same | R0 | compute (stores a proposal; writes no project file) |
| `programming.validate_patch` | same | R0 | none |
| `programming.verify` | same | R0 | compute |
| `programming.apply_patch` | + `fs.write` on each target | R1 | local_write; **user only**, `confirm: true` |

All have strict input schemas (`extra="forbid"`), bounded outputs (lists capped, diff 20 KB in tool output, 200 KB in the record),
timeouts (120 s, apply 60 s) and the tool service's audit records. Stored project records are
bounded (6 MB of JSON; per-symbol call lists, then symbols, are dropped beyond that and the
record says so). The deliverable passed to agents carries `programming`: tool, record id,
status, confirmed hypotheses, the statement, `executed: false`, `reproduced: false`.

## Persistence (migration 0013)

`programming_record`: `id`, `kind` (project, analysis, diagnosis, patch, verification), `name`,
`status`, `root`, `snapshot_digest`, `execution_id`, `actor`, `research_id` (FK, `ON DELETE SET
NULL`), `parent_id` (a patch's diagnosis, a verification's patch), `record` (JSON), timestamps.
The down migration drops it.

## API (`/api/v1/programming`, token required)

| route | action |
|---|---|
| `GET /capabilities` | languages, parse levels, `executes_code: false` |
| `POST /interpret` | English/Arabic text → proposed tool calls; runs nothing |
| `POST /projects`, `/analyses`, `/diagnoses`, `/patches`, `/verifications` | submit the tool (Guardian decides) |
| `POST /patches/{id}/validate` | `programming.validate_patch` |
| `POST /patches/{id}/apply` | body `{"confirm": true}`; `programming.apply_patch` as the owner |
| `GET /records`, `/records/{id}`, `/records/{id}/report?format=markdown\|text` | read |
| `POST /records/{id}/memory`, `GET /records/{id}/memory` | memory references (below) |

Actions are refused with 403 when tools are disabled in the profile.

## Agents, memory, research

**Programming Agent 0.2.0** is offered the six analysis tools (not `apply_patch`). Rule-based
EN/AR reading of the objective proposes: a traceback or error line → `diagnose`; a defect
report → `diagnose` with the description; structure/architecture words → `inspect_project`;
quality words → `analyze_code`; verification words → `verify` (at most three). The Coordinator
submits each proposal to the tool service, where Guardian decides; nothing runs automatically
beyond that and no plan is executed. Delivered results become `computed` findings stating
"static only, not executed or reproduced; verification: static_only", with the record id. The
agent's implementation plan and test proposals remain recommendations.

- **Verification agent** flags every finding that relies on a programming analysis
  (`needs_review`): a diagnosis or patch must be confirmed by running the project's tests.
- **Planning and engineering** relay computed findings verbatim (same epistemic label and ids).
- **Strategy `programming_with_support`**: research, science, mathematics and data analysis
  feed programming when selected together.
- **Coordinator** report lists `programming_records` with `executed: false`, `reproduced: false`.

**Memory** (existing Memory Engine; user action only): `POST /records/{id}/memory` with a
project id stores

- one `completed_work` **system record** referencing the record (ids in provenance; "Static
  analysis only; no code was executed"), active and retrievable in that project only;
- up to five findings as **candidates** (`inference`, "Unverified …"): important modules,
  refactoring needs, suspected or statically confirmed defects, an applied (unverified)
  patch; they stay candidates until the user confirms them;
- optional **notes** (`architecture_decision`, `design_preference`): the user's own statements,
  stored user-confirmed with their own subject.

The strictest privacy of the project and the linked research applies. Referencing twice is
idempotent; deleted or rejected memories are not re-learned.

**Research**: tools accept `research_id`. A research project lists its programming records,
and its report has a "Programming analyses" section and a limitation. These records are never
evidence, findings or hypotheses.

## Measurements (CI container, not the reference device)

Inspecting this repository (484 files, 9.8 MB of text) end to end: 3.3–3.5 s; peak traced
memory of the model build 31 MB; process max RSS 158 MB (45 MB before); stored record 2.2 MB.
One analysis runs at a time. Details in
[verification/day16-programming.md](verification/day16-programming.md). Not measured on the
reference Chromebook.

## Limitations (V0)

- Nothing is executed: no tests, type checkers, linters, builds or reproductions.
- TypeScript/JavaScript are lexed, not type-checked; types, generics and overloads are not
  understood. Python analysis is syntactic plus scope rules, not type inference.
- Dynamic imports, reflection, plugins, monkey-patching and runtime configuration are not
  followed; flows are static.
- Other languages are textually inspected only.
- Diagnosis covers common Python/JS/TS error kinds with rules; anything else gets generic,
  lower-scored hypotheses.
- Mechanical corrections are offered only when exact; other fixes need explicit edits.
- Secret detection is pattern-based and can miss secrets or flag benign values.
- No Git integration, code generation or automatic repair.

## Running tests and git (workflow)

Running the project's tests, git operations and the approved patch -> tests -> commit -> rollback
workflow are described in [programming-workflow.md](programming-workflow.md). The static tools
above still execute nothing; the workflow tools run processes only after the owner approves
each call.
