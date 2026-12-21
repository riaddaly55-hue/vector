# Directive #4 report — capabilities 1 + 7, 2 and 3

```
DIRECTIVE: #4 — engineering capability build (with the OWNER CORRECTION: capabilities only)
BRANCH / HEAD: claude/clever-fermi-cvtjzg @ 5c86799 (+ this report)   CI: not run (manual
  workflow_dispatch; local gates below)
```

## DONE

| Capability | Tool (Guardian) | Engines | Evidence |
|---|---|---|---|
| 1 Parametric CAD + assemblies | `forge.cad_part`, `forge.cad_assembly` (R0) | CadQuery 2.8.0 / OpenCascade 7.9.3.1 in the sandboxed forge worker | [d4-cad-materials.md](d4-cad-materials.md). Closed-form volumes and inertias match to 1e-6 to 1e-9. Assembly centroid matches OpenCascade to 1e-6. Interference is checked at every joint-limit combination, with negative controls. |
| 7 Materials database | `forge.materials` (R0) | in-repo data; every value cites a datasheet and is labelled *typical* | same document. Ashby light-stiff-beam ordering checked. |
| 2 3D FEA | `forge.fea` 0.3.0 (R0) | gmsh 5.0.0 tet10 + CalculiX, sandboxed, with time and memory limits | [d4-fea.md](d4-fea.md). Cantilever −0.78 % vs Timoshenko. Plate-with-hole Kt +0.79 %. Modal f₁ −0.26 % vs Euler–Bernoulli. Lamé thick tube passes. **NAFEMS LE1 σyy(D) 92.65 MPa vs 92.7 (−0.05 %)**. |
| 3 Structural optimization | `forge.optimize` 0.1.0 (R0) | NumPy/SciPy in the same worker; FEA sizing repeats real gmsh + CalculiX runs | [d4-opt.md](d4-opt.md). Three-bar truss 0.000 % vs closed form. Ten-bar 5060.85 lb and stress-only 1593.18 lb vs the published values (Haftka & Gürdal), with areas within 0.006. Tie-bar topology −0.20 % vs bar theory. Cantilever height for a 1 mm deflection −0.15 % vs Timoshenko (4 FEA runs). |

All four capabilities are reachable four ways:
- **Chat:** the rule recogniser, no model needed.
- **Planner:** the plan tool list and result-shape hints.
- **REST:** `/api/v1/forge/*`.
- **HUD:** each has its own view: 3D CAD/assembly viewer, FEA colour field with a deformation slider, optimization density map or truss drawing.

Each also has a Preview card in try-it mode. The demos are generic textbook cases only; there are no project presets, and a test asserts that "optimize the exoskeleton frame" is not recognised.

## ACCEPTANCE CRITERIA (per capability)

| Criterion | 1 + 7 | 2 | 3 |
|---|---|---|---|
| Real engine, independent references | met | met | met |
| Visible in the HUD, usable from chat, works in try mode | met | met | met: live at `5c86799`, 5/5 Preview buttons verified (three-bar 3.1 s, ten-bar 3.5 s, MBB 6.5 s, tie bar 3.7 s, sizing 13.4 s); chat tie bar verified; 0 browser errors |
| Guardian risk class, solver sandboxed and timed out | met (R0) | met (R0; 2× memory reserved for solvers) | met (R0; time budgets return a labelled failure instead of a worker kill) |
| Independent reviewer | approve with fixes, fixed (`b13b799`) | approve with fixes, fixed (`425f4a6`) | **REJECT with 5 blockers**, all fixed (`5c86799`); not re-reviewed after the fixes |
| Security auditor | done, fixed | low, fixed | low, fixed |

What the cap 3 review caught (all fixed in `5c86799`, see d4-opt.md):
1. The chat tie-bar arguments were never verified (+4.4 %).
2. The tie-bar reference rounded the bar height.
3. A degenerate topology could come back `verified`. There is now a `load_path` check.
4. Low volume fractions crashed with ZeroDivisionError.
5. The sensitivity check tested only the SIMP identity. It now checks the real chain through the filter and projection.

## EVALUATION — gates at `5c86799`

- Backend full suite: **1861 passed, 11 skipped, 0 failed** (562 s).
- Backend lint and types:
  - ruff and format: clean;
  - mypy: 419 files, clean;
  - lint-imports: 28 contracts kept.
- Frontend: typecheck OK; vitest **292 passed**; build OK.
- Secret scan: 1043 files, 0 findings.

## FAILED / NOT DONE

- The cap 3 fixes have not had a second independent review yet.
- The ten-bar source page (CoFE/NASTRAN) was read in this session through a search result. The reviewer could not fetch it (proxy 403).
- Honest limits:
  - topology is 2D only;
  - trusses have no buckling constraint;
  - FEA sizing changes one dimension of the cantilever template;
  - KKT certifies a local optimum only.
- Open items carried forward:
  - an independent reference for assembly inertia;
  - material source re-checks;
  - STEP import;
  - a loft/sweep MeshAdapt timing test.
- Directive #2 acceptance closes through the scheduled task on 2026-12-22 08:25 UTC.

## WHAT TO TRY IN THE HUD

Also in [preview.md](../preview.md#try-these), rows 28–39.

1. Type `Design a small robot arm`. A three-joint arm in the 3D viewer: drag to rotate, with a parts table, mass and joint ranges.
2. Type `Run an FEA of a cantilever beam`, then switch **Displacement** and move the scale slider. The tip deflection is about 0.978 mm vs Timoshenko 0.983 mm.
3. Preview → **3D FEA** → **NAFEMS LE1 benchmark**. σyy at point D is 92.65 MPa vs the NAFEMS benchmark value of 92.7 MPa.
4. Type `Topology optimization of a tie bar` (or `تحسين طوبولوجي لعارضة كابولية`). A gold-on-black density map: a straight bar with compliance 6.653 vs bar theory 6.667, and the checks include load path and gradient.
5. Preview → **Structural optimization** → **Ten-bar truss**. 5060.85 lb vs the published 5060.85 lb. Bar widths follow the member areas and colours follow the stress ratio.
6. Type `Size the cantilever height for a deflection limit`. Four real FEA runs in about 13 s give a height of 19.86 mm vs the Timoshenko closed form of 19.89 mm, labelled "meets the limit".

## EARTH TWIN PROGRESS

- **Built:** E1 globe, E2 first open-data layers, E3 energy balance and station trends, E4 first hindcast, and E5 tool path. Details are in [earth-twin.md](../earth-twin.md).
- **Round 2 (merged, reviewed, fixes in `425f4a6`):**
  - Gutenberg–Richter b-value tool `earth.gutenberg_richter` (R0);
  - monthly completeness for station trends;
  - matched-day anomaly.
- **Verified live through the product's own restricted client:** terrain and GHCN-Daily (3 live tests passed).
- **Not verified live, because this network's proxy refuses the hosts:** USGS earthquakes and Open-Meteo ERA5. Their parsers are tested on fixtures in the documented formats, and a synthetic b-value input is labelled FIXTURE.

## DECISIONS NEEDED FROM THE OWNER

1. Optionally, allow `earthquake.usgs.gov` and `archive-api.open-meteo.com` in this environment's network policy, so the two Earth layers can be verified live. Without that, they stay fixture-tested only.

## NEXT

1. Capability 5, the human body model: generic anthropometry and ranges of motion from published tables.
2. Then 6 multibody (MuJoCo) → 10 control → 8 electronics, in the order in directive-4.md.
3. A second independent review of the cap 3 fixes at the next milestone review.
