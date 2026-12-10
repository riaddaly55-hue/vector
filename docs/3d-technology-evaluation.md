# 3D and rendering technology evaluation

**Status:** Under Review. Evaluated on 2026-12-09. **No package was installed or upgraded.** Nothing in this
evaluation justifies a new dependency yet (the directive: "Install only justified, pinned packages, and only
after the audit").

## 1. What has to be rendered

| Need | Source of truth | What it requires from the stack |
|---|---|---|
| The Orb, in every state and workspace | `docs/orb-identity-and-motion-spec.md` | One textured quad, a fragment shader (polar flow-map warp, gain, burst blur), sRGB texture and mipmaps, 30–60 fps on a Celeron, and a static fallback. **No 3D scene, lights, camera or geometry.** |
| The home screen around it | `docs/immersive-interface-spec.md` | DOM text (clock and date) plus one SVG accent line on black |
| 16 workspaces | Same | DOM, SVG and canvas charts. 3D only for engineering, geometry, simulation and explanations. |
| Future 3D (geometry/CAD preview, simulations, Explain3D, Earth twin) | Registry: `explain.interactive3d`, `geometry.engine`, `simulation.earth_twin` | A real scene graph, loaders, picking and orbit controls, lazy-loaded per workspace |

## 2. Current renderer (audit)

- **Package.** `three@^0.170.0`, resolved to 0.170.0 in the lockfile. It is used imperatively (no React wrapper), with custom GLSL.
- **Files.** It is imported only by `frontend/src/components/core/*` (`coreRenderer.ts`, `orb.ts`, `silk.ts`, `folds.ts`, `motifs.ts`, `environment.ts`, `stageCamera.ts`) and the dev page `src/dev/coreLab.ts`.
- **Bundle.** The lazy `coreRenderer` chunk is 513.47 kB (131.77 kB gzip). The main bundle is 287.75 kB (89.80 kB gzip).
- **What it draws.** A full-stage scene: a procedural cyan silk orb, a pedestal, a reflective floor, beams and haze, and per-state motifs and colours.
- **Quality tiers.** static, low, balanced, ultra. Frame cap 30 fps except ultra; maximum pixel ratio 2, 1.25 or 0.85 by tier.
- **Conflict.** All of this conflicts with the new identity rules (spec §4) and is replaced.
- **Update (Phase C Day 1).** It has been replaced.
  - The official Orb is a raw WebGL2 quad, with WebGL1 and `<img>` fallbacks, in `frontend/src/orb/`.
  - `components/core/*` and `src/dev/coreLab.ts` are deleted.
  - No build chunk contains three.js: the main bundle is 298.42 kB (94.69 kB gzip), and there is no lazy renderer chunk.
  - `three` stays in `package.json` for the future 3D workspaces (§4.2), with nothing importing it.

## 3. Candidates

npm metadata was read on 2026-12-09. Sizes are npm unpacked sizes, not bundle sizes.

| Technology | Version / licence | React 18 compatible | Fit for the Orb | Fit for future 3D | Verdict |
|---|---|---|---|---|---|
| **Raw WebGL2 + GLSL ES 3.00** | Browser built-in | n/a | **Exact fit:** one program, one texture, one quad. Expected about 5–10 kB of code. | No | **Recommended for the Orb** |
| **three.js** | 0.170.0 installed; 0.187.0 latest; MIT | Yes (imperative) | Works, but ships about 130 kB gzip of renderer for a single quad | **Yes** | **Keep for 3D workspaces only**, lazy-loaded |
| @react-three/fiber | 9.8.2 needs React 19; 8.18.0 is the React 18 line; MIT | v8 only | No benefit for one quad | Ergonomic | Rejected: v9 forces a React 19 migration, and v8 is the older line. The imperative pattern already works. |
| @react-three/drei | 10.7.9 (fiber 9) / 9.122.0 (fiber 8); MIT | With fiber | No | Helpers | Rejected with fiber |
| postprocessing (pmndrs) | 6.39.6; Zlib; peer three ≥ 0.168 < 0.188 | Yes | Not needed: the glow is in the art | Bloom, SMAA if a 3D workspace needs them | Deferred; compatible with three 0.170 if ever justified |
| @react-three/postprocessing | 3.2.2 / 2.19.1 | With fiber | No | — | Rejected with fiber |
| GSAP | 3.15.1; "standard no-charge" licence, not OSI | Yes | No: shader time drives the Orb | UI tweens | Rejected: licence and redundancy. CSS transitions and the Web Animations API cover the UI. |
| WebGPU (three `WebGPURenderer`) | Browser and driver dependent | — | Unnecessary | Possibly for heavy simulation | Deferred. WebGL2 is universal on ChromeOS; WebGPU on the reference Celeron's GPU is unverified. |
| OGL | 1.0.11; Unlicense | Yes | Fine, but adds a dependency for about 100 lines of WebGL | Limited | Rejected: no gain over raw WebGL2 |
| Babylon.js (`@babylonjs/core`) | about 75 MB unpacked; Apache-2.0 | Yes | Oversized | Yes | Rejected: size, and it duplicates three |
| PlayCanvas | about 66.5 MB unpacked; MIT | Yes | Oversized | Yes | Rejected |
| PixiJS | about 80 MB unpacked; MIT | Yes | 2D sprite and filter engine; workable but heavy | No | Rejected |
| Video or Lottie for the Orb | — | — | **Forbidden or unfit.** The motion clip must not be played as a substitute, and Lottie cannot warp raster art. | — | Rejected |
| Rive (mesh deformation) | Proprietary editor | — | Possible, but authored by hand, not measured | — | Rejected: not reproducible from the measurements |

## 4. Recommendation

1. **The Orb uses raw WebGL2 and GLSL**, with no library. A small module (`frontend/src/orb/`) owns:
   - the texture upload and mipmaps;
   - the flow-map shader from spec §6;
   - the state-parameter table;
   - the frame loop, with a tier cap and `prefers-reduced-motion`.

   The fallback chain is WebGL2 → WebGL1 (the same shader in GLSL ES 1.00) → a static `<img>` of the art. Every
   step shows the **same Orb** (I-1).

   Why: the home screen is what the Celeron renders all day. Removing the 513 kB three.js chunk from the home
   screen saves its download, parse and shader compilation. The gain on the Celeron is **expected, not
   measured**; gate P-1 measures it.
2. **three.js stays in the codebase for 3D workspaces**, lazy-loaded only when one opens. Upgrade it once, when
   the first 3D workspace is built, to the then-current release, **pinned exactly** (no caret). Re-run the
   frontend gates and the geometry previews when doing so.
3. **No React wrapper (R3F), no GSAP, no post-processing library** for now. Each would need a new
   justification and a compatibility check before it is installed.
4. **WebGPU is deferred** until a workspace needs compute (simulation fields) and WebGPU is verified on the
   reference Chromebook.

## 5. Compatibility checks (done on 2026-12-09)

| Check | Result |
|---|---|
| `pnpm typecheck` / `pnpm test` / `pnpm build` on the current tree | Pass: 65 vitest tests; build OK |
| three 0.170 ↔ postprocessing 6.39.6 peer range | Compatible (≥ 0.168 < 0.188), if it is ever needed |
| React 18.3.1 ↔ @react-three/fiber 9 | **Incompatible** (requires React 19) |
| WebGL2 in headless Chromium (Playwright, used by the QA scripts) | Available: the current renderer's QA captures already use it |
| WebGL2 / WebGPU on the reference Chromebook | **Not verified.** No hardware access; gate P-1. |
