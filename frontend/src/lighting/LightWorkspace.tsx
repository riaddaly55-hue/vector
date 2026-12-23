/** Light lab (Directive #6 M8): whole lamps, LEDs, drivers, cooling, diffusers, light guides, light
 * pipes and rooms. Every run goes through Guardian (``light.*``); a lamp can light the 3D studio. */
import { useMemo } from "react";
import { LabWorkspace, type Lab } from "../lab/LabWorkspace";
import type { Lamp } from "../render3d/lamps";
import { bodyOf, HEADS, MODES, plain, plots, SHARE, SPEC, START, type Mode } from "./spec";
import { CoolingStage, DiffuserStage, DriverStage, LampStage, LedStage, PipeStage, PlateStage, RoomStage } from "./stages";
import "./lighting.css";

export default function LightWorkspace({ onClose, onStudio }: { onClose: () => void; onStudio?: (l: Partial<Lamp>) => void }) {
  const lab = useMemo<Lab<Mode>>(() => ({
    id: "li", route: "lighting", name: "lighting", modes: MODES, spec: SPEC, heads: HEADS, fill: bodyOf, plain, share: SHARE, start: START, plots,
    big: (m) => (m === "driver" ? 1 : 0),
    stage: (m, { data: d, body }) => m === "lamp" ? <LampStage d={d} onStudio={onStudio} />
      : m === "led" ? <LedStage d={d} />
        : m === "driver" ? <DriverStage d={d} body={body} />
          : m === "cooling" ? <CoolingStage d={d} body={body} />
            : m === "diffuser" ? <DiffuserStage d={d} />
              : m === "plate" ? <PlateStage d={d} body={body} />
                : m === "pipe" ? <PipeStage d={d} /> : <RoomStage d={d} />,
  }), [onStudio]);
  return <LabWorkspace lab={lab} onClose={onClose} />;
}
