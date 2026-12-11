import { useId, useMemo } from "react";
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
  const glow = `vx-node-glow-${useId().replace(/:/g, "")}`;
  const maxDeg = Math.max(1, ...nodes.map((n) => n.degree));
  const hubs = new Set([...nodes].sort((a, b) => b.degree - a.degree).slice(0, 2).map((n) => n.id));
  const px = (n: GNode) => pad + n.x * (width - 2 * pad);
  const py = (n: GNode) => pad + n.y * (height - 2 * pad);
  return (
    <svg className="vx-graph" viewBox={`0 0 ${width} ${height}`} width={width} height={height}>
      <defs>
        <radialGradient id={glow}>
          <stop offset="0" className="vx-graph-halo-in" />
          <stop offset="1" className="vx-graph-halo-out" />
        </radialGradient>
      </defs>
      <g className="vx-graph-edges">
        {/* connection lines draw themselves from their source node when the graph is revealed */}
        {edges.map((e, i) => (
          <line key={i} data-motion="edge" x1={px(nodes[e.a]!)} y1={py(nodes[e.a]!)} x2={px(nodes[e.b]!)} y2={py(nodes[e.b]!)} />
        ))}
      </g>
      {nodes.map((n) => {
        const w = n.degree / maxDeg;
        const r = 1.8 + w * 3.4;
        const hub = hubs.has(n.id);
        return (
          <g key={n.id} data-motion="node">
            <title>{n.name}</title>
            {hub && <circle cx={px(n)} cy={py(n)} r={r * 3.2} fill={`url(#${glow})`} />}
            <circle cx={px(n)} cy={py(n)} r={r} className={hub ? "vx-graph-hub" : "vx-graph-node"} fillOpacity={hub ? 1 : 0.35 + w * 0.5} />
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
      from="end"
      order={4}
      action={
        <button className="vx-icon-btn" data-icon="expand" onClick={onExpand} aria-label={t("graph.expand")} title={t("graph.expand")} disabled={!graph}>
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
