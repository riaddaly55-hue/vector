/** Electronics lab (Directive #4, capability 8): circuits simulated with ngspice, boards laid out and checked in their
 * finished files, firmware compiled and run on a simulated chip. All through Guardian. */
import { LabWorkspace, type Lab } from "../lab/LabWorkspace";
import "../testlab/testlab.css";
import "../machine/machine.css";
import { ElectronicsView, Notes } from "./ElectronicsView";
import { bodyOf, HEADS, MODES, plots, SHARE, SPEC, START, type Mode } from "./spec";

interface Bom { value: string; footprint: string; names: string[] }
const LAB: Lab<Mode> = {
  id: "ec", route: "forge", name: "electronics-workspace", modes: MODES, spec: SPEC, heads: HEADS, fill: bodyOf, start: START, share: SHARE, plots,
  plain: () => false, big: () => 0,
  stage: (_m, r) => <ElectronicsView key={String(r.data.job)} job={String(r.data.job)} />,
  more: (m, r) => <><Notes d={{ checks: (r.data.checks ?? []) as never[], assumed: (r.data.assumed ?? []) as string[] }} />
    {m === "board" && <div className="vx-mc-scroll"><table className="vx-fz-table" data-testid="ec-bom"><tbody>{((r.data.bom ?? []) as Bom[]).map((b) => <tr key={b.names.join()}><td>{b.names.join(", ")}</td><td><bdi dir="ltr">{b.value}</bdi></td><td><bdi dir="ltr">{b.footprint}</bdi></td></tr>)}</tbody></table></div>}</>,
};
export default function ElectronicsWorkspace({ onClose }: { onClose: () => void }) {
  return <LabWorkspace lab={LAB} onClose={onClose} />;
}
