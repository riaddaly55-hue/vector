import * as THREE from "three";
import { describe, expect, it } from "vitest";
import type { FaceInfo } from "../render3d/brep";
import { addedBom, mateMatrix, partPlacement, refindMate, type AddedPart } from "./mates";

const apply = (m: THREE.Matrix4, p: number[]) => new THREE.Vector3(...p).applyMatrix4(m).toArray().map((x) => Math.round(x * 1e6) / 1e6);

// a 20 x 10 x 6 mm part whose box spans z 0..6 around x, y centre (5, 0)
const box = { min: [-5, -5, 0] as [number, number, number], max: [15, 5, 6] as [number, number, number] };

describe("mating a library part flush to a face", () => {
  it("on an upward face the part's bottom centre lands on the point", () => {
    const m = mateMatrix(box.min, box.max, [100, 50, 8], [0, 0, 1]);
    expect(apply(m, [5, 0, 0])).toEqual([100, 50, 8]);
    expect(apply(m, [5, 0, 6])).toEqual([100, 50, 14]);
  });
  it("on a side face (+X) the part's +Z points along the face normal", () => {
    const m = mateMatrix(box.min, box.max, [62, 0, 40], [1, 0, 0]);
    expect(apply(m, [5, 0, 0])).toEqual([62, 0, 40]);
    const top = apply(m, [5, 0, 6]);
    expect(top[0]).toBeCloseTo(68, 6);
    expect(top[2]).toBeCloseTo(40, 6);
  });
  it("no face: on the ground plane", () => {
    expect(apply(mateMatrix(box.min, box.max, [0, 0, 0], null), [5, 0, 0])).toEqual([0, 0, 0]);
  });
});

const face = (centroid: [number, number, number], normal: [number, number, number] | null): FaceInfo =>
  ({ triangles: 2, area_mm2: 100, centroid, normal, kind: normal ? "planar" : "curved" });

const servo = (over: Partial<AddedPart>): AddedPart => ({
  key: "servo#1", component: "servo_mg996r", name: "MG996R", mass_g: 55, box,
  mate: { host: "upper_arm", normal: [1, 0, 0], centroid: [20, 0, 110], offset: [0, 3, -4] },
  ground: null, label: "", ...over,
});

describe("mates follow their face through a rebuild", () => {
  it("places the part at the face centroid plus the click offset, in the host frame", () => {
    expect(apply(partPlacement(servo({})), [5, 0, 0])).toEqual([20, 3, 106]);
  });
  it("finds the moved face again (same normal, nearest centroid) and moves the part with it", () => {
    // the arm got longer: the side face moved from z 110 to z 130; a curved face and an
    // opposite face are not candidates
    const faces = [face([20, 0, 130], [1, 0, 0]), face([-20, 0, 130], [-1, 0, 0]), face([0, 0, 60], null)];
    const p = servo({});
    const m = refindMate(p.mate!, faces);
    expect(m!.centroid).toEqual([20, 0, 130]);
    expect(apply(partPlacement({ ...p, mate: m }), [5, 0, 0])).toEqual([20, 3, 126]);
  });
  it("reports a lost face (no face with that normal any more)", () => {
    expect(refindMate(servo({}).mate!, [face([0, 0, 0], [0, 0, 1])])).toBeNull();
  });
});

describe("BOM and mass of added parts", () => {
  it("groups rows by component and sums the datasheet masses", () => {
    const parts = [servo({}), servo({ key: "servo#2" }), servo({ key: "sg90#1", component: "servo_sg90", name: "SG90", mass_g: 9 })];
    const bom = addedBom(parts);
    expect(bom.rows).toEqual([{ item: "MG996R", qty: 2, mass: 55 }, { item: "SG90", qty: 1, mass: 9 }]);
    expect(bom.mass_g).toBe(119);
    expect(addedBom([]).mass_g).toBe(0);
  });
});
