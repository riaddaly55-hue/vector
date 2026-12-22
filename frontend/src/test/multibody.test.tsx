import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { I18nProvider } from "../i18n/I18n";
import { MultibodyView } from "../forge/MultibodyView";
import { bestPlane, boundsOf, hull, mbFromResult, percentile, quatRotate, seriesPath, shapes, type GeomInfo } from "../forge/multibodyMath";
import fixture from "../forge/doublePendulum.fixture.json";
import { controlRange, TwinClient, TwinStats, type TwinEvent } from "../twin/twinClient";
import { TwinPanel } from "../twin/TwinPanel";

const get = vi.fn();
vi.mock("../api/client", async (orig) => ({
  ...(await orig<typeof import("../api/client")>()),
  api: { get: (p: string) => get(p), post: vi.fn() },
  getToken: () => "t".repeat(43),
}));

// The fixture is a real engine result (forge op multibody.run, double pendulum benchmark over 3 s,
// frames and series thinned for size): geoms posed by MuJoCo's own frames.
const raw = fixture as unknown as Record<string, unknown>;
const view = mbFromResult("fj_0123456789abcdef", raw);

describe("multibody maths", () => {
  it("rotates by a unit quaternion", () => {
    const s = Math.SQRT1_2;
    const v = quatRotate([s, 0, 0, s], [1, 0, 0]); // 90° about z
    expect(v[0]).toBeCloseTo(0, 12);
    expect(v[1]).toBeCloseTo(1, 12);
    const w = quatRotate([0.5, 0, 0.866025403784, 0], [0, 0, 1]); // 120° about y
    expect(w[0]).toBeCloseTo(0.866025, 6);
    expect(w[2]).toBeCloseTo(-0.5, 6);
  });

  it("poses the engine's first frame: rod from the pivot to the bob at 120°", () => {
    const first = shapes(view.geoms, view.frames[0]!, "xz");
    expect(first.map((s) => s.kind)).toEqual(["seg", "circle", "seg", "circle"]);
    const rod = first[0]!;
    const ends = rod.pts.map(([x, y]) => [Number(x.toFixed(5)) + 0, Number(y.toFixed(5)) + 0]);
    expect(ends).toContainEqual([0, 0]); // the pivot
    expect(ends).toContainEqual([-0.86603, 0.5]); // l (−sin 120°, −cos 120°)
    expect(first[1]!.pts[0]![0]).toBeCloseTo(-0.866025, 5);
    // the second rod starts where the first bob is
    const rod2 = first[2]!.pts.map(([x, y]) => [Number(x.toFixed(4)) + 0, Number(y.toFixed(4)) + 0]);
    expect(rod2).toContainEqual([-0.866, 0.5]);
  });

  it("keeps both rods rigid in every frame (lengths from the engine's poses)", () => {
    for (const f of view.frames) {
      const [r1, , r2] = shapes(view.geoms, f, "xz");
      for (const r of [r1!, r2!]) expect(Math.hypot(r.pts[0]![0] - r.pts[1]![0], r.pts[0]![1] - r.pts[1]![1])).toBeCloseTo(1, 4);
    }
  });

  it("picks the plane of motion and bounds every frame", () => {
    expect(bestPlane(view.geoms, view.frames)).toBe("xz");
    const b = boundsOf(view.geoms, view.frames, "xz");
    expect(b.x0).toBeLessThan(-0.8);
    expect(b.y0).toBeLessThan(0);
    const box: GeomInfo[] = [{ body: "b", type: "box", size: [1, 2, 3] }];
    const poly = shapes(box, [0, 0, 0, 1, 0, 0, 0], "xz")[0]!;
    expect(poly.kind).toBe("poly");
    expect(poly.pts).toHaveLength(4);
  });

  it("hulls, charts and percentiles", () => {
    expect(hull([[0, 0], [1, 0], [1, 1], [0, 1], [0.5, 0.5]])).toHaveLength(4);
    const p = seriesPath([0, 1, 2], [0, 2, 1], 100, 50);
    expect(p.points).toBe("0.0,50.0 50.0,0.0 100.0,25.0");
    expect(p.max).toBe(2);
    expect(seriesPath([0], [1], 10, 10).points).toBe("");
    expect(percentile([5, 1, 3, 2, 4], 50)).toBe(3);
    expect(percentile([], 50)).toBeNull();
  });

  it("reads the result honestly: verdict, reference, regime as the engine labelled it", () => {
    expect(view.verified).toBe(true);
    expect(view.reference?.source).toMatch(/SciPy DOP853/);
    expect(view.regime).toMatch(/^regular/); // 3 s is too short to see the chaos; the engine says so
    expect(view.checks.length).toBeGreaterThan(0);
    expect(Object.keys(view.series)).toContain("energy");
  });
});

describe("MultibodyView", () => {
  it("animates the stored trajectory with checks and the independent reference", async () => {
    get.mockResolvedValue(raw);
    render(
      <I18nProvider initial="en">
        <MultibodyView job="fj_0123456789abcdef" />
      </I18nProvider>,
    );
    await screen.findByTestId("mb-view");
    expect(get).toHaveBeenCalledWith("/forge/artifacts/fj_0123456789abcdef/result.json");
    expect(screen.getByTestId("mb-view").getAttribute("data-verified")).toBe("true");
    expect(screen.getAllByTestId("mb-shape")).toHaveLength(4);
    expect(screen.getByTestId("mb-reference").textContent).toMatch(/SciPy/);
    expect(screen.getByTestId("mb-regime").textContent).toMatch(/regular/);
    fireEvent.click(screen.getByTestId("mb-play")); // pause
    fireEvent.change(screen.getByTestId("mb-scrub"), { target: { value: "50" } });
    expect(screen.getByTestId("mb-time").textContent).toBe(`t = ${(50 * view.frameDt).toFixed(2)} s`);
    expect(screen.getByTestId("mb-chart")).toBeTruthy();
  });

  it("refuses a job id that is not a forge job", async () => {
    render(
      <I18nProvider initial="en">
        <MultibodyView job="../etc" />
      </I18nProvider>,
    );
    expect((await screen.findByTestId("mb-view-problem")).textContent).toMatch(/no_job/);
    expect(get).not.toHaveBeenCalledWith(expect.stringContaining("etc"));
  });
});

// ---- digital twin ------------------------------------------------------------------------------------

class FakeSocket {
  static last: FakeSocket | null = null;
  static OPEN = 1;
  readyState = 0;
  sent: Record<string, unknown>[] = [];
  onopen: (() => void) | null = null;
  onclose: (() => void) | null = null;
  onmessage: ((m: { data: string }) => void) | null = null;
  constructor(public url: string, public protocols: string[]) {
    FakeSocket.last = this;
  }
  send(s: string) {
    this.sent.push(JSON.parse(s) as Record<string, unknown>);
  }
  close() {
    this.readyState = 3;
    this.onclose?.();
  }
  open() {
    this.readyState = 1;
    this.onopen?.();
  }
  emit(e: unknown) {
    this.onmessage?.({ data: JSON.stringify(e) });
  }
}

const loaded = {
  type: "loaded",
  model: "pendulum",
  joints: [{ name: "swing", type: "hinge", unit: "deg", range: null, initial: 0 }],
  actuators: [{ name: "torque", joint: "swing", kind: "motor", kp: 0, kv: 0, ctrlrange: [-20, 20] }],
  geoms: [
    { body: "bob", type: "capsule", size: [0.01, 0.5, 0] },
    { body: "bob", type: "sphere", size: [0.04, 0, 0] },
  ],
  timestep: 0.001,
  dof: 1,
  mass_kg: 1,
};
const telemetry = (seq: number, t: number, ack: number[] = []) => ({
  type: "telemetry", seq, t, q: [10 * t], qd: [10], tau: [0], ctrl: [0], running: true, lag: false, ack,
  pose: [0, 0, -0.5, 1, 0, 0, 0, 0, 0, -1, 1, 0, 0, 0],
});

describe("twin client", () => {
  it("measures command → acknowledging telemetry and the frame rate", () => {
    let now = 0;
    const events: TwinEvent[] = [];
    const c = new TwinClient((e) => events.push(e), () => undefined, () => now);
    vi.stubGlobal("WebSocket", FakeSocket);
    expect(c.connect()).toBe(true);
    const ws = FakeSocket.last!;
    expect(ws.url).toMatch(/\/api\/v1\/twin\/ws$/);
    expect(ws.url).not.toMatch(/token/); // the token is a subprotocol, never in the URL
    expect(ws.protocols[0]).toBe("vector.twin.v1");
    expect(ws.protocols[1]).toMatch(/^token\./);
    expect(c.send({ cmd: "pause" })).toBeNull(); // not open yet
    ws.open();
    const id = c.send({ cmd: "set_target", joint: "swing", value: 5 })!;
    expect(ws.sent[0]).toEqual({ cmd: "set_target", joint: "swing", value: 5, id });
    now = 7;
    c.receive(JSON.stringify(telemetry(1, 0.1, [id])));
    for (let k = 2; k <= 50; k++) {
      now += 20;
      c.receive(JSON.stringify(telemetry(k, k * 0.02)));
    }
    expect(c.stats.p50).toBe(7);
    expect(c.stats.samples).toBe(1);
    expect(c.stats.rate(now)).toBeCloseTo(50, 0);
    c.receive("not json"); // ignored
    expect(events).toHaveLength(50);
    vi.unstubAllGlobals();
  });

  it("bounds sliders by the control range, then the joint range", () => {
    const j = { name: "a", type: "hinge" as const, unit: "deg" as const, range: [-90, 45] as [number, number], initial: 0 };
    expect(controlRange(j, undefined)).toEqual([-90, 45]);
    expect(controlRange(j, { name: "s", joint: "a", kind: "position", kp: 1, kv: 0, ctrlrange: null })).toEqual([-90, 45]);
    expect(controlRange(j, { name: "s", joint: "a", kind: "motor", kp: 0, kv: 0, ctrlrange: [-2, 2] })).toEqual([-2, 2]);
    const s = new TwinStats();
    [3, 1, 2].forEach((x) => s.addLatency(x));
    expect(s.p95).toBe(3);
  });
});

describe("TwinPanel", () => {
  beforeEach(() => vi.stubGlobal("WebSocket", FakeSocket));
  afterEach(() => vi.unstubAllGlobals());

  it("connects, loads a preset, drives a joint and plots telemetry", async () => {
    render(
      <I18nProvider initial="en">
        <TwinPanel />
      </I18nProvider>,
    );
    expect(screen.getByTestId("twin-status").textContent).toMatch(/no session/);
    fireEvent.click(screen.getByTestId("twin-connect"));
    const ws = FakeSocket.last!;
    act(() => {
      ws.open();
      ws.emit({ type: "ready", session: "tw_1", presets: ["pendulum", "robot_arm"], limits: {}, isolation: { network: "enforced: empty namespace" }, engines: { mujoco: "3" } });
    });
    await waitFor(() => expect(screen.getByTestId("twin-status").textContent).toMatch(/session tw_1/));
    expect(screen.getByTestId("twin-status").textContent).toMatch(/worker network: isolated/);
    fireEvent.change(screen.getByTestId("twin-preset"), { target: { value: "pendulum" } });
    fireEvent.click(screen.getByTestId("twin-load"));
    expect(ws.sent.at(-1)).toMatchObject({ cmd: "load", preset: "pendulum" });
    act(() => ws.emit(loaded));
    const slider = await screen.findByTestId("twin-slider-swing");
    fireEvent.change(slider, { target: { value: "5" } });
    expect(ws.sent.at(-1)).toMatchObject({ cmd: "set_target", joint: "swing", value: 5 });
    fireEvent.click(screen.getByTestId("twin-run"));
    expect(ws.sent.at(-1)).toMatchObject({ cmd: "run", rate_hz: 50 });
    fireEvent.click(screen.getByTestId("twin-step"));
    expect(ws.sent.at(-1)).toMatchObject({ cmd: "step", n: 20 });
    const ackId = ws.sent.at(-1)!.id as number;
    act(() => {
      ws.emit(telemetry(1, 0.02, [ackId]));
      ws.emit(telemetry(2, 0.04));
    });
    await waitFor(() => expect(screen.getAllByTestId("mb-shape")).toHaveLength(2));
    expect(screen.getByTestId("twin-plot")).toBeTruthy();
    expect(screen.getByTestId("twin-status").textContent).toMatch(/command → telemetry p50/);
    act(() => ws.emit({ type: "error", id: 9, code: "rate_limited", message: "too many commands per second" }));
    expect(screen.getByTestId("twin-error").textContent).toMatch(/rate_limited/);
    fireEvent.click(screen.getByTestId("twin-connect")); // end session
    await waitFor(() => expect(screen.getByTestId("twin-status").textContent).toMatch(/no session/));
  });
});
