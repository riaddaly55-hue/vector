/** The circuit diagram of a simulated circuit, with the current through every part. */
import type { ReactNode } from "react";
import { drawing, leads, type PartRow, type Placed } from "./schematicMath";

export interface Stress { name: string; amps: number; amps_rms: number; watts: number; limits: { what: string; value: number; limit: number; unit: string; ok: boolean }[] }
export function si(v: number, unit: string): string {
  const a = Math.abs(v), [k, s] = a >= 1e6 ? [1e6, "M"] : a >= 1e3 ? [1e3, "k"] : a >= 1 || a < 1e-12 ? [1, ""] : a >= 1e-3 ? [1e-3, "m"] : a >= 1e-6 ? [1e-6, "µ"] : [1e-9, "n"];
  return `${Number((v / k).toPrecision(3))} ${s}${unit}`;
}
const H = 20; // half height of a symbol

function symbol(p: Placed): ReactNode {
  const zig = "M0,-20 l0,3 l7,3 l-14,5 l14,6 l-14,6 l14,6 l-14,5 l7,3 l0,3";
  switch (p.kind) {
    case "R": return <path d={zig} />;
    case "C": return <><path d="M0,-20 V-4 M0,20 V4" /><path className="thick" d="M-13,-4 H13 M-13,4 H13" /></>;
    case "L": return <path d="M0,-20 a5,5 0 0 1 0,10 a5,5 0 0 1 0,10 a5,5 0 0 1 0,10 a5,5 0 0 1 0,10" />;
    case "D": return <><path d="M0,-20 V20" /><path className="fill" d="M-10,-9 H10 L0,8 Z" /><path className="thick" d="M-10,8 H10" />{/led/i.test(p.label) && <path d="M12,-4 l9,-6 m-4,-1 l4,1 l-1,4 M12,5 l9,-6 m-4,-1 l4,1 l-1,4" />}</>;
    case "V": return <><circle r="15" /><path d="M0,-20 V-15 M0,20 V15 M-4,-7 h8 M0,-11 v8 M-4,8 h8" /></>;
    case "I": return <><circle r="15" /><path d="M0,-20 V-15 M0,20 V15 M0,-9 V9 M-4,4 L0,9 L4,4" /></>;
    case "S": return <><path d="M0,-20 V-9 M0,20 V9 M0,9 L11,-8" /><circle r="2" cy="-9" /><circle r="2" cy="9" /></>;
    case "Q": return <><circle r="17" /><path className="thick" d="M-6,-10 V10" /><path d="M-30,0 H-6 M-6,-5 L0,-14 V-20 M-6,5 L0,14 V20" /><path className="fill" d="M0,14 l-6,-3 l5,-4 Z" /></>;
    case "M": return <><circle r="17" /><path className="thick" d="M-4,-11 V-5 M-4,-3 V3 M-4,5 V11" /><path d="M-30,0 H-9 M-9,-9 V9 M-4,-8 H0 V-20 M-4,8 H0 V20 M-4,0 H0 V8" /></>;
    case "U": return <><path className="fill" d="M0,-20 L22,20 H-22 Z" /><path d="M-14,14 h7 M8,14 h7 M11.5,10.5 v7" /></>;
    default: return null;
  }
}

export function Schematic({ parts, level, stress, output }: { parts: PartRow[]; level: Record<string, number>; stress: Stress[]; output: string }) {
  const d = drawing(parts, level), of = new Map(stress.map((s) => [s.name, s]));
  return (
    <svg className="vx-el-plan" viewBox={`0 0 ${d.width} ${d.height}`} style={{ maxWidth: d.width * 1.5, minWidth: Math.min(d.width * 0.6, 900) }} role="img" aria-label="circuit" data-testid="el-plan" direction="ltr">
      {d.rails.map((r) => <g key={r.node} className={r.node === output ? "rail out" : "rail"}>
        <path d={`M${Math.max(8, r.x0 - 34)},${r.y} H${r.x1}`} />
        <text x={Math.max(8, r.x0 - 34)} y={r.y - 6}>{r.node === "0" ? "0 ⏚" : r.node}</text>
      </g>)}
      {d.dots.map(([x, y]) => <circle key={`${x},${y}`} className="dot" cx={x} cy={y} r="2.6" />)}
      {d.parts.map((p) => {
        const at = leads(p), s = of.get(p.name), bad = s?.limits.some((l) => !l.ok), three = p.kind === "Q" || p.kind === "M";
        const top = p.down ? 0 : three ? 2 : 1, low = p.down ? (three ? 2 : 1) : 0;
        return <g key={p.name} className="part" data-bad={bad || undefined}>
          <title>{[`${p.name} ${p.label}`, s && `${si(s.amps_rms, "A")} rms, ${si(s.watts, "W")}`, ...(s?.limits ?? []).map((l) => `${l.what} ${si(l.value, l.unit)} / ${si(l.limit, l.unit)}`)].filter(Boolean).join("\n")}</title>
          {p.kind === "U" ? <>
            <path d={p.y[0]! < p.at ? `M${p.x},${p.y[0]} V${p.at - H}` : `M${p.x},${p.y[0]} V${p.at + H}`} />
            {[1, 2].map((k) => <path key={k} d={`M${p.x + (k === 1 ? 11 : -11)},${p.at + (p.down ? H : -H)} v${p.down ? 7 : -7} H${at[k]} V${p.y[k]}`} />)}
          </> : <path d={`M${p.x},${p.y[top]} V${p.at - H} M${p.x},${p.at + H} V${p.y[low]}`} />}
          {three && <path d={`M${at[1]},${p.at} V${p.y[1]}`} />}
          <g transform={`translate(${p.x} ${p.at})${p.down ? "" : " scale(1 -1)"}`}>{symbol(p)}</g>
          <text x={p.x + 24} y={p.at - 8} className="name">{p.name}</text>
          <text x={p.x + 24} y={p.at + 5}>{p.label}</text>
          {s && <text x={p.x + 24} y={p.at + 18} className="amps">{si(Math.abs(s.amps_rms), "A")}</text>}
        </g>;
      })}
    </svg>
  );
}
