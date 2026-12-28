/**
 * One remote control for every 3D view and every motion on the screen (spoken commands today, buttons of
 * another interface tomorrow). A view registers what it can do; a command goes to the newest view that is
 * still on the page and knows it. No React and no three.js import here.
 */
export interface ViewerHandle {
  /** false once the view has left the page: it is then forgotten */
  alive?: () => boolean;
  /** degrees; y turns the front of the model to the right, x tips its top towards you */
  rotate?: (x: number, y: number) => void;
  /** turn slowly by itself */
  spin?: (on: boolean) => void;
  /** above 1 comes closer */
  zoom?: (factor: number) => void;
  /** show the whole model again */
  fit?: () => void;
  /** 0 assembled … 1 fully apart */
  explode?: (amount: number) => void;
  play?: () => void;
  pause?: () => void;
  undo?: () => void;
  redo?: () => void;
}

export class Viewers {
  private list: ViewerHandle[] = [];
  private listeners = new Set<() => void>();

  register(handle: ViewerHandle): () => void {
    this.list.push(handle);
    this.told();
    return () => {
      this.list = this.list.filter((h) => h !== handle);
      this.told();
    };
  }

  subscribe = (fn: () => void): (() => void) => {
    this.listeners.add(fn);
    return () => this.listeners.delete(fn);
  };
  private told(): void { for (const fn of [...this.listeners]) fn(); }

  private living(): ViewerHandle[] {
    this.list = this.list.filter((h) => h.alive?.() !== false);
    return this.list;
  }

  /** Something on the screen can be turned, zoomed, played or undone. */
  get open(): boolean { return this.living().length > 0; }

  /** Do a `view.*`, `motion.*` or `edit.*` command; false when nothing open can. */
  run(command: string, args: Record<string, unknown> = {}): boolean {
    const num = (v: unknown, or: number) => (typeof v === "number" && Number.isFinite(v) ? v : or);
    const views = [...this.living()].reverse();
    const first = <K extends keyof ViewerHandle>(k: K) => views.find((h) => h[k]);
    switch (command) {
      case "view.rotate": { const h = first("rotate"); h?.rotate!(num(args.x, 0), num(args.y, 0)); return !!h; }
      case "view.spin": { const h = first("spin"); h?.spin!(args.on !== false); return !!h; }
      case "view.zoom": { const h = first("zoom"); h?.zoom!(Math.min(8, Math.max(0.125, num(args.factor, 1.4)))); return !!h; }
      case "view.fit": { const h = first("fit"); h?.fit!(); return !!h; }
      case "view.explode": { const h = first("explode"); h?.explode!(Math.min(1, Math.max(0, num(args.amount, 1)))); return !!h; }
      case "motion.play": { const h = first("play"); h?.play!(); return !!h; }
      case "motion.pause": { const h = first("pause"); h?.pause!(); return !!h; }
      case "edit.undo": { const h = first("undo"); h?.undo!(); return !!h; }
      case "edit.redo": { const h = first("redo"); h?.redo!(); return !!h; }
      default: return false;
    }
  }
}

export const viewers = new Viewers();
