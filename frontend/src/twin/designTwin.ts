/**
 * The digital twin of the studio's own design (Directive #5 item E): the forge writes a MuJoCo
 * model spec for every build (`<design>_twin.json`: link masses, centres of mass and inertia
 * tensors from the CAD solids, the design's joints, position servos saturated at the actuator
 * datasheet torque). The studio applies an assumed gearbox here, since the design draws its
 * motors without gearboxes, and reads the joint torque limits back for the saturation check.
 */

export interface TwinModelFile {
  model: { actuators: { joint: string; forcerange?: [number, number] }[] } & Record<string, unknown>;
  links: { link: string; mass_kg: number; joint: string | null; driver: string | null; torque_limit_nm: number | null }[];
  basis: string;
}

/** The model with every servo's torque limit multiplied by ``ratio × efficiency`` (joint side). */
export function withGearbox<T extends TwinModelFile["model"]>(model: T, ratio: number, efficiency: number): T {
  const k = Math.max(ratio, 1e-6) * Math.min(Math.max(efficiency, 0.01), 1);
  return {
    ...model,
    actuators: model.actuators.map((a) => (a.forcerange ? { ...a, forcerange: [a.forcerange[0] * k, a.forcerange[1] * k] as [number, number] } : { ...a })),
  };
}

/** Joint-side torque limit per joint (N·m), or null when the actuator has none. */
export function torqueLimits(model: TwinModelFile["model"]): Record<string, number | null> {
  return Object.fromEntries(model.actuators.map((a) => [a.joint, a.forcerange ? Math.max(Math.abs(a.forcerange[0]), Math.abs(a.forcerange[1])) : null]));
}

/** True when the joint torque is at its limit (within 3 %): the servo cannot follow its target. */
export function saturated(tau: number | undefined, limit: number | null | undefined): boolean {
  return tau !== undefined && limit != null && limit > 0 && Math.abs(tau) >= 0.97 * limit;
}

/** The largest share of its torque limit each joint has used so far (1 = at the limit). */
export function trackPeaks(peaks: Record<string, number>, joints: string[], tau: number[], limits: Record<string, number | null>): Record<string, number> {
  const out = { ...peaks };
  joints.forEach((j, i) => {
    const l = limits[j];
    if (l) out[j] = Math.max(out[j] ?? 0, Math.abs(tau[i] ?? 0) / l);
  });
  return out;
}
