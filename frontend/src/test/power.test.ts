import { beforeEach, describe, expect, it, vi } from "vitest";
import { isWeak, Power } from "../render3d/power";

beforeEach(() => localStorage.clear());
const strong = { cores: 12, memoryGb: 8 };

describe("light mode", () => {
  it("starts light on small machines, Chromebooks and processor-drawn graphics", () => {
    expect(isWeak(strong)).toBe(false);
    for (const m of [{ cores: 4 }, { cores: 8, memoryGb: 4 }, { cores: 8, chromeOs: true }, { ...strong, software: true }]) expect(isWeak(m)).toBe(true);
  });
  it("turns light once pictures come too slowly, tells its views, and does not turn back", () => {
    const p = new Power("auto", strong), seen = vi.fn();
    p.subscribe(seen);
    for (let i = 0; i < 60; i++) p.sample(16);
    p.sample(5000); // a pause is not a slow picture
    expect(p.light).toBe(false);
    for (let i = 0; i < 30; i++) p.sample(90);
    expect([p.light, p.reason, seen.mock.calls.length]).toEqual([true, "slow", 1]);
    for (let i = 0; i < 60; i++) p.sample(16);
    expect(p.light).toBe(true);
    expect(document.documentElement.hasAttribute("data-light")).toBe(true);
  });
  it("lets the owner's choice win and remembers it", () => {
    const p = new Power("auto", { cores: 2 });
    p.set("full");
    expect(p.light).toBe(false);
    for (let i = 0; i < 60; i++) p.sample(90);
    expect(p.light).toBe(false);
    expect(new Power(undefined, { cores: 2 }).setting).toBe("full");
    p.set("auto");
    expect(p.light).toBe(true);
    expect(p.pixelRatio).toBe(1);
  });
});
