import { useMemo } from "react";
import type { CapabilitiesResponse } from "../../api/types";
import { useI18n } from "../../i18n/I18n";
import { ICON } from "../../theme/tokens";
import { IconExpand } from "../icons";
import { layoutCapabilityGraph, type GEdge, type GNode } from "./graphLayout";
import { Panel } from "./Panel";

const BOX = { left: 1152, top: 467, width: 410, height: 183 };

export function GraphSvg({ nodes, edges, width, height, pad, labels }: {
  nodes: GNode[]; edges: GEdge[]; width: number; height: number; pad: number; labels?: boolean;
}) {
  const maxDeg = Math.max(1, ...nodes.map((n) => n.degree));
  const hubs = new Set([...nodes].sort((a, b) => b.degree - a.degree).slice(0, 2).map((n) => n.id));
  const px = (n: GNode) => pad + n.x * (width - 2 * pad);
  const py = (n: GNode) => pad + n.y * (height - 2 * pad);
  return (
    <svg className="vx-graph" viewBox={`0 0 ${width} ${height}`} width={width} height={height}>
      <defs>
        <radialGradient id="vxNodeGlow">
          <stop offset="0" stopColor="#bff6ff" stopOpacity=".9" />
          <stop offset="1" stopColor="#5fe3f2" stopOpacity="0" />
        </radialGradient>
      </defs>
      <g stroke="#6fd9e6" strokeOpacity=".32" strokeWidth=".9">
        {edges.map((e, i) => (
          <line key={i} x1={px(nodes[e.a]!)} y1={py(nodes[e.a]!)} x2={px(nodes[e.b]!)} y2={py(nodes[e.b]!)} />
        ))}
      </g>
      {nodes.map((n) => {
        const w = n.degree / maxDeg;
        const r = 1.8 + w * 3.4;
        const hub = hubs.has(n.id);
        return (
          <g key={n.id}>
            <title>{n.name}</title>
            {hub && <circle cx={px(n)} cy={py(n)} r={r * 3.2} fill="url(#vxNodeGlow)" />}
            <circle cx={px(n)} cy={py(n)} r={r} fill={hub ? "#f2feff" : "#7fd0dc"} fillOpacity={hub ? 1 : 0.35 + w * 0.5} />
            {labels && (
              <text x={px(n) + r + 4} y={py(n) + 4} className="vx-graph-label">{n.name}</text>
            )}
          </g>
        );
      })}
    </svg>
  );
}

/** Capability dependency graph from the backend registry (the knowledge-graph engine is planned). */
export function KnowledgeGraphPanel({ data, onExpand }: { data: CapabilitiesResponse | null; onExpand: () => void }) {
  const { t } = useI18n();
  const graph = useMemo(() => (data ? layoutCapabilityGraph(data.items) : null), [data]);
  return (
    <Panel
      title={t("panel.knowledge")}
      box={BOX}
      testId="knowledge-panel"
      action={
        <button className="vx-icon-btn" onClick={onExpand} aria-label={t("graph.expand")} title={t("graph.expand")} disabled={!graph}>
          <IconExpand size={ICON.expand.size} strokeWidth={ICON.expand.stroke} />
        </button>
      }
    >
      <div className="vx-graph-wrap" title={t("graph.hint")}>
        {graph && <GraphSvg nodes={graph.nodes} edges={graph.edges} width={370} height={128} pad={10} />}
      </div>
    </Panel>
  );
}
