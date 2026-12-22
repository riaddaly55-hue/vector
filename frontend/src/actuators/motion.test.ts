import { describe, expect, it } from "vitest";
import { beltPath, cardan, cycloidPose, flexPoint, meshAngle, planetaryPose } from "./motion";

const TAU = 2 * Math.PI;
/** Distance of an angle from the nearest tooth centre, as a share of the pitch (0 tooth, 0.5 space). */
const phase = (dir: number, spin: number, z: number) => { const f = ((dir - spin) * z) / TAU; return Math.abs(f - Math.round(f)); };

describe("mechanism kinematics", () => {
  it("keeps a tooth opposite a space while a gear pair turns", () => {
    for (const a of [0, TAU / 20, (3 * TAU) / 20]) expect(phase(Math.PI, meshAngle(20, 60, a), 60)).toBeCloseTo(0.5, 9);
    expect(meshAngle(20, 60, 0.3) - meshAngle(20, 60, 0)).toBeCloseTo(-0.1, 12);
  });
  it("meshes every planet with sun and ring in a set that assembles", () => {
    const teeth = { sun: 30, planet: 18, ring: 66 }, rpm = { sun: 1000, ring: 0, carrier: 312.5 };
    const start = planetaryPose(teeth, 3, rpm, "sun", 0).ring;
    for (const turn of [0, 0.4, 2.7]) {
      const p = planetaryPose(teeth, 3, rpm, "sun", turn);
      expect(p.ring).toBeCloseTo(start, 9); // the fixed ring stands still
      for (const q of p.planets) {
        // arc offsets of the two teeth facing each other cancel, half a pitch apart
        const f = ((q.at - p.sun) * teeth.sun + (q.at + Math.PI - q.spin) * teeth.planet) / TAU;
        expect(Math.abs(f - Math.round(f))).toBeCloseTo(0.5, 9);
        const g = ((q.at - p.ring) * teeth.ring - (q.at - q.spin) * teeth.planet) / TAU;
        expect(Math.abs(g - Math.round(g))).toBeCloseTo(0, 9);
      }
    }
  });
  it("turns the cycloidal disc one lobe back per input turn", () => {
    const d = cycloidPose(10, 1.5, TAU);
    expect(d.angle).toBeCloseTo(-TAU / 10, 12);
    expect(d.x).toBeCloseTo(1.5, 12);
  });
  it("engages the flexspline at the wave generator's major axis only", () => {
    for (const turn of [0, 0.37, 2]) {
      const own = turn + (2 * turn) / 200; // the material point now under the major axis
      const p = flexPoint(own, 100, 1, turn, 200);
      expect(p.r).toBeCloseTo(101, 9);
      expect(p.angle).toBeCloseTo(turn, 9);
      // the flexspline's tooth phase there equals that of the fixed 202-tooth ring
      const f = (own * 200 - turn * 202) / TAU;
      expect(f - Math.round(f)).toBeCloseTo(0, 9);
    }
  });
  it("follows the universal joint equation without jumps", () => {
    for (let a = 0; a < 7; a += 0.05) expect(Math.abs(cardan(a, 0.5) - a)).toBeLessThan(0.08);
  });
  it("closes the belt and stays continuous", () => {
    const b = beltPath(16, 32, 200);
    let sum = 0;
    for (let i = 0; i < 2000; i++) { const p = b.at((i * b.length) / 2000), q = b.at(((i + 1) * b.length) / 2000); sum += Math.hypot(q.x - p.x, q.y - p.y); }
    expect(sum).toBeCloseTo(b.length, 2);
  });
});
