/**
 * Knowledge graph of one research (ADR-0032): its sources, the works they are copies of, the
 * concepts of its question, its evidence and analysis, and — within the same project — other
 * researches that share a work or a concept. The graph is derived from the research records on
 * the gateway; every edge names the rule that produced it.
 *
 * Kinds are told apart by shape (and named in the legend and the details), never by colour alone:
 * the brand palette is a single warm hue.
 */
import { useMemo, useState } from "react";
import { layoutGraph } from "../components/panels/graphLayout";
import { useI18n } from "../i18n/I18n";
import type { GraphEdge, GraphNode, ResearchGraphView } from "./api";

export const KINDS = ["research", "source", "work", "concept", "evidence", "claim", "contradiction", "hypothesis"] as const;
type Kind = (typeof KINDS)[number];

const W = 720;
const H = 420;
const PAD = 26;

/** the mark of a node kind, centred on (x, y) */
function Mark({ kind, x, y, r }: { kind: string; x: number; y: number; r: number }) {
  switch (kind) {
    case "research":
      return <circle cx={x} cy={y} r={r + 3} className="vx-kg-research" />;
    case "source":
      return <rect x={x - r} y={y - r} width={2 * r} height={2 * r} className="vx-kg-source" />;
    case "work":
      return <polygon points={`${x},${y - r - 1} ${x + r + 1},${y} ${x},${y + r + 1} ${x - r - 1},${y}`} className="vx-kg-work" />;
    case "concept":
      return <circle cx={x} cy={y} r={r} className="vx-kg-concept" />;
    case "evidence":
      return <circle cx={x} cy={y} r={Math.max(2, r - 2)} className="vx-kg-evidence" />;
    default: // claim, contradiction, hypothesis
      return <polygon points={`${x},${y - r} ${x + r},${y + r} ${x - r},${y + r}`} className={`vx-kg-analysis vx-kg-${kind}`} />;
  }
}

/** the translated name of a node kind (an unknown kind shows as is) */
function useKindName(): (k: string) => string {
  const { t } = useI18n();
  return (k) => ((KINDS as readonly string[]).includes(k) ? t(`rs.kind_${k as Kind}`) : k);
}

const recordId = (n: GraphNode) => (n.record_ref ? n.record_ref.split(":").slice(1).join(":") : null);

export function ResearchGraph({
  graph,
  onOpenSource,
  onOpenEvidence,
  onOpenResearch,
}: {
  graph: ResearchGraphView;
  onOpenSource: (sourceId: string) => void;
  onOpenEvidence: (evidenceId: string) => void;
  onOpenResearch: (researchId: string) => void;
}) {
  const { t } = useI18n();
  const kindName = useKindName();
  const present = useMemo(() => KINDS.filter((k) => graph.nodes.some((n) => n.kind === k)), [graph]);
  // evidence is the most numerous kind: shown on request so the structure stays readable
  const [hidden, setHidden] = useState<Set<Kind>>(() => new Set(graph.nodes.length > 60 ? (["evidence"] as Kind[]) : []));
  const [picked, setPicked] = useState<string | null>(null);

  const visible = useMemo(() => graph.nodes.filter((n) => !hidden.has(n.kind as Kind)), [graph, hidden]);
  const layout = useMemo(() => {
    const links = graph.edges.map((e) => [e.src, e.dst] as [string, string]);
    // the force layout is O(n²) per step: fewer steps for big graphs
    const steps = visible.length > 200 ? 90 : 220;
    return layoutGraph(
      visible.map((n) => ({ id: n.id, name: n.label })),
      links,
      steps,
      W / H,
    );
  }, [graph, visible]);
  const byId = useMemo(() => new Map(graph.nodes.map((n) => [n.id, n])), [graph]);
  const sel = picked ? byId.get(picked) ?? null : null;
  const selEdges: GraphEdge[] = sel ? graph.edges.filter((e) => e.src === sel.id || e.dst === sel.id) : [];
  const px = (x: number) => PAD + x * (W - 2 * PAD);
  const py = (y: number) => PAD + y * (H - 2 * PAD);
  const own = (n: GraphNode) => n.origin === graph.research_id;

  const toggle = (k: Kind) =>
    setHidden((h) => {
      const next = new Set(h);
      if (next.has(k)) next.delete(k);
      else next.add(k);
      return next;
    });

  if (!graph.nodes.length) return <p className="vx-ms-dim">{t("rs.graph_empty")}</p>;

  return (
    <div className="vx-kg" data-testid="research-graph">
      <p className="vx-ms-dim">{t("rs.graph_note")}</p>
      <div className="vx-kg-legend" role="group" aria-label={t("rs.graph_kinds")}>
        {present.map((k) => (
          <button
            key={k}
            type="button"
            aria-pressed={!hidden.has(k)}
            data-testid={`research-graph-kind-${k}`}
            onClick={() => toggle(k)}
          >
            <svg width="14" height="14" viewBox="0 0 14 14" aria-hidden="true">
              <Mark kind={k} x={7} y={7} r={4} />
            </svg>
            {t(`rs.kind_${k}`)} ({graph.nodes.filter((n) => n.kind === k).length})
          </button>
        ))}
      </div>
      {graph.linked_research.length > 0 && (
        <p data-testid="research-graph-linked">
          {t("rs.graph_linked")} {graph.linked_research.length}
        </p>
      )}
      {graph.truncated && <p className="vx-ms-dim">{t("rs.graph_truncated")}</p>}
      <svg className="vx-kg-svg" viewBox={`0 0 ${W} ${H}`} role="img" aria-label={t("rs.tab_graph")}>
        <g className="vx-kg-edges">
          {layout.edges.map((e, i) => {
            const a = layout.nodes[e.a]!;
            const b = layout.nodes[e.b]!;
            const lit = picked != null && (a.id === picked || b.id === picked);
            return <line key={i} x1={px(a.x)} y1={py(a.y)} x2={px(b.x)} y2={py(b.y)} className={lit ? "vx-kg-lit" : undefined} />;
          })}
        </g>
        {layout.nodes.map((p) => {
          const n = byId.get(p.id)!;
          const r = 3 + Math.min(5, Math.sqrt(p.degree));
          const named = n.kind === "research" || n.kind === "work" || (n.kind === "concept" && p.degree > 1);
          return (
            <g
              key={p.id}
              role="button"
              tabIndex={0}
              aria-label={`${kindName(n.kind)}: ${n.label}`}
              aria-pressed={picked === p.id}
              data-testid="research-graph-node"
              data-kind={n.kind}
              className={`vx-kg-node${own(n) || n.shared ? "" : " vx-kg-far"}${picked === p.id ? " vx-kg-picked" : ""}`}
              onClick={() => setPicked(p.id === picked ? null : p.id)}
              onKeyDown={(ev) => {
                if (ev.key === "Enter" || ev.key === " ") {
                  ev.preventDefault();
                  setPicked(p.id === picked ? null : p.id);
                }
              }}
            >
              <title>{n.label}</title>
              {/* a hit target larger than the mark */}
              <circle cx={px(p.x)} cy={py(p.y)} r={r + 6} className="vx-kg-hit" />
              <Mark kind={n.kind} x={px(p.x)} y={py(p.y)} r={r} />
              {named && (
                // labels on the right third go to the left of their node so they stay inside the view
                <text
                  x={p.x > 0.66 ? px(p.x) - r - 5 : px(p.x) + r + 5}
                  y={py(p.y) + 4}
                  textAnchor={p.x > 0.66 ? "end" : "start"}
                  className="vx-kg-label"
                >
                  {n.label.length > 36 ? `${n.label.slice(0, 35)}…` : n.label}
                </text>
              )}
            </g>
          );
        })}
      </svg>
      {sel && (
        <section className="vx-kg-detail" data-testid="research-graph-detail">
          <h4>
            {kindName(sel.kind)}: {sel.label}
          </h4>
          {!own(sel) && !sel.shared && <p className="vx-ms-dim">{t("rs.graph_other_research")}</p>}
          <dl className="vx-rs-dl">
            {Object.entries(sel.props ?? {})
              .filter(([, v]) => v != null && v !== "" && typeof v !== "object")
              .map(([k, v]) => (
                <div key={k} style={{ display: "contents" }}>
                  <dt>{k}</dt>
                  <dd>{String(v)}</dd>
                </div>
              ))}
          </dl>
          <div className="vx-rs-row">
            {sel.kind === "source" && own(sel) && recordId(sel) && (
              <button type="button" data-testid="research-graph-open-source" onClick={() => onOpenSource(recordId(sel)!)}>
                {t("rs.graph_open_source")}
              </button>
            )}
            {sel.kind === "evidence" && own(sel) && recordId(sel) && (
              <button type="button" data-testid="research-graph-open-evidence" onClick={() => onOpenEvidence(recordId(sel)!)}>
                {t("rs.graph_open_evidence")}
              </button>
            )}
            {sel.kind === "research" && sel.origin && sel.origin !== graph.research_id && (
              <button type="button" data-testid="research-graph-open-research" onClick={() => onOpenResearch(sel.origin!)}>
                {t("rs.graph_open_research")}
              </button>
            )}
          </div>
          <h4>{t("rs.graph_links")}</h4>
          <ul className="vx-kg-edges-list" data-testid="research-graph-links">
            {selEdges.map((e) => {
              const other = byId.get(e.src === sel.id ? e.dst : e.src);
              return (
                <li key={e.id}>
                  <code>{e.kind}</code> {e.src === sel.id ? "→" : "←"} {other ? `${kindName(other.kind)}: ${other.label}` : "?"}{" "}
                  <span className="vx-ms-dim">({e.basis})</span>
                </li>
              );
            })}
          </ul>
        </section>
      )}
    </div>
  );
}
