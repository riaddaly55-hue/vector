import { describe, expect, it } from "vitest";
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
});
