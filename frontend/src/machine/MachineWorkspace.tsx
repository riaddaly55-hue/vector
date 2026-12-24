/** Machine lab (Directive #4): a robot arm designed in one go (``machine.arm``) and the systems of any
 * machine (``system.*``): loops, battery, heat, failures, reliability, stopping. All through Guardian. */
import { lazy, Suspense } from "react";
import { useI18n } from "../i18n/I18n";
import type { MessageKey } from "../i18n/messages";
import { LabWorkspace, type Lab, type Result } from "../lab/LabWorkspace";
import "../testlab/testlab.css";
import { ArmView, Checks, Progress, type Arm } from "./ArmView";
import { bodyOf, HEADS, MODES, plots, SHARE, SPEC, type Mode } from "./spec";

const PathsView = lazy(() => import("../forge/PathsView"));
const WORKSHOP: readonly Mode[] = ["slice", "mill"];
type Cell = string | number | boolean | null | undefined;
function Table({ id, heads, rows }: { id: string; heads: string[]; rows: { cells: Cell[]; bad?: boolean }[] }) {
  const { t } = useI18n();
  return (
    <div className="vx-mc-scroll"><table className="vx-fz-table" data-testid={`mc-${id}`}>
      <thead><tr>{heads.map((h) => <th key={h}>{t(`mc.t.${h}` as MessageKey)}</th>)}</tr></thead>
      <tbody>{rows.map((r, i) => <tr key={i} data-bad={r.bad || undefined}>{r.cells.map((c, j) => <td key={j}>{typeof c === "number" ? Number(c.toPrecision(3)) : c}</td>)}</tr>)}</tbody>
    </table></div>
  );
}
type Row = Record<string, Cell>;
const rows = (r: Result, key: string) => (r.data[key] ?? []) as Row[];

/** Failure modes and fault trees are tables, the main thing in the middle. */
function Stage({ m, r }: { m: Mode; r: Result }) {
  if (m === "arm") return <ArmView data={r.data as unknown as Arm} checks={false} />;
  if (WORKSHOP.includes(m)) return <Suspense fallback={null}><PathsView key={String(r.data.job)} job={String(r.data.job)} /></Suspense>;
  if (m === "failures") return <Table id="failures" heads={["part", "mode", "effect", "cause", "severity", "occurrence", "detection", "rpn", "action"]}
    rows={rows(r, "rows").map((x) => ({ cells: ["part", "mode", "effect", "cause", "severity", "occurrence", "detection", "rpn", "action"].map((k) => x[k]), bad: x.priority === "high" }))} />;
  if (m === "faults") {
    const cuts = (r.data.cuts ?? []) as { events: string[]; p: number }[];
    return <div className="vx-mc-pair"><Table id="cuts" heads={["cut", "p"]} rows={cuts.map((c) => ({ cells: [c.events.join(" + "), c.p], bad: c.events.length === 1 }))} />
      <Table id="events" heads={["event", "p", "birnbaum", "share"]} rows={rows(r, "events").map((e) => ({ cells: [e.event, e.p, e.birnbaum, e.share] }))} /></div>;
  }
  return null;
}

function More({ m, r }: { m: Mode; r: Result }) {
  const { t } = useI18n();
  if (m === "arm") return <><Checks arm={r.data as unknown as Arm} /><ul className="vx-mc-open" dir="ltr">{(r.data as unknown as Arm).open.map((x) => <li key={x}>{x}</li>)}</ul></>;
  if (WORKSHOP.includes(m)) return <><ul className="vx-mc-found" dir="ltr">{rows(r, "checks").map((c) => <li key={String(c.name)} data-bad={c.status !== "passed" || undefined}>{c.detail}</li>)}</ul>
    <ul className="vx-mc-open" dir="ltr">{((r.data.assumed ?? []) as string[]).map((x) => <li key={x}>{x}</li>)}</ul></>;
  if (m === "control") return <details className="vx-mc-code"><summary>{t("mc.code")}</summary><pre dir="ltr">{String(r.data.code ?? "")}</pre></details>;
  if (m === "heat") return <Table id="heat" heads={["part", "steady", "most", "limit"]} rows={rows(r, "parts").map((p) => ({ cells: [p.name, p.steady_c, p.most_c, p.limit_c], bad: p.ok === false }))} />;
  if (m === "power") return <Table id="cells" heads={["cell", "kg", "wh", "hours"]} rows={rows(r, "others").map((c) => ({ cells: [`${c.series}S${c.parallel}P ${c.cell_name}`, c.kg, c.wh, c.hours] }))} />;
  if (m === "reliability") return <Table id="blocks" heads={["part", "survives"]} rows={rows(r, "blocks").map((b) => ({ cells: [b.name, b.survives] }))} />;
  if (m === "stop") {
    const problems = ((r.data.logic as { problems?: string[] } | undefined)?.problems ?? []).map(String);
    return problems.length ? <ul className="vx-mc-open" dir="ltr">{problems.map((p) => <li key={p}>{p}</li>)}</ul> : null;
  }
  return null;
}

const LAB: Lab<Mode> = {
  id: "mc", route: "systems", path: (m) => (m === "arm" ? "machine" : WORKSHOP.includes(m) ? "forge" : "systems"), name: "machine-workspace", modes: MODES, spec: SPEC, heads: HEADS, fill: bodyOf,
  plain: (x) => x.key === "plastic" || x.key === "up", share: SHARE, plots, big: (m) => (m === "control" || m === "power" ? 2 : m === "feedback" ? 2 : 1), slow: ["arm"], waiting: <Progress />,
  stage: (m, r) => (["arm", "failures", "faults", "slice", "mill"].includes(m) ? <Stage m={m} r={r} /> : null), more: (m, r) => <More m={m} r={r} />,
};
export default function MachineWorkspace({ onClose }: { onClose: () => void }) {
  return <LabWorkspace lab={LAB} onClose={onClose} />;
}
