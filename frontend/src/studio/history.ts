/**
 * Studio edit history: undo/redo over design states (at least 20 steps) and named versions.
 * A state is the design's parameter values and joint angles; versions live in localStorage
 * per design and point at the forge job that holds their built model.
 */

export interface StudioState {
  params: Record<string, number>;
  angles: Record<string, number>;
}

export const HISTORY_DEPTH = 30;

export class History {
  private past: StudioState[] = [];
  private future: StudioState[] = [];

  constructor(private present: StudioState, readonly depth = HISTORY_DEPTH) {}

  get current(): StudioState {
    return this.present;
  }

  get canUndo(): boolean {
    return this.past.length > 0;
  }

  get canRedo(): boolean {
    return this.future.length > 0;
  }

  get undoDepth(): number {
    return this.past.length;
  }

  /** Record a new state; drops the redo branch. Identical states are not recorded. */
  push(next: StudioState): void {
    if (same(next, this.present)) return;
    this.past.push(this.present);
    if (this.past.length > this.depth) this.past.shift();
    this.present = clone(next);
    this.future = [];
  }

  undo(): StudioState | null {
    const prev = this.past.pop();
    if (!prev) return null;
    this.future.push(this.present);
    this.present = prev;
    return clone(prev);
  }

  redo(): StudioState | null {
    const next = this.future.pop();
    if (!next) return null;
    this.past.push(this.present);
    this.present = next;
    return clone(next);
  }
}

function clone(s: StudioState): StudioState {
  return { params: { ...s.params }, angles: { ...s.angles } };
}

function same(a: StudioState, b: StudioState): boolean {
  const eq = (x: Record<string, number>, y: Record<string, number>) => {
    const ks = new Set([...Object.keys(x), ...Object.keys(y)]);
    for (const k of ks) if (Math.abs((x[k] ?? 0) - (y[k] ?? 0)) > 1e-9) return false;
    return true;
  };
  return eq(a.params, b.params) && eq(a.angles, b.angles);
}

export interface Version {
  name: string;
  at: string;
  job: string | null;
  state: StudioState;
}

const KEY = (design: string) => `vector.studio.versions.${design}`;

export function loadVersions(design: string, store: Storage = localStorage): Version[] {
  try {
    const raw = JSON.parse(store.getItem(KEY(design)) ?? "[]") as unknown;
    return Array.isArray(raw) ? (raw as Version[]).filter((v) => v && typeof v.name === "string" && v.state) : [];
  } catch {
    return [];
  }
}

export function saveVersion(design: string, v: Version, store: Storage = localStorage): Version[] {
  const name = v.name.trim().slice(0, 60) || `v${loadVersions(design, store).length + 1}`;
  const list = [...loadVersions(design, store).filter((x) => x.name !== name), { ...v, name }];
  store.setItem(KEY(design), JSON.stringify(list.slice(-50)));
  return list.slice(-50);
}
