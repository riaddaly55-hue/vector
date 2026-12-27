/** The live channel: frames as they come, in the order of the device's clock. Drawing reads it directly. */
import { getToken } from "../api/client";
import type { Way } from "./spec";

export interface Channel { name: string; unit: string; low: number; high: number }
export interface Stats { got: number; missing: number; late: number; again: number; damaged: number; outages: number; longest_ms: number; share: number; dropped: number }
/** time of the device, time here, age, state bits, in order, values */
export type Row = [number, number, number, number, boolean, ...(number | null)[]];
export type Event =
  | { type: "ready" } | { type: "stopped" } | { type: "error" | "gone"; message: string }
  | { type: "channels"; source: string; channels: Channel[] }
  | { type: "pair"; code: string; seconds: number; path: string }
  | { type: "data"; now: number; rows: Row[]; skipped: number; stale: boolean; quiet_ms: number | null; stats: Stats; real?: [number, number] };
export type Command = { cmd: "start"; device: "bench" | "head"; rate_hz: number; link: Way } | { cmd: "link"; link: Way } | { cmd: "machine"; target?: number; load?: number; fault?: string } | { cmd: "pair" } | { cmd: "stop" };

export const WINDOW_S = 20, MOST_ROWS = 120_000, MOST_BACK = 2000;
/** Seconds that a turning rate is trusted for: after that a tag stands still. */
const AHEAD_S = 0.3;
export interface Look { now: number; real: [number, number]; plain: [number, number]; ahead: [number, number] }

/** What came, kept for the drawing (20 s) and for saving (the last 120,000 frames). */
export class Course {
  channels: Channel[] = [];
  source = "";
  rows: Row[] = [];
  looks: Look[] = [];
  now = 0;
  at = 0;
  stale = true;
  quiet = 0;
  skipped = 0;
  stats: Stats | null = null;
  last: Row | null = null;
  private counts: [number, number, number][] = [];

  begin(source: string, channels: Channel[]): void {
    Object.assign(this, { source, channels, rows: [], looks: [], now: 0, at: 0, stale: true, quiet: 0, skipped: 0, stats: null, last: null, counts: [] });
  }
  take(e: Extract<Event, { type: "data" }>, clock: number): void {
    this.now = e.now; this.at = clock; this.stale = e.stale; this.quiet = e.quiet_ms ?? 0; this.stats = e.stats; this.skipped += e.skipped;
    for (const r of e.rows) {
      let i = this.rows.length;
      // a late frame lands near the end; one from far back would make every message slow
      if (i > MOST_BACK && this.rows[i - MOST_BACK]![0] > r[0]) { this.skipped++; continue; }
      if (i && this.rows[i - 1]![0] > r[0]) i = this.from(r[0], true);
      if (i === this.rows.length) { this.rows.push(r); } else this.rows.splice(i, 0, r);
      if (r[4]) this.last = r;
    }
    this.counts.push([e.now, e.stats.got, e.stats.missing]);
    while (this.counts.length > 2 && this.counts[1]![0] < e.now - 10) this.counts.shift();
    if (this.rows.length > MOST_ROWS * 1.1) this.rows.splice(0, this.rows.length - MOST_ROWS);
    if (e.real && this.last) this.look(e.now, e.real);
  }
  private look(now: number, real: [number, number]): void {
    const [y = 0, p = 0, dy = 0, dp = 0] = this.last!.slice(5).map((v) => (typeof v === "number" ? v : 0)), d = Math.min(AHEAD_S, Math.max(0, now - this.last![0]));
    this.looks.push({ now, real, plain: [y, p], ahead: [y + dy * d, p + dp * d] });
    if (this.looks.length > 250) this.looks.splice(0, 50);
  }
  /** First row of the last seconds. */
  from(t: number, after = false): number {
    let a = 0, b = this.rows.length;
    while (a < b) { const m = (a + b) >> 1; if (this.rows[m]![0] < t || (after && this.rows[m]![0] === t)) a = m + 1; else b = m; }
    return a;
  }
  /** Share of frames missing over the last ten seconds, not since the start: a link may have got better or worse. */
  share(): number {
    const a = this.counts[0], b = this.counts[this.counts.length - 1];
    if (!a || !b) return 0;
    const got = b[1] - a[1], missing = Math.max(0, b[2] - a[2]);
    return got + missing ? missing / (got + missing) : this.stale ? 1 : 0;
  }
  /** The time to show at the right edge, running on between two messages. */
  edge(clock: number): number { return this.now + (this.at ? Math.min(0.2, (clock - this.at) / 1000) : 0); }
  /** Root mean square of the angle between a tag and its thing over the last seconds. */
  off(way: "plain" | "ahead", seconds = 5): number | null {
    const l = this.looks.filter((x) => x.now > this.now - seconds);
    return l.length ? Math.sqrt(l.reduce((s, x) => s + (x.real[0] - x[way][0]) ** 2 + (x.real[1] - x[way][1]) ** 2, 0) / l.length) : null;
  }
  csv(): string {
    // names come from the device: never let a table read one as a formula
    const cell = (s: string) => `"${s.replace(/^[=+\-@\t\r]+/, "").replace(/"/g, '""')}"`;
    const head = ["device time s", "received s", "delay above best ms", "state", ...this.channels.map((c) => (c.unit ? `${c.name} (${c.unit})` : c.name))].map(cell).join(",");
    return [head, ...this.rows.map((r) => [r[0], r[1], r[2], r[3], ...r.slice(5).map((v) => v ?? "")].join(","))].join("\n") + "\n";
  }
}

export type Socket = Pick<WebSocket, "send" | "close" | "readyState"> & { onopen: unknown; onmessage: unknown; onclose: unknown };
export const VIEW = "vector.telemetry.v1", DEVICE = "vector.telemetry.device.v1";
export const address = (path: string) => `${window.location.protocol === "https:" ? "wss" : "ws"}://${window.location.host}${path}`;

export class Feed {
  readonly record = new Course();
  private socket: Socket | null = null;
  private waiting: Command[] = [];
  private open = false;
  constructor(private readonly on: (e: Event | { type: "closed" }) => void, private readonly make: (url: string, kinds: string[]) => Socket = (u, k) => new WebSocket(u, k) as Socket) {}
  connect(): void {
    // the token travels as a subprotocol: never in the address, never in logs
    const s = this.make(address("/api/v1/telemetry/ws"), [VIEW, `token.${getToken() ?? ""}`]);
    this.socket = s;
    s.onmessage = (m: MessageEvent) => {
      if (s !== this.socket) return;
      const e = JSON.parse(String(m.data)) as Event;
      if (e.type === "ready") { this.open = true; this.waiting.splice(0).forEach((c) => this.send(c)); }
      if (e.type === "channels") this.record.begin(e.source, e.channels);
      if (e.type === "stopped") this.record.begin("", []);
      if (e.type === "data") this.record.take(e, performance.now());
      this.on(e);
    };
    s.onclose = () => { if (s === this.socket) { this.open = false; this.socket = null; this.record.stale = true; this.on({ type: "closed" }); } };
  }
  send(c: Command): void {
    if (this.open) this.socket?.send(JSON.stringify(c));
    else this.waiting.push(c);
  }
  close(): void { const s = this.socket; this.socket = null; this.open = false; s?.close(); }
}
