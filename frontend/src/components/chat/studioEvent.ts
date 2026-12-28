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
