/**
 * The digital twin of the studio's own design (Directive #5 item E): the forge writes a MuJoCo
 * model spec for every build (`<design>_twin.json`: link masses, centres of mass and inertia
 * tensors from the CAD solids, the design's joints, position servos saturated at the actuator
 * datasheet torque). The studio applies an assumed gearbox here, since the design draws its
 * motors without gearboxes, and reads the joint torque limits back for the saturation check.
 */

export interface TwinModelFile {
  model: { actuators: { joint: string; kp?: number; kv?: number; forcerange?: [number, number] }[]; bodies?: { joint?: { name: string; armature?: number } & Record<string, unknown> }[] } & Record<string, unknown>;
  links: { link: string; mass_kg: number; joint: string | null; driver: string | null; torque_limit_nm: number | null; drive_inertia_kg_m2?: number | null; drive_has_gears?: boolean | null; axis_inertia_kg_m2?: number | null }[];
  basis: string;
}

/**
 * The model with an assumed gearbox on every motor that has none: torque × ratio × efficiency and
 * rotor inertia × ratio². A hobby servo already contains its gears and is left as it is. The
 * servo damping is set to critical for the inertia each joint then moves.
 */
export function withGearbox<T extends TwinModelFile["model"]>(model: T, ratio: number, efficiency: number, links: TwinModelFile["links"] = []): T {
  const n = Math.max(ratio, 1e-6), k = n * Math.min(Math.max(efficiency, 0.01), 1);
  const of = (joint: string) => links.find((l) => l.joint === joint);
  const armature = (joint: string) => {
    const l = of(joint);
    return (l?.drive_inertia_kg_m2 ?? 0) * (l?.drive_has_gears ? 1 : n * n);
  };
  return {
    ...model,
    ...(model.bodies && { bodies: model.bodies.map((b) => (b.joint ? { ...b, joint: { ...b.joint, armature: armature(b.joint.name) } } : b)) }),
    actuators: model.actuators.map((a) => {
      const g = of(a.joint)?.drive_has_gears ? 1 : k, load = of(a.joint)?.axis_inertia_kg_m2;
      return {
        ...a,
        ...(a.forcerange && { forcerange: [a.forcerange[0] * g, a.forcerange[1] * g] as [number, number] }),
        ...(a.kp !== undefined && load != null && { kv: 2 * Math.sqrt(a.kp * (load + armature(a.joint))) }),
      };
    }),
  };
}

const HANG = 0.025; // m from the lip of the cup to the middle of a payload cube of 50 mm

/** The model with a payload hanging at the cup of its last link (the same body as `loaded` in vector/machine/studio.py). */
export function withPayload<T extends TwinModelFile["model"]>(model: T, kg: number): T {
  type Vec = [number, number, number];
  type Body = { name?: string; joint?: { pos?: Vec }; geoms?: { pos: Vec; size: Vec }[] };
  const last = model.bodies?.[model.bodies.length - 1] as Body | undefined, box = last?.geoms?.[0], at = last?.joint?.pos;
  if (!(kg > 0) || !last || !box || !at) return model;
  const pos = [at[0], at[1], box.pos[2] - box.size[2] - HANG], i = (kg * (2 * HANG) ** 2) / 6;
  const load = { name: "payload", parent: last.name, inertial: { mass: kg, pos, inertia: [i, i, i, 0, 0, 0] }, geoms: [{ type: "box", size: [HANG, HANG, HANG], pos }] };
  return { ...model, bodies: [...model.bodies!, load] };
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

/** The joint farthest from its target so far, in degrees; positions and targets are both in degrees. */
export function farthest(before: { joint: string; deg: number } | null, joints: string[], q: number[], targets: Record<string, number>): { joint: string; deg: number } | null {
  let out = before;
  joints.forEach((joint, i) => {
    const want = targets[joint], now = q[i];
    if (want === undefined || now === undefined) return;
    const deg = Math.abs(now - want);
    if (!out || deg > out.deg) out = { joint, deg };
  });
  return out;
}
