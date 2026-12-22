import { describe, expect, it } from "vitest";
import * as THREE from "three";
import { History, loadVersions, saveVersion } from "../studio/history";
import { clampAngles, jointMatrix, linkMatrices, sampleMotion, type JointDef } from "../render3d/kinematics";
import { nodeLinks } from "../studio/StudioWorkspace";
import { parseCommand } from "../components/shell/command";

const s = (p: number, a = 0) => ({ params: { len: p }, angles: { J1: a } });

describe("studio history", () => {
  it("undoes and redoes at least 20 steps", () => {
    const h = new History(s(0));
    for (let i = 1; i <= 25; i++) h.push(s(i));
    let n = 0;
    while (h.canUndo) { h.undo(); n++; }
    expect(n).toBeGreaterThanOrEqual(20);
    expect(h.current.params.len).toBe(25 - n);
    h.redo();
    expect(h.current.params.len).toBe(26 - n);
  });
  it("drops the redo branch on a new edit and ignores identical states", () => {
    const h = new History(s(0));
    h.push(s(1)); h.push(s(1)); h.push(s(2));
    expect(h.undoDepth).toBe(2);
    h.undo();
    h.push(s(9));
    expect(h.canRedo).toBe(false);
    expect(h.undo()!.params.len).toBe(1);
  });
  it("saves named versions per design", () => {
    const mem = new Map<string, string>();
    const store = { getItem: (k: string) => mem.get(k) ?? null, setItem: (k: string, v: string) => void mem.set(k, v) } as unknown as Storage;
    saveVersion("arm6", { name: "long reach", at: "2026-01-01T00:00:00Z", job: null, state: s(300) }, store);
    saveVersion("arm6", { name: "  ", at: "2026-01-01T00:00:00Z", job: null, state: s(200) }, store);
    const v = loadVersions("arm6", store);
    expect(v.map((x) => x.name)).toEqual(["long reach", "v2"]);
    expect(loadVersions("other", store)).toEqual([]);
  });
});

const J: JointDef[] = [
  { name: "J1", parent: "base", child: "l1", origin: [0, 0, 100], axis: [0, 0, 1], lower_deg: -170, upper_deg: 170 },
  { name: "J2", parent: "l1", child: "l2", origin: [0, 0, 150], axis: [0, 1, 0], lower_deg: -80, upper_deg: 85 },
  { name: "J3", parent: "l2", child: "l3", origin: [0, 0, 370], axis: [0, 1, 0], lower_deg: -40, upper_deg: 65 },
];

describe("kinematics", () => {
  it("rotates about the joint line, not the origin", () => {
    const p = new THREE.Vector3(10, 0, 100).applyMatrix4(jointMatrix(J[0]!, 90));
    expect(p.x).toBeCloseTo(0, 6);
    expect(p.y).toBeCloseTo(10, 6);
    expect(p.z).toBeCloseTo(100, 6);
  });
  it("composes the chain from the base (J2 swings everything after it)", () => {
    const m = linkMatrices(["base", "l1", "l2", "l3"], J, { J2: 90 });
    const tip = new THREE.Vector3(0, 0, 370).applyMatrix4(m.l3!);
    expect(tip.x).toBeCloseTo(220, 6); // 220 mm above J2 now points along +X
    expect(tip.z).toBeCloseTo(150, 6);
    expect(m.base!.equals(new THREE.Matrix4())).toBe(true);
  });
  it("clamps to ranges and raises the last joint of a coupled limit", () => {
    const a = clampAngles(J, [{ joints: ["J2", "J3"], min_sum_deg: -100 }], { J1: 400, J2: -80, J3: -40 });
    expect(a.J1).toBe(170);
    expect(a.J2! + a.J3!).toBeGreaterThanOrEqual(-100);
    expect(a.J3).toBe(-20);
  });
  it("samples keyframes with smoothstep", () => {
    const k = [{ t: 0, angles: { J1: 0 } }, { t: 2, angles: { J1: 90 } }];
    expect(sampleMotion(k, 1).J1).toBeCloseTo(45, 6);
    expect(sampleMotion(k, 0.5).J1).toBeLessThan(22.5);
    expect(sampleMotion(k, 5).J1).toBe(90);
  });
});

describe("studio wiring", () => {
  it("maps glTF-sanitized node names to links", () => {
    const m = nodeLinks(
      [{ name: "washer_m6_1washer", extras: {} }, { name: "turret", extras: { link: "link1" } }, { name: "stray", extras: {} }],
      { base: ["washer_m6_1/washer"], link1: ["turret"] },
    );
    expect(m.get("washer_m6_1washer")).toBe("base");
    expect(m.get("turret")).toBe("link1");
    expect(m.has("stray")).toBe(false);
  });
  it("opens the studio by voice or typed command in both languages", () => {
    expect(parseCommand("open the studio")).toEqual({ kind: "studio" });
    expect(parseCommand("vector, show engineering studio")).toEqual({ kind: "studio" });
    expect(parseCommand("افتح الاستوديو الهندسي")).toEqual({ kind: "studio" });
  });
});
