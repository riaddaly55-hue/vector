/**
 * Driving dimensions on the model (Directive #5 item A): each one is measured between two points of
 * the geometry it sets, drawn over the 3D view, and follows the joints and the camera. Click a value,
 * type a new one, and the CAD engine rebuilds the design.
 */
import { useEffect, useMemo, useReducer, useState } from "react";
import * as THREE from "three";
import type { StudioRenderer } from "../render3d/StudioRenderer";
import type { Vec3 } from "../render3d/brep";

export interface Dimension {
  param: string;
  link: string;
  from: Vec3;
  to: Vec3;
  /** from the measured points to the dimension line */
  out: Vec3;
  kind: "linear" | "diameter" | "radius";
}
export interface DimensionValue { value: number; min: number; max: number; unit: string; label: string }

const PREFIX = { linear: "", diameter: "Ø ", radius: "R " } as const;
type P = { x: number; y: number };

/** Label positions with at least ``gap`` pixels between neighbours that would overlap. */
export function spread(points: P[], width = 74, gap = 20): P[] {
  const out: P[] = [];
  for (const p of points) {
    const q = { ...p };
    for (let i = 0; i < 12; i++) {
      const hit = out.find((o) => Math.abs(o.x - q.x) < width && Math.abs(o.y - q.y) < gap);
      if (!hit) break;
      q.y = hit.y + gap;
    }
    out.push(q);
  }
  return out;
}

/** A value that turns into an input when clicked: Enter commits, Escape or leaving cancels or commits. */
export function EditableValue({ text, value, spec, onCommit, testId, className, title, report }: {
  text: string; value: number; spec: DimensionValue; onCommit: (v: number) => void; testId?: string; className?: string; title?: string;
  /** hand over values outside the range too: the receiver limits them and says so */
  report?: boolean;
}) {
  const [draft, setDraft] = useState<string | null>(null);
  const commit = () => {
    const v = Number(draft);
    setDraft(null);
    if (draft?.trim() && Number.isFinite(v)) onCommit(report ? v : Math.min(spec.max, Math.max(spec.min, v)));
  };
  if (draft === null) {
    return (
      <button type="button" className={className} data-testid={testId} title={title ?? `${spec.label} [${spec.min}–${spec.max}] ${spec.unit}`} onClick={() => setDraft(String(value))}>
        {text}
      </button>
    );
  }
  return (
    <input
      autoFocus type="number" className="vx-studio-dim-input" min={spec.min} max={spec.max} value={draft} aria-label={spec.label}
      data-testid={testId ? `${testId}-input` : undefined}
      onFocus={(e) => e.target.select()}
      onChange={(e) => setDraft(e.target.value)}
      onBlur={commit}
      onKeyDown={(e) => {
        if (e.key === "Enter") commit();
        else if (e.key === "Escape") { e.stopPropagation(); e.preventDefault(); setDraft(null); }
      }}
    />
  );
}

export function DimensionLayer({ renderer, dims, values, matrices, onCommit, points }: {
  renderer: StudioRenderer | null;
  dims: Dimension[];
  values: Record<string, DimensionValue>;
  /** link name to its matrix in the model frame at the current pose */
  matrices: () => Record<string, THREE.Matrix4>;
  onCommit: (param: string, v: number) => void;
  /** the two measured points, when measuring */
  points: THREE.Vector3[];
}) {
  const [, redraw] = useReducer((n: number) => n + 1, 0);
  useEffect(() => {
    if (!renderer) return;
    renderer.onDraw = redraw;
    renderer.invalidate();
    return () => { renderer.onDraw = null; };
  }, [renderer]);
  const vecs = useMemo(() => dims.map((d) => {
    const a = new THREE.Vector3(...d.from), b = new THREE.Vector3(...d.to), o = new THREE.Vector3(...d.out);
    return { d, a, b, a1: a.clone().add(o), b1: b.clone().add(o) };
  }), [dims]);
  if (!renderer) return null;
  const mats = vecs.length ? matrices() : {};
  const drawn = vecs.flatMap(({ d, a, b, a1, b1 }) => {
    const m = mats[d.link] ?? new THREE.Matrix4();
    const [pa, pb, p1, p2] = [a, b, a1, b1].map((v) => renderer.project(v.clone().applyMatrix4(m)));
    return pa && pb && p1 && p2 && values[d.param] ? [{ d, pa, pb, p1, p2 }] : [];
  });
  const labels = spread(drawn.map(({ p1, p2 }) => ({ x: (p1.x + p2.x) / 2, y: (p1.y + p2.y) / 2 })));
  const mp = points.map((p) => renderer.project(p));
  return (
    <div className="vx-studio-dims" data-testid="studio-dimensions">
      <svg aria-hidden>
        <defs>
          <marker id="vx-dim-arrow" viewBox="0 0 8 8" refX="7" refY="4" markerWidth="7" markerHeight="7" orient="auto-start-reverse"><path d="M0 1 L7 4 L0 7 z" /></marker>
        </defs>
        {drawn.map(({ d, pa, pb, p1, p2 }) => (d.kind === "radius"
          ? <line key={d.param} x1={p1.x} y1={p1.y} x2={pa.x} y2={pa.y} className="vx-dim-line" markerEnd="url(#vx-dim-arrow)" />
          : (
            <g key={d.param}>
              <line x1={pa.x} y1={pa.y} x2={p1.x} y2={p1.y} className="vx-dim-ext" />
              <line x1={pb.x} y1={pb.y} x2={p2.x} y2={p2.y} className="vx-dim-ext" />
              <line x1={p1.x} y1={p1.y} x2={p2.x} y2={p2.y} className="vx-dim-line" markerStart="url(#vx-dim-arrow)" markerEnd="url(#vx-dim-arrow)" />
            </g>
          )))}
        {mp.map((p, i) => p && <circle key={i} cx={p.x} cy={p.y} r={4} className="vx-dim-point" />)}
        {mp[0] && mp[1] && <line x1={mp[0].x} y1={mp[0].y} x2={mp[1].x} y2={mp[1].y} className="vx-dim-measure" />}
      </svg>
      {drawn.map(({ d }, i) => {
        const v = values[d.param]!;
        return (
          <div key={d.param} className="vx-dim-label" style={{ left: labels[i]!.x, top: labels[i]!.y }}>
            <EditableValue text={`${PREFIX[d.kind]}${v.value}`} value={v.value} spec={v} testId={`dim-${d.param}`} report onCommit={(x) => onCommit(d.param, x)} />
          </div>
        );
      })}
      {mp[0] && mp[1] && (
        <div className="vx-dim-label" style={{ left: (mp[0].x + mp[1].x) / 2, top: (mp[0].y + mp[1].y) / 2 }}><strong>{points[0]!.distanceTo(points[1]!).toFixed(2)} mm</strong></div>
      )}
    </div>
  );
}
