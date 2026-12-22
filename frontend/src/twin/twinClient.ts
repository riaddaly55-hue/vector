/**
 * Digital-twin WebSocket client (protocol in docs/twin-api.md). The API token travels as a subprotocol,
 * never in the URL. Every command carries an id; the first telemetry frame that acknowledges it closes the
 * round trip, which is what the panel reports as latency (measured here, in the browser).
 */
import { getToken } from "../api/client";
import { percentile } from "../forge/multibodyMath";

export const TWIN_PROTOCOL = "vector.twin.v1";

export interface TwinJoint {
  name: string;
  type: "hinge" | "slide";
  unit: "deg" | "m";
  range: [number, number] | null;
  initial: number;
}

export interface TwinActuator {
  name: string;
  joint: string;
  kind: "motor" | "position" | "velocity";
  kp: number;
  kv: number;
  ctrlrange: [number, number] | null;
}

export interface TwinGeom {
  body: string;
  type: string;
  size: number[];
}

export interface Loaded {
  type: "loaded";
  model: string;
  joints: TwinJoint[];
  actuators: TwinActuator[];
  geoms: TwinGeom[];
  timestep: number;
  dof: number;
  mass_kg: number;
}

export interface Telemetry {
  type: "telemetry";
  seq: number;
  t: number;
  q: number[];
  qd: number[];
  tau: number[];
  /** largest |torque| since the previous frame */
  tau_max?: number[];
  /** seconds into a followed study, or null */
  follow_s?: number | null;
  ctrl: number[];
  pose: number[];
  running: boolean;
  lag: boolean;
  ack: (number | string | null)[];
}

export type TwinEvent =
  | Loaded
  | Telemetry
  | { type: "ready"; session: string; presets: string[]; limits: Record<string, number>; isolation: Record<string, string>; engines: Record<string, string> }
  | { type: "error"; id?: number | string | null; code: string; message?: string; approval_id?: string | null }
  | { type: "closed" | "bye"; reason?: string };

export type TwinCommand = Record<string, unknown> & { cmd: string };

/** Round-trip and rate statistics over a sliding window. */
export class TwinStats {
  private latencies: number[] = [];
  private frames: number[] = [];
  addLatency(ms: number): void {
    this.latencies.push(ms);
    if (this.latencies.length > 200) this.latencies.shift();
  }
  addFrame(now: number): void {
    this.frames.push(now);
    while (this.frames.length && now - this.frames[0]! > 2000) this.frames.shift();
  }
  get p50(): number | null {
    return percentile(this.latencies, 50);
  }
  get p95(): number | null {
    return percentile(this.latencies, 95);
  }
  get samples(): number {
    return this.latencies.length;
  }
  /** Telemetry frames per second over the last two seconds. */
  rate(now: number): number {
    const recent = this.frames.filter((f) => now - f <= 2000);
    if (recent.length < 2) return 0;
    return (recent.length - 1) / ((recent[recent.length - 1]! - recent[0]!) / 1000 || 1);
  }
}

export class TwinClient {
  private ws: WebSocket | null = null;
  private next = 1;
  private pending = new Map<number, number>();
  readonly stats = new TwinStats();

  constructor(
    private onEvent: (e: TwinEvent) => void,
    private onState: (open: boolean) => void,
    private clock: () => number = () => performance.now(),
  ) {}

  connect(): boolean {
    const token = getToken();
    if (!token) return false;
    const scheme = window.location.protocol === "https:" ? "wss" : "ws";
    const ws = new WebSocket(`${scheme}://${window.location.host}/api/v1/twin/ws`, [TWIN_PROTOCOL, `token.${token}`]);
    this.ws = ws;
    ws.onopen = () => this.onState(true);
    ws.onclose = () => {
      this.onState(false);
      this.ws = null;
    };
    ws.onmessage = (m) => this.receive(String(m.data));
    return true;
  }

  receive(text: string): void {
    let e: TwinEvent;
    try {
      e = JSON.parse(text) as TwinEvent;
    } catch {
      return;
    }
    if (e.type === "telemetry") {
      const now = this.clock();
      this.stats.addFrame(now);
      for (const id of e.ack) {
        if (typeof id !== "number") continue;
        const start = this.pending.get(id);
        if (start !== undefined) {
          this.stats.addLatency(now - start);
          this.pending.delete(id);
        }
      }
    }
    this.onEvent(e);
  }

  send(command: TwinCommand): number | null {
    if (!this.ws || this.ws.readyState !== WebSocket.OPEN) return null;
    const id = this.next++;
    this.pending.set(id, this.clock());
    if (this.pending.size > 500) this.pending.delete(this.pending.keys().next().value as number);
    this.ws.send(JSON.stringify({ ...command, id }));
    return id;
  }

  close(): void {
    this.ws?.close();
    this.ws = null;
  }
}

/** The slider range for a joint's control: servo targets within the joint range, speeds and torques bounded. */
export function controlRange(j: TwinJoint, a: TwinActuator | undefined): [number, number] {
  if (a?.ctrlrange) return a.ctrlrange;
  if (a?.kind === "velocity") return j.unit === "deg" ? [-720, 720] : [-1, 1];
  if (a?.kind === "motor") return [-10, 10];
  if (j.range) return j.range;
  return j.unit === "deg" ? [-180, 180] : [-0.5, 0.5];
}
