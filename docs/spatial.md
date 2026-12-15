# Spatial intelligence and AR foundations (WP-SPATIAL)

Catalogue entries: `spatial.geo.calibration`, `spatial.geo.depth`, `spatial.geo.metric`
(and the anchor part of `spatial.geo.tracking`).

This package turns checkerboard corner coordinates into a calibrated camera, a target pose,
metric measurements on that target's plane, geometric depth estimates and persisted AR anchors
that can be drawn back onto a view. Everything is pure Python on the server (no numpy) and plain
TypeScript in the browser.

## Privacy

* Nothing here starts a camera. The browser workspace enables "Capture view" only while the
  camera the user started in the Perception workspace (behind its consent dialog) is live, and it
  copies one still into a canvas in the page.
* Corner detection runs on that still in the browser. Only corner coordinates and clicked pixel
  coordinates are sent to the gateway. No route accepts an image; the anchor table has no image
  column.
* There is no face detection, face recognition or identity tracking anywhere in this package.

## What works

| Part | Module | Method |
| --- | --- | --- |
| Linear algebra | `vector.spatial.linalg` | Cyclic Jacobi eigen-decomposition (used for SVD null vectors and polar decomposition), Gaussian elimination, Rodrigues rotations |
| Calibration | `vector.spatial.calibration` | Zhang (2000): normalised-DLT homographies, closed-form intrinsics with zero skew, extrinsics from `K^-1 H`, linear radial distortion (k1, k2), Levenberg–Marquardt over every parameter. It reports the reprojection RMS, the RMS per view and one-sigma values from `s^2 (J^T J)^-1` |
| Planar pose (PnP) | `vector.spatial.pose` | Undistortion, then a homography to normalised coordinates, `[r1 r2 t]` and an LM refinement. It reports a 6x6 pose covariance |
| Metric measurement | `vector.spatial.measure` | Each pixel's ray is intersected with the target plane. Distances come with first-order uncertainty from pixel noise and the pose covariance |
| Depth (geometric) | `vector.spatial.depth` | `Z = f S / s` for an object of known size, and a ray/ground-plane intersection from camera height and pitch. Both are estimates with their assumptions stated |
| AR anchors | `vector.spatial.anchors` | Points and planes in a target frame (`target:<name>`), stored in the `spatial_anchor` table. Projection into a view gives pixels, depth, in-front/in-image flags and plane polygons |
| Tools | `vector.tools.spatial` | `spatial.calibrate`, `spatial.pose`, `spatial.measure`, `spatial.depth`, `spatial.anchor_project` and `spatial.anchor_list` are R0 (`spatial.compute`). `spatial.anchor_create` is R1 (`spatial.anchor_write`, local DB write) |
| REST | `vector.api.spatial` | `/api/v1/spatial/{capabilities,calibrate,pose,measure,depth,anchors,anchors/project}`. Anchor deletion is an audited owner action |
| Browser | `frontend/src/spatial/` | `corners.ts` does ChESS X-corner response, NMS, gradient sub-pixel refinement and grid ordering through hull, outer quad and homography matching. `api.ts` is the client. `SpatialWorkspace.tsx` captures, detects, offers a manual click fallback, then calibrates, measures and places and shows anchors |

Spatial levels follow `vector.perception.spatial`. A measurement is `metric_3d` only when the
camera is calibrated and the plane pose comes from a target of known size. Depth estimates are
`relative_3d` unless the camera is calibrated *and* the size or mounting was measured.

## How to use it

1. Print a checkerboard and measure its square size. `cols` × `rows` counts **inner** corners
   (a board of 10×7 squares has 9×6). Start the camera in the Perception workspace.
2. In the Perception workspace, open **Calibration** (the header button; the panel loads on
   demand and is in English and Arabic), set the board, press **Capture view** and check the overlay (red
   marks the first corner). Press **Keep view**. Repeat for 3–15 views with clearly different
   tilts, which the closed form needs. If detection fails, use **Click corners by hand**: click
   row by row, starting top-left.
3. Press **Calibrate**. Calibration is good when the RMS is under about 0.5 px and the per-view
   RMS values are similar.
4. With the board lying on a surface, capture a still and press **Measure**, then click two
   points on that surface. The result is distance ± 1σ.
5. Use **Place anchor at next click** and **Show anchors** to store anchors and draw them on
   later stills of the same board.

API example (corner coordinates have pixel centres at integers, OpenCV convention):

```http
POST /api/v1/spatial/calibrate
{"board": {"cols": 9, "rows": 6, "square_m": 0.025}, "width": 640, "height": 480,
 "views": [[[u, v], ... 54 corners row by row ...], ...]}
```

## Verification

* `backend/tests/test_spatial.py` has 19 tests. They synthesise views from a known camera
  (fx 820, fy 805, cx 330, cy 245, k1 −0.21, k2 0.09; six poses) with seeded Gaussian noise:
  * Noise-free calibration is exact (fx within 1e-3 px; k1 within 1e-5).
  * At 0.2 and 0.5 px noise, focal length is within 2.5 % and inside 4σ of the reported σ.
  * The RMS matches the theoretical `sqrt(2) σ sqrt((2N−p)/2N)` to within 15 %.
  * PnP rotation error is below 0.5° and translation error below 3 mm.
  * Over 12 noise draws, a 0.15 m segment has an RMS error below 2 mm, and the reported σ is the
    right magnitude.
  * Depth from size matches the analytic value and its σ. Ground-plane depth reproduces a
    projected ground point exactly and refuses pixels at or above the horizon.
  * The anchor store round-trips, and projection is checked against direct projection.
  * The tool pipeline runs calibrate → measure → anchor create → project → list.
  * A REST test runs once the router is wired in. It passed in a temporary local integration.
* `frontend/src/test/spatial.test.ts` has 6 tests. They render synthetic checkerboards with 4×4
  anti-aliasing through known homographies: fronto-parallel; perspective plus rotation plus noise;
  upside down. The detected corners are within 0.25–0.4 px of the analytic corners, the labelling
  is proper (never mirrored), the first corner is the outer corner nearest the image top-left, a
  wrong board size is reported as failure, and shuffled grid ordering is exact.

## Limits (honest)

* No real camera images were part of these tests. The detector has only been tested on
  synthetic boards, and real glare, blur or a partly visible board will make it fail. When it
  fails it says so and the manual clicking path is the fallback. It needs the whole board in
  view and only a few distractor X-junctions.
* The distortion model is two radial terms only: no tangential terms, no skew, no fisheye.
* Measurement uncertainty includes pixel noise and pose. It does not include the uncertainty of
  the intrinsics, which the calibration reports separately.
* Depth is geometric. There is no learned monocular depth model, and the
  `spatial.geo.depth` "estimation" is limited to known-size and ground-plane geometry with their
  assumptions (fronto-parallel object; flat level ground and zero roll).
* There is no tracking: anchors live in a calibration target's frame, and a view's pose comes
  from seeing that target. No WebXR, SLAM or visual-inertial odometry is involved. No anchor is
  `world_tracked`.
* The tool category is `perception` because `ToolCategory` has no `spatial` value. A later
  change may add one.
