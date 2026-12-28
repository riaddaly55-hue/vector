import { describe, expect, it } from "vitest";
import { axisRotation, clampValue, decodeMesh, maxDiff, placements, type InstanceInfo, type JointInfo, type Mat4 } from "../forge/assemblyMath";
import { viewFromResult } from "../forge/AssemblyView";
import { feaFromResult } from "../forge/FeaView";
import { decodeDensity, historyPath, optFromResult, trussLayout } from "../forge/optMath";
import { autoScale, colours, creases, decodeFea, elementLines, maxNorm, ramp, type FeaDisplay } from "../forge/feaMath";
import mechanism from "../forge/mechanism.fixture.json";
import fixture from "../forge/robotArm.fixture.json";

// The fixture comes from the real engine (vector.forge cad.assembly on the generic robot arm template):
// its instance transforms at the default pose, and a second pose from the engine's placements().
const instances = fixture.instances as unknown as (InstanceInfo & { transform: Mat4 })[];
const joints = fixture.joints as unknown as JointInfo[];

describe("forge assembly maths", () => {
  it("reproduces the engine's placements at the default pose", () => {
    const world = placements(instances, joints);
    for (const inst of instances) expect(maxDiff(world[inst.name]!, inst.transform)).toBeLessThan(1e-9);
  });

  it("reproduces the engine's placements at a moved pose", () => {
    const world = placements(instances, joints, fixture.pose2.values);
    for (const [name, m] of Object.entries(fixture.pose2.transforms)) expect(maxDiff(world[name]!, m as Mat4)).toBeLessThan(1e-9);
  });

  it("matches the engine with an aligned child axis, a child offset and a prismatic joint in cm", () => {
    const inst = mechanism.instances as unknown as (InstanceInfo & { transform: Mat4 })[];
    const js = mechanism.joints as unknown as JointInfo[];
    expect(js.map((j) => j.type)).toEqual(["prismatic", "revolute"]);
    const atDefault = placements(inst, js);
    for (const i of inst) expect(maxDiff(atDefault[i.name]!, i.transform)).toBeLessThan(1e-9);
    const moved = placements(inst, js, mechanism.pose2.values);
    for (const [name, m] of Object.entries(mechanism.pose2.transforms)) expect(maxDiff(moved[name]!, m as Mat4)).toBeLessThan(1e-9);
  });

  it("keeps joints within their limits and fixed joints at zero", () => {
    const arm = joints.find((j) => j.child === "upper_arm")!;
    expect(clampValue(arm, 500)).toBe(arm.upper);
    expect(clampValue(arm, -500)).toBe(arm.lower);
    const flange = joints.find((j) => j.child === "flange")!;
    expect(clampValue(flange, 42)).toBe(0);
  });

  it("rotates about an axis by the right-hand rule", () => {
    const r = axisRotation([0, 0, 1], 90);
    expect(r[0]![1]).toBeCloseTo(-1, 12);
    expect(r[1]![0]).toBeCloseTo(1, 12);
  });

  it("decodes an inline mesh and rejects a bad index", () => {
    const enc = (a: ArrayBufferView) => btoa(String.fromCharCode(...new Uint8Array(a.buffer)));
    const pos = new Float32Array([0, 0, 0, 1, 0, 0, 0, 1, 0]);
    const ok = decodeMesh({ positions_b64: enc(pos), indices_b64: enc(new Uint32Array([0, 1, 2])), vertices: 3, triangles: 1 });
    expect(Array.from(ok.positions)).toEqual(Array.from(pos));
    expect(() => decodeMesh({ positions_b64: enc(pos), indices_b64: enc(new Uint32Array([0, 1, 7])), vertices: 3, triangles: 1 })).toThrow();
  });

  it("builds the viewer model from an assembly result", () => {
    const res = {
      name: "robot_arm",
      verified: true,
      mass_properties: { mass_kg: 2.5 },
      parts: { base: { material: "steel-1018", mass_properties: { mass_kg: 2 }, mesh: null, color: "#3a3a3a" } },
      instances: [{ name: "base", parent: null }],
      joints: [],
      checks: [{ name: "a", status: "passed" }, { name: "b", status: "failed" }],
      joint_ranges: [{ joint: "x", samples: [{ clear: true }, { clear: false }] }],
      engines: { cadquery: "2.8.0" },
    };
    const v = viewFromResult("fj_0123456789abcdef", res, ["robot_arm.step", "result.json"]);
    expect(v.verified).toBe(true);
    expect(v.failedChecks).toEqual(["b"]);
    expect(v.sweeps).toEqual([{ joint: "x", samples: 2, clear: 1 }]);
    expect(v.parts[0]!.massKg).toBe(2);
    expect(v.engines).toContain("cadquery 2.8.0");
  });
});

describe("forge FEA viewer maths", () => {
  const enc = (a: Float32Array | Uint32Array) => {
    const bytes = new Uint8Array(a.buffer);
    let s = "";
    for (const b of bytes) s += String.fromCharCode(b);
    return btoa(s);
  };
  // FIXTURE: one triangle, 1 mm tip displacement along -z at vertex 2, stresses 0 / 50 / 100 MPa
  const display: FeaDisplay = {
    unit: "mm",
    vertices: 3,
    triangles: 1,
    positions_b64: enc(new Float32Array([0, 0, 0, 100, 0, 0, 100, 10, 0])),
    indices_b64: enc(new Uint32Array([0, 1, 2])),
    displacement_b64: enc(new Float32Array([0, 0, 0, 0, 0, -0.5, 0, 0, -1])),
    von_mises_b64: enc(new Float32Array([0, 50, 100])),
  };

  it("decodes the engine's display block and refuses inconsistent sizes", () => {
    const d = decodeFea(display);
    expect(Array.from(d.indices)).toEqual([0, 1, 2]);
    expect(d.vonMises?.[2]).toBe(100);
    expect(maxNorm(d.displacement!)).toBeCloseTo(1);
    expect(() => decodeFea({ ...display, vertices: 4 })).toThrow("mesh size mismatch");
    expect(() => decodeFea({ ...display, von_mises_b64: enc(new Float32Array([1, 2])) })).toThrow("field size mismatch");
    expect(() => decodeFea({ ...display, indices_b64: enc(new Uint32Array([0, 1, 7])) })).toThrow("index out of range");
  });

  it("scales the deformation to a fraction of the model and ramps colour from dark to light", () => {
    const d = decodeFea(display);
    const diag = Math.hypot(100, 10);
    expect(autoScale(d.positions, d.displacement, 0.08)).toBeCloseTo(0.08 * diag);
    expect(autoScale(d.positions, null)).toBe(0);
    const lum = (t: number) => ramp(t).reduce((a, b) => a + b, 0);
    for (let t = 0; t < 1; t += 0.1) expect(lum(t + 0.1)).toBeGreaterThan(lum(t));
    expect(ramp(5)).toEqual(ramp(1)); // saturates above the range
    const c = colours(d.vonMises!, 0, 50);
    expect([c[6], c[7], c[8]]).toEqual([c[3], c[4], c[5]]); // 100 MPa saturates like 50 MPa
  });

  it("reads a fea.solve result without inventing values", () => {
    const v = feaFromResult("fj_00112233445566aa", {
      name: "cantilever",
      analysis: "static",
      verified: true,
      material: { name: "AISI 1018 steel" },
      mesh: { nodes: 4321 },
      max_displacement_mm: 0.9755,
      max_von_mises_away_from_supports_mpa: 142.3,
      max_von_mises_mpa: 210.0,
      max_von_mises_at_support: true,
      safety_factor_yield: 2.6,
      reference: { quantity: "tip deflection (mm)", formula: "Timoshenko", expected: 0.9832, computed: 0.9755, difference_pct: -0.78, tolerance_pct: 2 },
      checks: [
        { name: "equilibrium", status: "passed", detail: "residual 2e-9" },
        { name: "reference", status: "passed", detail: "ok" },
      ],
      display,
    });
    expect(v.analysis).toBe("static");
    expect(v.peakAtSupport).toBe(true);
    expect(v.reference?.differencePct).toBe(-0.78);
    expect(v.reference?.benchmark).toBe(false);
    const le1 = feaFromResult("fj_00112233445566aa", {
      analysis: "static",
      reference: { quantity: "σyy at D", expected: 92.7, computed: 92.65, basis: "NAFEMS reference value" },
      checks: [],
    });
    expect(le1.reference?.benchmark).toBe(true);
    expect(v.checks.every((c) => c.passed)).toBe(true);
    expect(v.frequencies).toEqual([]);
    const m = feaFromResult("fj_00112233445566aa", { analysis: "modal", frequencies_hz: [411.15, 411.16, 2466.7], checks: [] });
    expect(m.analysis).toBe("modal");
    expect(m.reference).toBeNull();
    expect(m.safetyFactor).toBeNull();
  });
});

describe("structural optimization view model", () => {
  const f32b64 = (a: number[]) => Buffer.from(new Float32Array(a).buffer).toString("base64");

  it("decodes a topology density map and refuses a size mismatch", () => {
    const v = optFromResult("fj_00112233445566aa", {
      kind: "topology",
      problem: "tie_bar",
      verified: true,
      objective: { name: "compliance", value: 6.6533 },
      volume_fraction: 0.5,
      iterations: 25,
      history: [20, 10, 6.65],
      density: { nelx: 3, nely: 2, dtype: "float32", b64: f32b64([0, 1, 0, 1, 1, 1]) },
      reference: { quantity: "compliance", expected: 6.6667, computed: 6.6533, difference_pct: -0.2, tolerance_pct: 2, formula: "C = F² L / (E h t)" },
      checks: [{ name: "volume", status: "passed", detail: "0.5" }],
    });
    expect(v.kind).toBe("topology");
    expect(v.density?.nelx).toBe(3);
    expect(Array.from(v.density!.rho)).toEqual([0, 1, 0, 1, 1, 1]);
    expect(v.reference?.source).toContain("F² L");
    expect(() => decodeDensity({ nelx: 4, nely: 2, dtype: "float32", b64: f32b64([0, 1]) })).toThrow();
  });

  it("lays out a truss with width by area and dashes for compression", () => {
    const v = optFromResult("fj_00112233445566aa", {
      kind: "truss",
      benchmark: "bracket",
      nodes: [[0, 0], [0, -1000], [1000, 0]],
      members: [[0, 2], [1, 2]],
      areas: [100, 141.4],
      stresses: [[100, -100]],
      stress_ratio: [[1, 1]],
      supports: [{ node: 0 }, { node: 1 }],
      load_cases: [[{ node: 2, fy: -10000 }]],
      checks: [],
    });
    const g = trussLayout(v.truss!, 480, 260);
    expect(g.members).toHaveLength(2);
    expect(g.members[0]!.compression).toBe(false);
    expect(g.members[1]!.compression).toBe(true);
    expect(g.members[1]!.width).toBeCloseTo(10, 5); // the largest area gets the full width
    expect(g.members[0]!.width).toBeCloseTo(1 + 9 * Math.sqrt(100 / 141.4), 5);
    // y up in the model is up on screen: node 1 (y = −1000) is drawn below node 0
    expect(g.nodes[1]![1]).toBeGreaterThan(g.nodes[0]![1]);
  });

  it("draws the objective history on a log scale when it spans a decade", () => {
    const p = historyPath([1000, 100, 10], 300, 60).split(" ").map((s) => s.split(",").map(Number));
    expect(p[1]![1]).toBeCloseTo(30, 5); // log10 midpoint
    expect(historyPath([5], 300, 60)).toBe("");
  });
});

describe("edges of the part in the strength view", () => {
  it("finds the twelve edges of a box and none across its faces", () => {
    const p = new Float32Array([0, 1].flatMap((z) => [0, 1].flatMap((y) => [0, 1].flatMap((x) => [x, y, z]))));
    const quads = [[0, 2, 3, 1], [4, 5, 7, 6], [0, 1, 5, 4], [2, 6, 7, 3], [0, 4, 6, 2], [1, 3, 7, 5]];
    const tris = new Uint32Array(quads.flatMap(([a, b, c, d]) => [a!, b!, c!, a!, c!, d!]));
    const e = creases(p, tris, 30);
    expect(e.length).toBe(24);
    for (let i = 0; i < e.length; i += 2) {
      const [a, b] = [e[i]! * 3, e[i + 1]! * 3];
      expect(Math.hypot(p[a]! - p[b]!, p[a + 1]! - p[b + 1]!, p[a + 2]! - p[b + 2]!)).toBe(1);
    }
    expect(creases(p, tris, 95).length).toBe(0);
  });

  it("draws the edges of the elements, not of the triangles inside them", () => {
    // corners 0 1 2, mid-sides 3 4 5, as fea.solve writes them
    const face = new Uint32Array([0, 3, 5, 3, 1, 4, 5, 4, 2, 3, 4, 5]);
    const pairs = (e: Uint32Array) => Array.from({ length: e.length / 2 }, (_, i) => [e[2 * i]!, e[2 * i + 1]!].sort().join("-")).sort();
    expect(pairs(elementLines(face, true))).toEqual(["0-3", "0-5", "1-3", "1-4", "2-4", "2-5"]);
    expect(pairs(elementLines(new Uint32Array([0, 1, 2]), false))).toEqual(["0-1", "0-2", "1-2"]);
  });
});
