import { render } from "@testing-library/react";
import { expect, test } from "vitest";
import { Prose } from "../components/chat/Prose";

const html = (t: string) => render(<Prose text={t} />).container.firstElementChild!;

test("draws what models write and shows no marks", () => {
  const e = html("### 1. Limits\n*   **Thermal:** NEMA 17s run *hot*.\n    *   Use `fans`\n1. first\n\nEnd **now**");
  expect(e.textContent).not.toMatch(/[*#`]/);
  expect(e.querySelector("[role=heading]")!.textContent).toBe("1. Limits");
  expect(e.querySelectorAll(".vx-prose-item")).toHaveLength(3);
  expect(e.querySelector("strong")!.textContent).toBe("Thermal:");
  expect(e.querySelector("code")!.textContent).toBe("fans");
});

test("sums, products and line breaks stay as they are", () => {
  for (const t of ["2*3*4 = 24", "x**2 + y**2", "a * b * c", "5 # of parts", "|x| < 3", "line one\nline two", "-5 °C"])
    expect(html(t).textContent).toBe(t);
});

test("tables and code blocks, also unfinished ones", () => {
  expect(html("| a | b |\n|---|:-:|\n| 1 | 2 |\n| 3 | 4 |").querySelectorAll("tbody td")).toHaveLength(4);
  expect(html("```py\nx = 1 * 2").querySelector("pre")!.textContent).toBe("x = 1 * 2");
});

test("text never becomes HTML or a link", () => {
  const e = html("<img src=x onerror=1> [go](https://example.com)");
  expect(e.querySelector("img, a")).toBeNull();
  expect(e.textContent).toContain("https://example.com");
});
