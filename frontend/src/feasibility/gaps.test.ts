import { describe, expect, it } from "vitest";
import { gapRange } from "./FeasibilityWorkspace";

describe("gap chart range", () => {
  it("always shows the 1× line with a decade on both sides", () => {
    expect(gapRange([1])).toEqual({ lo: -1, hi: 1 });
    expect(gapRange([8.68, 0.02])).toEqual({ lo: -2, hi: 1 });
    expect(gapRange([9.3e9])).toEqual({ lo: -1, hi: 10 });
    expect(gapRange([0])).toEqual({ lo: -12, hi: 1 });
  });
});
