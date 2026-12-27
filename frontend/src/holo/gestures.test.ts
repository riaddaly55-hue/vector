import { describe, expect, it } from "vitest";
import type { Gesture } from "../perception/gestures";
import { COMMANDS, HoloGestures, type HoloCommand, type HoloHand } from "./gestures";

const hand = (gesture: Gesture | null, x = 0.5, y = 0.5, id = "right"): HoloHand => ({
  id, gesture, score: gesture ? 0.9 : 0, palm: { x, y }, pinch: { x, y }, tip: { x, y }, lean: 0, size: 0.2,
});
/** Plays pictures at 30 a second: `at(k)` gives the hands of picture k. */
class Player {
  readonly g = new HoloGestures();
  t = 0;
  constructor() { this.g.setOn(true); }
  play(n: number, at: (share: number) => HoloHand[]): HoloCommand[] {
    const out: HoloCommand[] = [];
    for (let k = 0; k < n; k++) out.push(...this.g.update(at(n > 1 ? k / (n - 1) : 0), (this.t += 1000 / 30), 1));
    return out;
  }
  wake(): this {
    this.play(30, () => [hand("open_palm")]);
    return this;
  }
}
const sum = (list: HoloCommand[], type: string, key: string) =>
  list.filter((c) => c.type === type).reduce((q, c) => q + (c as unknown as Record<string, number>)[key]!, 0);
const kinds = (list: HoloCommand[]) => [...new Set(list.map((c) => c.type))];

describe("hologram gestures", () => {
  it("knows only commands that move the picture", () => {
    expect([...COMMANDS].sort()).toEqual(["carry", "explode", "mode", "reset", "scale", "scrub", "select", "turn"]);
  });

  it("does nothing before an open palm was held", () => {
    const p = new Player();
    for (const g of ["pinch", "fist", "two_finger", "point"] as const) expect(p.play(30, (s) => [hand(g, 0.3 + 0.4 * s)])).toEqual([]);
    expect(p.play(8, () => [hand("open_palm")])).toEqual([]); // 0.27 s: too short
    expect(p.g.mode).toBe("armed");
    expect(p.wake().g.mode).toBe("active");
  });

  it("turns with a pinch by as much as the hand moved", () => {
    const p = new Player().wake();
    const got = p.play(45, (s) => [hand("pinch", 0.3 + 0.3 * s)]);
    expect(kinds(got)).toEqual(["turn"]);
    expect(sum(got, "turn", "dx")).toBeGreaterThan(0.2);
    expect(sum(got, "turn", "dx")).toBeLessThanOrEqual(0.3 + 1e-9);
  });

  it("sizes and tilts with two pinching hands, and does not turn meanwhile", () => {
    const p = new Player().wake();
    p.play(15, () => [hand("pinch", 0.4, 0.5, "left"), hand("pinch", 0.6)]);
    const got = p.play(30, (s) => [hand("pinch", 0.4 - 0.1 * s, 0.5, "left"), hand("pinch", 0.6 + 0.1 * s)]);
    expect(kinds(got)).toEqual(["scale"]);
    expect(got.reduce((q, c) => q * (c.type === "scale" ? c.factor : 1), 1)).toBeCloseTo(2, 1);
    expect(p.play(30, (s) => [hand("pinch", 0.7 - 0.2 * s)])).toEqual([]); // one hand let go: no turning
    p.play(20, () => [hand("pinch", 0.3, 0.5, "left"), hand("pinch", 0.7)]);
    const tilt = p.play(30, (s) => [hand("pinch", 0.3, 0.5 - 0.1 * s, "left"), hand("pinch", 0.7, 0.5 + 0.1 * s)]);
    expect(sum(tilt, "scale", "roll")).toBeCloseTo(Math.atan2(0.2, 0.4), 1);
  });

  it("carries with a fist and stops when it opens", () => {
    const p = new Player().wake();
    const got = p.play(45, (s) => [hand("fist", 0.4 + 0.2 * s, 0.5 - 0.1 * s)]);
    expect(kinds(got)).toEqual(["carry"]);
    expect(sum(got, "carry", "dx")).toBeGreaterThan(0.12);
    expect(sum(got, "carry", "dy")).toBeLessThan(-0.05);
    p.play(20, () => [hand(null, 0.6, 0.4)]);
    expect(p.play(20, (s) => [hand(null, 0.6 - 0.3 * s)])).toEqual([]);
  });

  it("plays the motion with two fingers and names a part with a held finger", () => {
    const p = new Player().wake();
    const got = p.play(45, (s) => [hand("two_finger", 0.3 + 0.3 * s)]);
    expect(kinds(got)).toEqual(["scrub"]);
    expect(sum(got, "scrub", "dx")).toBeGreaterThan(0.2);
    p.play(15, () => []);
    const named = p.play(45, () => [hand("point", 0.45, 0.4)]);
    expect(named).toEqual([{ type: "select", x: 0.45, y: 0.4 }]);
  });

  it("takes apart with a swipe and ignores the hand coming back", () => {
    const p = new Player();
    p.play(40, () => [hand("open_palm", 0.25)]);
    const go = p.play(9, (s) => [hand("open_palm", 0.25 + 0.5 * s)]);
    expect(go).toEqual([{ type: "explode" }]);
    p.play(12, () => [hand("open_palm", 0.75)]);
    expect(p.play(9, (s) => [hand("open_palm", 0.75 - 0.5 * s)])).toEqual([]);
    p.play(60, () => [hand("open_palm", 0.75)]);
    expect(p.play(9, (s) => [hand("open_palm", 0.75 - 0.5 * s)])).toEqual([{ type: "reset" }]);
  });

  it("follows a swipe at eight pictures a second, one of them without a hand", () => {
    const g = new HoloGestures();
    g.setOn(true);
    let t = 0;
    for (let k = 0; k < 14; k++) g.update([hand("open_palm", 0.28)], (t += 130), 1);
    expect(g.mode).toBe("active");
    const got = [0.34, 0.47, null, 0.69].flatMap((x) => g.update(x === null ? [] : [hand("open_palm", x)], (t += 130), 1));
    expect(got).toEqual([{ type: "explode" }]);
  });

  it("ignores hands that are not raised", () => {
    const p = new Player();
    expect(p.play(60, () => [{ ...hand("open_palm"), lean: 40 }])).toEqual([]);
    expect(p.play(60, () => [{ ...hand("open_palm"), size: 0.07 }])).toEqual([]);
    const lying = (g: Gesture) => ({ ...hand(g), lean: 70 });
    expect(p.play(60, () => [lying("open_palm")])).toEqual([]);
    p.wake();
    expect(p.play(60, (s) => [{ ...lying("pinch"), pinch: { x: s, y: 0.5 } }])).toEqual([]);
  });

  it("gives control back when the hands are gone, and when it is switched off", () => {
    const p = new Player().wake();
    expect(p.play(30 * 9, () => [])).toEqual([{ type: "mode", mode: "armed" }]);
    p.wake();
    expect(p.g.setOn(false)).toEqual([{ type: "mode", mode: "off" }]);
    expect(p.play(60, () => [hand("open_palm")])).toEqual([]);
  });
});
