import { describe, expect, it } from "vitest";
import { isUndo } from "./StudioAsk";

describe("studio request line", () => {
  it("takes undo itself, in both languages", () => {
    for (const x of ["undo", "Undo the last change", "please undo that", "تراجع", "تراجع عن آخر تغيير"]) expect(isUndo(x)).toBe(true);
    for (const x of ["undo the screws", "make the forearm 230 mm", ""]) expect(isUndo(x)).toBe(false);
  });
});
