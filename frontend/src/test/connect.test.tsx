import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { clearToken, connectWith, getToken, parseAccess } from "../api/client";
import { App } from "../App";

const TOKEN = "abcDEF0123456789_-abcDEF0123456789_-abcd";
const answer = (status: number) => vi.stubGlobal("fetch", vi.fn(async () => new Response("{}", { status })));

beforeEach(() => {
  sessionStorage.clear();
  localStorage.setItem("vector.lang", "en");
});
afterEach(() => vi.unstubAllGlobals());

describe("connect with a pasted link", () => {
  it("finds the token in a link, a cut link and alone", () => {
    expect(parseAccess(`https://x-8765.app.github.dev/#token=${TOKEN}`)).toBe(TOKEN);
    expect(parseAccess(`  Open the HUD: http://127.0.0.1:8765/#token=${TOKEN}\n`)).toBe(TOKEN);
    expect(parseAccess(TOKEN)).toBe(TOKEN);
    expect(parseAccess("https://x-8765.app.github.dev/")).toBeNull();
    expect(parseAccess("#token=short")).toBeNull();
  });
  it("keeps a token only after the gateway accepted it, and never writes it to the console", async () => {
    const logs = (["log", "info", "warn", "error", "debug"] as const).map((k) => vi.spyOn(console, k).mockImplementation(() => undefined));
    answer(401);
    expect(await connectWith(TOKEN)).toBe("refused");
    expect(getToken()).toBeNull();
    answer(200);
    expect(await connectWith(`#token=${TOKEN}`)).toBe("ok");
    expect(getToken()).toBe(TOKEN);
    for (const l of logs) {
      expect(JSON.stringify(l.mock.calls)).not.toContain(TOKEN);
      l.mockRestore();
    }
  });
  it("shows the field, says what is wrong and asks again when the token is refused later", async () => {
    answer(401);
    render(<App />);
    const field = screen.getByLabelText("Paste the full link or the token");
    expect(field).toHaveAttribute("type", "password");
    expect(screen.getByText("./scripts/hud-link.sh")).toBeInTheDocument();
    fireEvent.change(field, { target: { value: "https://x/" } });
    fireEvent.click(screen.getByText("Connect"));
    await waitFor(() => expect(screen.getByRole("status").textContent).toContain("no token"));
    fireEvent.change(field, { target: { value: TOKEN } });
    fireEvent.click(screen.getByText("Connect"));
    await waitFor(() => expect(screen.getByRole("status").textContent).toContain("refused"));
    sessionStorage.setItem("vector.token", TOKEN);
    clearToken();
    await waitFor(() => expect(screen.getByText(/no longer accepted/)).toBeInTheDocument());
  });
});
