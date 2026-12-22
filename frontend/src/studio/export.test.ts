import { describe, expect, it } from "vitest";
import { encodeGif, fitSize, frameTimes } from "./export";

describe("motion-study export", () => {
  it("keeps sizes even and within the limit", () => {
    expect(fitSize(1599, 899, 1280)).toEqual({ width: 1280, height: 720 });
    expect(fitSize(300, 201, 640)).toEqual({ width: 300, height: 202 });
  });
  it("samples every frame of the study, both ends included", () => {
    const t = frameTimes(4, 15);
    expect(t.length).toBe(61);
    expect(t[0]).toBe(0);
    expect(t[60]).toBe(4);
  });
  it("writes a real animated GIF", () => {
    const w = 8, h = 6;
    const frame = (v: number) => new Uint8ClampedArray(w * h * 4).map((_, i) => (i % 4 === 3 ? 255 : v));
    const bytes = encodeGif([frame(0), frame(128), frame(255)], w, h, 10);
    expect(new TextDecoder().decode(bytes.slice(0, 6))).toBe("GIF89a");
    let gce = 0; // one graphic control extension per frame
    for (let i = 0; i + 1 < bytes.length; i++) if (bytes[i] === 0x21 && bytes[i + 1] === 0xf9) gce++;
    expect(gce).toBe(3);
    expect(bytes[bytes.length - 1]).toBe(0x3b);
  });
});
