import type { Capability } from "../../api/types";

export interface GNode {
  id: string;
  name: string;
  x: number;
  y: number;
  degree: number;
}
export interface GEdge {
  a: number;
  b: number;
}

/** Deterministic force-directed layout of the capability dependency graph, in [0,1]². */
export function layoutCapabilityGraph(items: Capability[], iterations = 260, aspect = 2.9): { nodes: GNode[]; edges: GEdge[] } {
  const linked = new Set<string>();
  for (const c of items) {
    for (const d of c.depends_on ?? []) {
      linked.add(c.id);
      linked.add(d);
    }
  }
  const pool = items.filter((c) => linked.has(c.id));
  const links: [string, string][] = [];
  for (const c of pool) for (const d of c.depends_on ?? []) links.push([c.id, d]);
  return layoutGraph(pool, links, iterations, aspect);
}

/** Deterministic force-directed layout of any graph, in [0,1]²; links to unknown ids are dropped. */
export function layoutGraph(
  pool: { id: string; name: string }[],
  links: [string, string][],
  iterations = 260,
  aspect = 2.9,
): { nodes: GNode[]; edges: GEdge[] } {
  const index = new Map(pool.map((c, i) => [c.id, i]));
  const edges: GEdge[] = [];
  for (const [src, dst] of links) {
    const a = index.get(src);
    const b = index.get(dst);
    if (a !== undefined && b !== undefined && a !== b) edges.push({ a, b });
  }
  const n = pool.length;
  // Seeded positions on a golden-angle spiral: stable between renders and test runs.
  const nodes: GNode[] = pool.map((c, i) => {
    const r = Math.sqrt((i + 0.5) / Math.max(1, n)) * 0.45;
    const a = i * 2.39996;
    return { id: c.id, name: c.name, x: (0.5 + r * Math.cos(a)) * aspect, y: 0.5 + r * Math.sin(a), degree: 0 };
  });
  for (const e of edges) {
    nodes[e.a]!.degree++;
    nodes[e.b]!.degree++;
  }
  const k = Math.sqrt(aspect / Math.max(1, n)) * 1.1;
  for (let it = 0; it < iterations; it++) {
    const temp = 0.05 * (1 - it / iterations) + 0.002;
    const dx = new Float64Array(n);
    const dy = new Float64Array(n);
    for (let i = 0; i < n; i++) {
      for (let j = i + 1; j < n; j++) {
        let x = nodes[i]!.x - nodes[j]!.x;
        let y = nodes[i]!.y - nodes[j]!.y;
        const d2 = Math.max(1e-4, x * x + y * y);
        const f = (k * k) / d2;
        x *= f;
        y *= f;
        dx[i]! += x; dy[i]! += y; dx[j]! -= x; dy[j]! -= y;
      }
    }
    for (const e of edges) {
      const A = nodes[e.a]!;
      const B = nodes[e.b]!;
      const x = A.x - B.x;
      const y = A.y - B.y;
      const d = Math.max(1e-3, Math.hypot(x, y));
      const f = d / k;
      dx[e.a]! -= x * f; dy[e.a]! -= y * f; dx[e.b]! += x * f; dy[e.b]! += y * f;
    }
    for (let i = 0; i < n; i++) {
      // gentle pull to the centre keeps disconnected parts in frame
      dx[i]! += (aspect / 2 - nodes[i]!.x) * 0.04;
      dy[i]! += (0.5 - nodes[i]!.y) * 0.05;
      const d = Math.max(1e-6, Math.hypot(dx[i]!, dy[i]!));
      nodes[i]!.x += (dx[i]! / d) * Math.min(d, temp);
      nodes[i]!.y += (dy[i]! / d) * Math.min(d, temp);
    }
  }
  // normalise into the unit square
  const xs = nodes.map((p) => p.x);
  const ys = nodes.map((p) => p.y);
  const [x0, x1, y0, y1] = [Math.min(...xs), Math.max(...xs), Math.min(...ys), Math.max(...ys)];
  for (const p of nodes) {
    p.x = x1 > x0 ? (p.x - x0) / (x1 - x0) : 0.5;
    p.y = y1 > y0 ? (p.y - y0) / (y1 - y0) : 0.5;
  }
  return { nodes, edges };
}
