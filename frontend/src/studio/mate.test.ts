import * as THREE from "three";
import { describe, expect, it } from "vitest";
import { mateMatrix } from "./StudioWorkspace";

const apply = (m: THREE.Matrix4, p: number[]) => new THREE.Vector3(...p).applyMatrix4(m).toArray().map((x) => Math.round(x * 1e6) / 1e6);

describe("mating a library part flush to a face", () => {
  // a 20 x 10 x 6 mm part whose box spans z 0..6 around x, y centre (5, 0)
  const min = [-5, -5, 0], max = [15, 5, 6];
  it("on an upward face the part's bottom centre lands on the point", () => {
    const m = mateMatrix(min, max, [100, 50, 8], [0, 0, 1]);
    expect(apply(m, [5, 0, 0])).toEqual([100, 50, 8]);
    expect(apply(m, [5, 0, 6])).toEqual([100, 50, 14]);
  });
  it("on a side face (+X) the part's +Z points along the face normal", () => {
    const m = mateMatrix(min, max, [62, 0, 40], [1, 0, 0]);
    expect(apply(m, [5, 0, 0])).toEqual([62, 0, 40]);
    const top = apply(m, [5, 0, 6]);
    expect(top[0]).toBeCloseTo(68, 6);
    expect(top[2]).toBeCloseTo(40, 6);
  });
  it("no face: on the ground plane", () => {
    expect(apply(mateMatrix(min, max, [0, 0, 0], null), [5, 0, 0])).toEqual([0, 0, 0]);
  });
});
