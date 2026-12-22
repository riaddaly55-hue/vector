import { describe, expect, it } from "vitest";
import { boundaryLoops, faceInfo, faceRegion, nearestEdge } from "./brep";

/** A 10 x 20 mm rectangle (2 triangles, shared vertices) and, split from it, a second face. */
function twoFaces() {
  // face A: z = 0 rectangle; face B: a separate square standing at x = 10 (own vertices)
  const pos = [0, 0, 0, 10, 0, 0, 10, 20, 0, 0, 20, 0, /* B */ 10, 0, 0, 10, 0, 5, 10, 20, 5, 10, 20, 0];
  const index = [0, 1, 2, 0, 2, 3, 4, 6, 5, 4, 7, 6];
  return { pos, index };
}

/** A regular n-gon disc (fan) of radius r: a planar face with a circular boundary. */
function disc(n: number, r: number) {
  const pos = [0, 0, 0];
  for (let i = 0; i < n; i++) pos.push(r * Math.cos((2 * Math.PI * i) / n), r * Math.sin((2 * Math.PI * i) / n), 0);
  const index: number[] = [];
  for (let i = 0; i < n; i++) index.push(0, 1 + i, 1 + ((i + 1) % n));
  return { pos, index };
}

describe("B-rep selection on forge meshes", () => {
  it("a face is the triangles reachable through shared vertices, not its neighbours", () => {
    const { index } = twoFaces();
    expect(faceRegion(index, 0)).toEqual([0, 1]);
    expect(faceRegion(index, 3)).toEqual([2, 3]);
    expect(faceRegion(index, 9)).toEqual([]);
  });

  it("measures area, centroid and the normal of a planar face", () => {
    const { pos, index } = twoFaces();
    const a = faceInfo(pos, index, [0, 1]);
    expect(a.area_mm2).toBeCloseTo(200, 6);
    expect(a.centroid[0]).toBeCloseTo(5, 6);
    expect(a.centroid[1]).toBeCloseTo(10, 6);
    expect(a.kind).toBe("planar");
    expect(a.normal![2]).toBeCloseTo(1, 6);
    const b = faceInfo(pos, index, [2, 3]);
    expect(b.area_mm2).toBeCloseTo(100, 6);
    expect(Math.abs(b.normal![0])).toBeCloseTo(1, 6);
  });

  it("a bent strip is curved (no single normal)", () => {
    const pos = [0, 0, 0, 10, 0, 0, 10, 10, 0, 0, 10, 0, 10, 10, 10, 0, 10, 10];
    const index = [0, 1, 2, 0, 2, 3, 3, 2, 4, 3, 4, 5];
    expect(faceInfo(pos, index, faceRegion(index, 0)).kind).toBe("curved");
  });

  it("finds the boundary loop and fits a circle to a hole-like edge", () => {
    const { pos, index } = disc(64, 3.3);
    const loops = boundaryLoops(index, faceRegion(index, 0));
    expect(loops).toHaveLength(1);
    const e = nearestEdge(pos, index, faceRegion(index, 0), [3.3, 0.1, 0])!;
    expect(e.closed).toBe(true);
    expect(e.circle!.diameter_mm).toBeCloseTo(6.6, 1);
    expect(e.length_mm).toBeCloseTo(Math.PI * 6.6, 0);
  });

  it("a rectangle's boundary is closed but not a circle", () => {
    const { pos, index } = twoFaces();
    const e = nearestEdge(pos, index, [0, 1], [5, -1, 0])!;
    expect(e.closed).toBe(true);
    expect(e.circle).toBeNull();
    expect(e.length_mm).toBeCloseTo(60, 6);
  });
});

describe("all faces and re-finding a face", () => {
  it("labels every face in one pass and finds a moved face by normal", async () => {
    const { faceRegions, faceInfo, matchFace } = await import("./brep");
    // two separate unit squares (split vertices): z=0 facing up, and x=5 facing +X
    const pos = [0, 0, 0, 1, 0, 0, 1, 1, 0, 0, 1, 0, 5, 0, 0, 5, 1, 0, 5, 1, 1, 5, 0, 1];
    const index = [0, 1, 2, 0, 2, 3, 4, 5, 6, 4, 6, 7];
    const regions = faceRegions(index);
    expect(regions).toEqual([[0, 1], [2, 3]]);
    const faces = regions.map((r) => faceInfo(pos, index, r));
    expect(matchFace(faces, [0, 0, 1], [0.4, 0.6, 0])).toBe(0);
    expect(matchFace(faces, [0, 0, 1], [9, 9, 9])).toBe(0); // only one face with that normal
    expect(Math.abs(matchFace(faces, [1, 0, 0], [5, 0, 0]))).toBe(1);
    expect(matchFace(faces, [0, 1, 0], [0, 0, 0])).toBe(-1);
  });
});
