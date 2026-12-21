# Directive #4 — capabilities 1 (parametric CAD + assemblies) and 7 (materials database)

Status, 2026-12-21: implemented, reviewed and fixed as below. Commits: 14ff00b, 3717818, 5cd0425,
d7c7dea, and the follow-up commit that adds this document. Independent-reviewer and
security-auditor passes are recorded at the end once they have run.

## Engines

- CadQuery 2.8.0 on OpenCascade 7.9.3.1 (OCP): exact B-rep solids, mass properties, STEP / STL /
  3MF export, boolean interference.
- The materials database is in-repo data. Every value names its datasheet source
  (`materials.SOURCES`), and all values are labelled *typical*.

CAD runs only in the forge worker: `python -I -m vector.forge.worker`, started by the scientific
`WorkerExecutor`. The worker tries to enter an empty network namespace (`unshare`), which worked in
this container, and falls back to the audit hook where the kernel refuses; each result's
`isolation` report says which applied. It has rlimits and runs under an audit hook.
Writes are allowed only inside its own job directory. Processes can start only for allowlisted
solvers through `run_solver`. Specs are data only: code-like selectors and unknown operations are
refused (`test_specs_reject_code_like_selectors_and_bad_trees`, `test_unknown_operation_is_refused`,
`test_worker_isolation_probe`).

## Independent references (backend tests, `tests/test_forge.py`)

| Check | Reference | Tolerance |
|---|---|---|
| Box 40×20×10 mm volume and Ixx | closed form abc, m(b²+c²)/12 | 1e-9 / 1e-6 |
| Cylinder r10 h50 volume and Izz | πr²h, mr²/2 | 1e-6 / 1e-5 |
| 120×80×6 plate, 4 × Ø8 holes, R5 corner fillets | 57600 − 4·π·16·6 − 4·(25 − 25π/4)·6 | 1e-9 |
| Shell + polar pattern of cuts | 40·40·30 − 36·36·28 − 4·π·9·2 | 1e-6 |
| Ashby light stiff beam | textbook order CFRP > Al 6061 > steel; index √68.9/2700 | exact |
| Two-bar linkage | no overlap between any pair of parts at the requested poses; bar_b's range sampled at least every 30° | — |
| Robot arm (3 revolute joints) | no overlap at the requested poses and at all 8 combinations of joint limits; each joint's range sampled at least every 30°, one joint at a time | — |
| Pin r6 in an 8 mm bore | overlap **is** detected with bar_b and with its own parent bar_a (negative control) | — |
| Coplanar bars (bar_b moved onto bar_a's plane) | parent–child overlap detected; not verified (negative control) | — |
| Assembly placement | volume centroid from our joint transforms equals OpenCascade's for the placed compound | 1e-6 relative |

What the interference result does **not** prove: motion between sampled poses is not checked,
and joint combinations other than the limit corners are not checked.

The frontend uses the same joint formula as the engine:
`T(child) = T(parent)·Tr(origin)·M(q)·R_align·Tr(child_offset)`.
`src/test/forge.test.ts` checks it against two fixtures written by `backend/tests/forge_fixtures.py`
from the engine's `placements()` and `joint_records()`: the robot arm, and a generic slider-and-link
mechanism in centimetres with a prismatic joint, an aligned non-default child axis, a child
offset and a negative-axis revolute joint. Placements agree to 1e-9 at the default pose and at
a moved pose. A backend test fails when the fixtures no longer match the engine.

## Tools, Guardian and API

The tools are `forge.materials`, `forge.cad_part` and `forge.cad_assembly`, all at risk R0 under
capability `forge.compute`. `forge.save_artifact` is R1: a local write that never overwrites and
accepts only whitelisted suffixes that match the artifact.

The REST endpoints are under `/api/v1/forge/*` and require authentication. Artifact names are
validated. Downloads are served with `nosniff` and a sandbox CSP, and only JSON, CSV, MD and SVG
are shown inline.

In the Core, requests are picked up by rules: "design a … robot arm", "two-bar linkage" and
"material properties of X", in English or Arabic. A request for an exoskeleton or similar project
gets no forge template (owner correction).

## Gate results (d7c7dea + follow-up)

- Backend: ruff and format clean, mypy clean on 401 files, lint-imports 28 contracts kept.
  `test_forge` + `test_forge_api` + the capability, API and CAD suites: 308 passed (1 failure,
  the roadmap count, was fixed in the same commit). `test_kernel`: 27 passed.
  `test_forge_api`: 7 passed after the materials summary change.
- Frontend: typecheck OK; vitest 19 files, 268 tests passed; build OK.
- Secret scan: 0 findings.

## Live in try-it mode (simulated codespace, d7c7dea)

- Preview → *Parametric CAD and assemblies* → **Build a three-joint robot arm**: the viewer
  appeared after 4.1 s with `verified · robot_arm · mass 3.929 kg · 5 parts · 18 checks`, and
  7/7 sampled poses were clear for each joint. Moving the forearm slider from 60° to 90° visibly
  moved the forearm and flange. There were no page errors.
- Chat `Design a small robot arm`: an engine result selected by rules, no model;
  `forge.cad_assembly: verified; mass 3.929 kg, volume 805451 mm³; files: robot_arm.step`;
  **View assembly in 3D** opens the viewer.
- Chat `Design a two-bar linkage`: the viewer with one slider (bar_b) and parts bar_a and bar_b
  (al6061-t6) plus a pin (steel-4340), total 0.1394 kg.
- Chat `What are the material properties of Ti-6Al-4V?`: a lookup selected by rules, citing the
  ASM / MatWeb source. The reply listed only the source, so the summary now lists the main
  typical values. The new summary has not been re-run live yet; it is covered by a test.

## Reviews (2026-12-21)

- **Independent reviewer: pass with fixes.**
  - Blocker: parent–child pairs were never compared, so overlapping bars could pass as
    "verified". Fixed: every pair is compared, and the coplanar-bars test now fails as it should.
  - Blocker: the interference wording overstated what was checked. Fixed: this document, the
    HUD label ("this joint only") and the result's `method` field now state what is checked.
  - Also fixed:
    - the old `assembly_volume` check could never fail and is replaced by `assembly_centroid`;
    - check poses outside a joint's limits are now refused;
    - the fixtures can be regenerated, with prismatic and aligned joints covered;
    - catalog text;
    - HUD slider step, WebGL context release, slider moves made while loading, no viewer for
      failed results, and a message for parts too detailed to draw;
    - 4130 normalized yield set to 435 MPa;
    - Ashby cost units.
  - Open: some source attributions in the materials data still need re-checking against the
    named sources (Cordura and nylon fibre, cyanoacrylate lap shear, Nitinol); assembly inertia
    has no independent reference test yet.
- **Security auditor: low to medium risk; nothing blocks.**
  - Fixed: the artifact store now enforces its total size by removing the oldest jobs; hard and
    symbolic links are refused, and files are copied in chunks; tools offer only the quick and
    standard profiles, so the heavy profile is not reachable without approval; `try.sh` installs
    system packages only in a codespace or dev container (or on opt-in), and prints the list.
  - Open: artifacts are still copied inside the server's event loop. Recorded licences: gmsh is
    GPL-2.0+; OpenCascade and casadi are LGPL. That is fine for personal use and must be reviewed
    before any distribution.

## Not done yet

- A STEP import tool (`forge.cad_import_step`). It needs input files copied into the job
  directory.
- Live chat runs of free-form part specs through the Gemini planner (`forge.cad_part`).
  Recogniser and template paths are verified; the planner path is covered only by the
  result-shape examples.
