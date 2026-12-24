/** Telemetry workspace (Directive #4, capabilities 9 and 13): live readings, a check of the link, tags on a worn display. */
import { LabWorkspace, type Lab } from "../lab/LabWorkspace";
import "../machine/machine.css";
import "./telemetry.css";
import { LiveView } from "./LiveView";
import { bodyOf, HEADS, MODES, plots, SHARE, SPEC, type Mode } from "./spec";

const LAB: Lab<Mode> = {
  id: "tm", route: "telemetry", name: "telemetry-workspace", modes: MODES, spec: SPEC, heads: HEADS, fill: bodyOf, share: SHARE, plots,
  plain: () => false, big: () => 2, stage: () => null,
  live: { live: (tabs) => <LiveView tabs={tabs} /> },
  more: (_m, r) => <ul className="vx-mc-found" dir="ltr" data-testid="tm-checks">{((r.data.checks ?? []) as { name: string; status: string; detail: string }[]).map((c) => <li key={c.name} data-bad={c.status !== "passed" || undefined}>{c.detail}</li>)}</ul>,
};
export default function TelemetryWorkspace({ onClose }: { onClose: () => void }) {
  return <LabWorkspace lab={LAB} onClose={onClose} />;
}
