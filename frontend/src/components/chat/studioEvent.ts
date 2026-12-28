/** The event the shell listens for to open the studio on one forge job (chat → studio link). */
export const STUDIO_EVENT = "vector:studio";

export interface StudioAsk {
  job?: string;
  /** a ready-made motion of the design to set and play */
  motion?: string;
  /** open the physics twin with gearboxes of this ratio; the motion then waits for "drive" */
  ratio?: number;
  /** what the cup carries in the twin, kg */
  payload?: number;
  /** the motion takes this many times longer (its motors would turn too fast) */
  slower?: number;
}

/** What the event asks for, each field only when it makes sense. */
export function readAsk(detail: unknown): Omit<StudioAsk, "job"> & { job: string | null } {
  const ask = (detail ?? {}) as Record<string, unknown>;
  const within = (v: unknown, lo: number, hi: number) => (typeof v === "number" && v >= lo && v <= hi ? v : undefined);
  return {
    job: typeof ask.job === "string" ? ask.job : null,
    motion: typeof ask.motion === "string" ? ask.motion : undefined,
    ratio: within(ask.ratio, 1, 500), payload: within(ask.payload, 0, 5), slower: within(ask.slower, 1, 100),
  };
}
