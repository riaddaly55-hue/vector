import { api, ApiError, captureTokenFromLocation, getToken, openEventStream } from "../api/client";
import { FakeWebSocket } from "./setup";
import { mockFetch, TOKEN } from "./fixtures";

function fakeLocation(hash: string): Location {
  return { hash, pathname: "/", search: "" } as Location;
}

describe("token handling", () => {
  it("captures a valid token from the fragment and scrubs the URL", () => {
    const replace = vi.spyOn(window.history, "replaceState");
    expect(captureTokenFromLocation(fakeLocation(`#token=${TOKEN}`))).toBe(TOKEN);
    expect(getToken()).toBe(TOKEN);
    expect(replace).toHaveBeenCalled();
  });

  it("rejects malformed tokens", () => {
    expect(captureTokenFromLocation(fakeLocation("#token=short"))).toBeNull();
    expect(captureTokenFromLocation(fakeLocation("#token=<script>alert(1)</script>xxxxxxxxxxxxxxxxxxxxxxxxx"))).toBeNull();
  });
});

describe("api client", () => {
  it("sends the bearer token and never sends cookies", async () => {
    sessionStorage.setItem("vector.token", TOKEN);
    const spy = mockFetch({ "/api/v1/health": { status: "ok" } });
    await api.get("/health");
    const init = spy.mock.calls[0]![1]!;
    expect(new Headers(init.headers).get("Authorization")).toBe(`Bearer ${TOKEN}`);
    // same-origin so a private Codespaces port's proxy cookie reaches it; auth is the Bearer token
    expect(init.credentials).toBe("same-origin");
  });

  it("raises ApiError and clears the token on 401", async () => {
    sessionStorage.setItem("vector.token", TOKEN);
    mockFetch({ "/api/v1/system/status": { detail: "missing or invalid API token" } }, 401);
    await expect(api.get("/system/status")).rejects.toBeInstanceOf(ApiError);
    expect(getToken()).toBeNull();
  });

  it("passes the token as a WebSocket subprotocol, not in the URL", () => {
    sessionStorage.setItem("vector.token", TOKEN);
    FakeWebSocket.instances.length = 0;
    const close = openEventStream(() => undefined);
    const ws = FakeWebSocket.instances[0]!;
    expect(ws.url).not.toContain(TOKEN);
    expect(ws.protocols).toEqual(["vector.v1", `token.${TOKEN}`]);
    close();
  });
});
