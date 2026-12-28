/**
 * Which finished tool runs have something to look at, and in which viewer. No React here: the chat's buttons,
 * the voice screen (results open by themselves) and another interface all ask this list.
 */
import { api } from "../api/client";

const set = (...ids: string[]): ReadonlySet<string> => new Set(ids);
/** the detailed designs: opened and edited in the engineering studio */
export const STUDIO_TOOLS = set("forge.design");
/** runs that design a whole machine: model, strength, motion, drawings, checks, parts and report */
export const MACHINE_TOOLS = set("machine.arm", "machine.studio");
/** solved meshes: stresses, deformation, mode shapes */
export const FEA_TOOLS = set("forge.fea");
/** motions of linked bodies */
export const MB_TOOLS = set("forge.multibody");
/** assemblies and parts with joints */
export const FORGE_TOOLS = set("forge.cad_assembly", "forge.cad_part");
export const PART_TOOLS = set("geometry.cad_plate");
/** circuits, boards and firmware */
export const ELECTRONICS_TOOLS = set("forge.circuit", "forge.board", "forge.firmware");
/** the best shape for a load */
export const OPT_TOOLS = set("forge.optimize");
/** print layers and milling paths */
export const PATH_TOOLS = set("forge.slice", "forge.mill");
export const DRAWING_TOOLS = set("forge.drawing");
/** stored simulations */
export const SIM_TOOLS = set("science.simulate_structural", "science.simulate_thermal");

export type ResultViewer = "studio" | "machine" | "fea" | "motion" | "assembly" | "part" | "electronics" | "optimum" | "paths" | "drawing" | "simulation";
/** the most telling first: of a chain of steps, one opens by itself */
const ORDER: readonly [ResultViewer, ReadonlySet<string>][] = [
  ["machine", MACHINE_TOOLS], ["studio", STUDIO_TOOLS], ["fea", FEA_TOOLS], ["motion", MB_TOOLS], ["optimum", OPT_TOOLS],
  ["electronics", ELECTRONICS_TOOLS], ["paths", PATH_TOOLS], ["assembly", FORGE_TOOLS], ["part", PART_TOOLS],
  ["drawing", DRAWING_TOOLS], ["simulation", SIM_TOOLS],
];

export function viewerOf(toolId: string): ResultViewer | null {
  return ORDER.find(([, tools]) => tools.has(toolId))?.[0] ?? null;
}

export interface Shown { toolId: string; executionId: string }
/** The one run of a finished request that opens by itself; of equals the last. */
export function best(runs: readonly Shown[]): Shown | null {
  for (const [, tools] of ORDER) {
    const hit = [...runs].reverse().find((r) => tools.has(r.toolId));
    if (hit) return hit;
  }
  return null;
}

/** The studio job of a `forge.design` run. */
export async function jobOf(executionId: string): Promise<string> {
  const view = await api.get<{ result?: { output?: { data?: { job?: unknown } } } }>(`/tools/executions/${encodeURIComponent(executionId)}`);
  const job = String(view.result?.output?.data?.job ?? "");
  if (!/^fj_[0-9a-f]{16}$/.test(job)) throw new Error("no_job");
  return job;
}

/** The simulation a run stored (its output's computation_id). */
export async function simulationOf(executionId: string): Promise<string> {
  const view = await api.get<{ result?: { output?: { computation_id?: string } } }>(`/tools/executions/${encodeURIComponent(executionId)}`);
  const id = view.result?.output?.computation_id;
  if (!id) throw new Error("no_simulation");
  return id;
}
