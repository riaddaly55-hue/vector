/** What an experiment is made of, the worked generic examples, and what is sent for them. */
export type Kind = "sweep" | "map" | "sensitivity" | "scatter" | "best" | "limits" | "reduced";
export const KINDS: Kind[] = ["sweep", "map", "sensitivity", "scatter", "best", "limits", "reduced"];
export const GOALS = ["least", "most", "target"] as const;
export interface Factor { name: string; low: string; high: string }
export interface Output { name: string; least: string; most: string }
export interface Setup { model: string; end: string; tool: string; args: string; kind: Kind; factors: Factor[]; outputs: Output[]; goal: (typeof GOALS)[number]; target: string; seconds: string }
export interface Run { id: string; tool: string; data: Record<string, any>; text: string } // eslint-disable-line @typescript-eslint/no-explicit-any
export type Any = Record<string, any>; // eslint-disable-line @typescript-eslint/no-explicit-any

const f = (name: string, low: number, high: number): Factor => ({ name, low: String(low), high: String(high) });
const o = (name: string, least = "", most = ""): Output => ({ name, least, most });
const base: Setup = { model: "", end: "10", tool: "", args: "", kind: "sweep", factors: [], outputs: [], goal: "least", target: "0", seconds: "60" };

/** Calculations of VECTOR that can be experimented on here with a ready example. Any other R0 calculation can be typed. */
export const EXAMPLES: Record<string, Setup> = {
  beam: { ...base, kind: "map", model: "F = 100 [N]\nL = 2 [m]\nE = 2.1e11 [Pa]\nb = 0.03 [m]\nh = 0.05 [m]\nI = b*h^3/12\nbend = 1000*F*L^3/(3*E*I) [mm]\nstress = F*L*h/2/I/1e6 [MPa]\nmass = 7850*b*h*L [kg]", factors: [f("b", 0.01, 0.06), f("h", 0.03, 0.08)], outputs: [o("bend", "", "4"), o("mass")] },
  spring: { ...base, end: "12", model: "m = 2 [kg]\nk = 50 [N/m]\nc = 3 [N·s/m]\ndx/dt = v\ndv/dt = (-k*x - c*v)/m\nx(0) = 0.1\nv(0) = 0", factors: [f("c", 0.5, 25)], outputs: [o("x.least")] },
  epidemic: { ...base, kind: "sensitivity", end: "160", seconds: "15", model: "contact = 0.3\nheal = 0.1\nstart = 0.001\ndS/dt = -contact*S*I\ndI/dt = contact*S*I - heal*I\nS(0) = 1 - start\nI(0) = start", factors: [f("contact", 0.2, 0.5), f("heal", 0.05, 0.15), f("start", 0.0001, 0.01)], outputs: [o("I.most")] },
  reaction: { ...base, kind: "best", end: "60", model: "T = 330 [K]\nR = 8.314462618 [J/(mol*K)]\nca0 = 1 [mol/L]\nk1 = 2e6*exp(-50000/(R*T))\nk2 = 8e10*exp(-85000/(R*T))\ndA/dt = -k1*A\ndB/dt = k1*A - k2*B\nA(0) = ca0\nB(0) = 0", factors: [f("T", 290, 380)], outputs: [o("B")], goal: "most" },
  heater: { ...base, kind: "scatter", model: "P = 60 [W]\nR0 = 0.8 [K/W]\nroom = 22 [°C]\nfan = 1.0\nchip = room + P*R0/fan^0.6 [°C]", factors: [f("P", 50, 70), f("R0", 0.7, 0.95), f("room", 18, 30), f("fan", 0.8, 1.1)], outputs: [o("chip", "", "85")] },
  gears: { ...base, kind: "limits", tool: "actuator.gear_pair", args: '{"z1": 20, "z2": 60, "module_mm": 3, "face_width_mm": 30, "torque_nm": 120, "rpm": 1450}', factors: [f("torque_nm", 20, 400), f("face_width_mm", 10, 60), f("module_mm", 2, 5)], outputs: [o("min_safety", "1.1", "")] },
  rotor: { ...base, kind: "reduced", tool: "flight.hover", args: '{"mass_kg": 2, "diameter_m": 0.4}', factors: [f("mass_kg", 1, 4), f("diameter_m", 0.25, 0.6)], outputs: [o("electrical_power_w")] },
};

/** Names of the numbers given in a model: "F = 100 [N]". */
export function given(model: string): Record<string, number> {
  const out: Record<string, number> = {};
  for (const row of model.split("\n")) {
    const m = /^\s*([A-Za-z_]\w*)\s*=\s*([-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?)\s*(?:\[[^\]]*\]\s*)?(?:#.*)?$/.exec(row);
    if (m) out[m[1]!] = Number(m[2]);
  }
  return out;
}
/** Numbers inside the arguments of a calculation, by path. */
export function paths(x: unknown, at = ""): Record<string, number> {
  if (typeof x === "number") return at ? { [at]: x } : {};
  if (x && typeof x === "object") return Object.assign({}, ...Object.entries(x).map(([k, v]) => paths(v, at ? `${at}.${k}` : k))) as Record<string, number>;
  return {};
}
export function known(s: Setup): Record<string, number> {
  if (!s.tool) return given(s.model);
  try { return paths(JSON.parse(s.args || "{}")); } catch { return {}; }
}
/** Results a model gives, before it has run: calculated names, and end, most and least of what changes in time. */
export function results(model: string): string[] {
  const names: string[] = [], g = given(model);
  for (const row of model.split("\n")) {
    const r = /^\s*d([A-Za-z_]\w*)\s*\/\s*dt\s*=/.exec(row), v = /^\s*([A-Za-z_]\w*)\s*=/.exec(row);
    if (r) names.push(r[1]!, `${r[1]}.most`, `${r[1]}.least`);
    else if (v && !(v[1]! in g)) names.push(v[1]!);
  }
  return names;
}

const num = (v: string) => { const n = Number(v); if (v.trim() === "" || !Number.isFinite(n)) throw new Error(v.trim() || "–"); return n; };
export function target(s: Setup): Any {
  if (!s.tool) return { model: s.model, end: num(s.end) };
  let args: unknown;
  try { args = JSON.parse(s.args || "{}"); } catch { throw new Error("JSON"); }
  return { tool: s.tool.trim(), args };
}
export function study(s: Setup): Any {
  return {
    ...target(s), kind: s.kind, seconds: num(s.seconds), goal: s.goal, target: num(s.target || "0"),
    factors: s.factors.map((x) => ({ name: x.name, low: num(x.low), high: num(x.high) })),
    outputs: s.outputs.filter((x) => x.name.trim()).map((x) => ({ name: x.name.trim(), ...(x.least.trim() ? { least: num(x.least) } : {}), ...(x.most.trim() ? { most: num(x.most) } : {}) })),
  };
}
export const STAGES = ["idea", "research", "formalization", "model", "simulation", "analysis", "validation", "documentation"] as const;
export const SOURCE_KINDS = ["paper", "textbook", "datasheet", "standard", "dataset", "benchmark", "manufacturer", "note"] as const;
