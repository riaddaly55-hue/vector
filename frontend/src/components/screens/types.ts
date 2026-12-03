import type { ApprovalItem, CapabilitiesResponse, Capability, SystemStatus } from "../../api/types";
import type { CoreTierSetting } from "../../theme/accent";
import type { CoreState } from "../core/EnergyCore";

/** The secondary screens of the design sheet (docs/design/reference/hud-design-sheet-1536x1024.jpg). */
export type ScreenId =
  | "core" | "models" | "agents" | "memory" | "planner" | "explain3d" | "perception"
  | "device" | "research" | "settings" | "platforms" | "proactive" | "performance";

/**
 * Window rectangles measured on the design sheet (sheet px). Every screen is laid out in these
 * window-local pixels; production shows the window scaled (ScreenHost), the QA harness at scale 1
 * at exactly these sheet positions.
 */
export const SHEET_FRAMES: Record<ScreenId, { x: number; y: number; w: number; h: number }> = {
  core: { x: 5, y: 46, w: 1526, h: 110 },
  models: { x: 694, y: 163, w: 399, h: 149 },
  agents: { x: 1101, y: 164, w: 430, h: 148 },
  memory: { x: 694, y: 318, w: 399, h: 135 },
  planner: { x: 1101, y: 319, w: 430, h: 134 },
  explain3d: { x: 5, y: 502, w: 661, h: 335 },
  perception: { x: 674, y: 502, w: 412, h: 152 },
  device: { x: 1093, y: 502, w: 438, h: 152 },
  research: { x: 674, y: 659, w: 412, h: 178 },
  settings: { x: 1093, y: 660, w: 438, h: 177 },
  platforms: { x: 5, y: 849, w: 526, h: 162 },
  proactive: { x: 539, y: 849, w: 503, h: 162 },
  performance: { x: 1049, y: 849, w: 482, h: 162 },
};

export const SCREEN_IDS = Object.keys(SHEET_FRAMES) as ScreenId[];

/** Live data the screens show (the same polled backend state as the dashboard). */
export interface ScreenData {
  status: SystemStatus | null;
  caps: CapabilitiesResponse | null;
  approvals: ApprovalItem[];
  coreState: CoreState;
  canResolve: boolean;
  /** Overall status level of the top bar ("ok" | "warn" | "danger"). */
  level: "ok" | "warn" | "danger";
}

export interface ScreenActions {
  open: (id: ScreenId) => void;
  close: () => void;
  /** Close the screen and open the Guardian drawer (approvals and audit). */
  openGuardian: () => void;
  accent: string;
  setAccent: (hex: string) => void;
  coreTier: CoreTierSetting;
  setCoreTier: (v: CoreTierSetting) => void;
}

export interface ScreenProps {
  data: ScreenData;
  actions: ScreenActions;
}

export const capById = (caps: CapabilitiesResponse | null, id: string): Capability | undefined =>
  caps?.items.find((c) => c.id === id);

export const isBuilt = (c: Capability | undefined) => !!c && (c.maturity === "M3" || c.maturity === "M4" || c.maturity === "M5");
