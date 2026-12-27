import { describe, expect, it } from "vitest";
import { clampAngles, settable, type JointDef } from "../render3d/kinematics";
import { History } from "./history";
import { duration, explodeStudy, jointSweepStudy, sample, type Keyframe } from "./motion";

const keys: Keyframe[] = [
  { t: 2, angles: { J1: 90 }, explode: 1 },
  { t: 0, angles: { J1: 0 }, explode: 0 },
];

describe("motion studies", () => {
  it("holds the ends and eases between keys", () => {
    expect(sample(keys, -1)).toEqual({ angles: { J1: 0 }, explode: 0 });
    expect(sample(keys, 5)).toEqual({ angles: { J1: 90 }, explode: 1 });
    const mid = sample(keys, 1);
    expect(mid.angles.J1).toBeCloseTo(45, 6);
    expect(mid.explode).toBeCloseTo(0.5, 6);
    // cosine ease: slow start
    expect(sample(keys, 0.2).angles.J1!).toBeLessThan(9);
    expect(duration(keys)).toBe(2);
  });

  it("an empty study is a still pose", () => {
    expect(sample([], 1)).toEqual({ angles: {}, explode: 0 });
    expect(duration([])).toBe(0);
  });

  it("ready-made studies: explode out and back, one joint at a time", () => {
    const e = explodeStudy({ J1: 10 }, 4);
    expect(sample(e, 2).explode).toBeCloseTo(1, 6);
    expect(sample(e, 4).explode).toBe(0);
    const s = jointSweepStudy([{ name: "J1", lower_deg: -170, upper_deg: 170 }, { name: "J2", lower_deg: -90, upper_deg: 0 }], 0.5, 1);
    expect(duration(s)).toBe(4);
    expect(sample(s, 1).angles).toEqual({ J1: 85, J2: 0 });
    expect(sample(s, 3).angles).toEqual({ J1: 0, J2: -45 });
  });

  it("joints of a linkage follow and have no slider", () => {
    const j = (name: string, follows?: JointDef["follows"]): JointDef => ({ name, parent: "base", child: name, origin: [0, 0, 0], axis: [0, 0, 1], lower_deg: 0, upper_deg: 70, follows });
    const all = [j("crank", { joint: "P1", ratio: -1 }), j("P1")];
    expect(settable(all).map((x) => x.name)).toEqual(["P1"]);
    // the limit of the joint it follows counts, and its own old angle does not
    expect(clampAngles(all, [], { P1: 90, crank: 5 })).toEqual({ P1: 70, crank: -70 });
  });

  it("undo goes back to the other design", () => {
    const h = new History({ params: {}, angles: {}, design: "arm6" });
    h.push({ params: {}, angles: {}, design: "enclosure" });
    expect(h.canUndo).toBe(true);
    expect(h.undo()?.design).toBe("arm6");
    expect(h.redo()?.design).toBe("enclosure");
  });
});
