/**
 * Choreography: how groups of elements enter and leave (docs/design/vector-motion-system.md §4). Elements opt
 * in with attributes, so a view describes its own structure and this module times it:
 *
 * - `data-motion="panel"` (a dashboard card or bar), `"window"` (a workspace window), `"item"` (a row, a
 *   control, a tile), `"icon"`, `"text"`, `"bar"` (a data bar that grows from its base), `"node"` (a graph
 *   node), `"edge"` (a graph line that draws itself), `"line"` (an SVG stroke that draws itself).
 * - `data-motion-from="start" | "end" | "top" | "bottom"`: the side it comes from ("start" is the reading
 *   start: left in English, right in Arabic).
 * - `data-motion-order="n"`: its place in the sequence (document order otherwise). Groups with the same order
 *   arrive together, so the two columns of the dashboard open as a mirrored pair.
 *
 * Groups (panels, windows) enter in order with a stagger; the elements inside a group follow it with a tighter
 * stagger, so a panel's frame arrives, lights, and then its contents settle in. Exits run in reverse, faster,
 * and hold their last frame until the view unmounts. Everything moves with opacity, translation, scale,
 * clipping and light; nothing appears or vanishes in a single frame.
 */
import { cancelAll, effectiveTiming, play, settled } from "./animate";
import { DISTANCE, DURATION, EASE, SCALE, STAGGER, STAGGER_CAP } from "./tokens";

const GROUP_ROLES = new Set(["panel", "window"]);

export interface Choreography {
  animations: Animation[];
  finished: Promise<void>;
  cancel(): void;
  /** when the last element settles, ms after the start */
  duration: number;
  /** when the first group and the first member inside a group start, ms after the start (entrances) */
  groupsAt: number;
  membersAt: number;
}

export interface ChoreoOptions {
  /** ms before the first element */
  delay?: number;
  /** ms between groups */
  stagger?: number;
  /** right-to-left layout: "start" is the right side */
  rtl?: boolean;
  /** also include the root itself when it carries `data-motion` */
  self?: boolean;
}

type Dir = "start" | "end" | "top" | "bottom" | "none";

const offset = (dir: Dir, d: number, rtl: boolean): string => {
  switch (dir) {
    case "start":
      return `${rtl ? d : -d}px 0`;
    case "end":
      return `${rtl ? -d : d}px 0`;
    case "top":
      return `0 ${-d}px`;
    case "bottom":
      return `0 ${d}px`;
    default:
      return "0 0";
  }
};

const dirOf = (el: Element, fallback: Dir): Dir => {
  const v = el.getAttribute("data-motion-from");
  return v === "start" || v === "end" || v === "top" || v === "bottom" || v === "none" ? v : fallback;
};

const orderOf = (el: Element, i: number) => {
  const v = Number(el.getAttribute("data-motion-order"));
  return Number.isFinite(v) && el.hasAttribute("data-motion-order") ? v : i;
};

const GROUP_SELECTOR = "[data-motion='panel'],[data-motion='window']";

/**
 * The marked elements under `root`: the groups (panels, windows) in sequence order, and the members of each
 * group (key null: elements in no group). The root counts as a group only with `self`.
 */
function collect(root: Element, self: boolean) {
  const all: Element[] = [...root.querySelectorAll("[data-motion]")];
  if (self && root.hasAttribute("data-motion")) all.unshift(root);
  const groups: Element[] = [];
  const members = new Map<Element | null, Element[]>();
  for (const el of all) {
    const role = el.getAttribute("data-motion") ?? "";
    const parent = el === root ? null : (el.parentElement?.closest(GROUP_SELECTOR) ?? null);
    const inside = parent !== null && (parent === root ? self : root.contains(parent));
    const group = inside ? parent : null;
    if (GROUP_ROLES.has(role) && group === null) {
      groups.push(el);
      continue;
    }
    const list = members.get(group) ?? [];
    list.push(el);
    members.set(group, list);
  }
  const key = new Map(groups.map((g) => [g, orderOf(g, all.indexOf(g))]));
  groups.sort((a, b) => key.get(a)! - key.get(b)!);
  // the slot of each group in the stagger: groups that share an order share a slot
  const ranks = [...new Set(groups.map((g) => key.get(g)!))];
  const slot = new Map(groups.map((g) => [g, ranks.indexOf(key.get(g)!)]));
  return { groups, members, slot };
}

/** Path length for the stroke-drawing roles (0 when the browser cannot measure it). */
const pathLength = (el: Element): number => {
  const g = el as SVGGeometryElement;
  try {
    return typeof g.getTotalLength === "function" ? g.getTotalLength() : 0;
  } catch {
    return 0;
  }
};

interface Spec {
  frames: Keyframe[];
  duration: number;
  easing: string;
}

/**
 * Keyframes of one element entering. A panel or window enters as two animations on different properties:
 * its travel (translation, scale) arrives quickly and settles gently, while its light (opacity and the clip
 * that unfolds it) rises over the whole reveal with a softer curve, so it never pops in within a frame or two.
 */
function enterFrames(el: Element, role: string, rtl: boolean): Spec[] {
  switch (role) {
    case "panel":
    case "window": {
      const win = role === "window";
      const dir = dirOf(el, win ? "none" : "start");
      return [
        {
          frames: [{ translate: offset(dir, win ? DISTANCE.near : DISTANCE.base, rtl), scale: win ? `${SCALE.enter}` : "0.985" }, { translate: "0 0", scale: "1" }],
          duration: win ? DURATION.deliberate : DURATION.slow + 80,
          easing: EASE.enter,
        },
        {
          frames: [
            { opacity: 0, clipPath: win ? "inset(46% 0 46% 0)" : "inset(0 0 100% 0)" },
            { opacity: 1, clipPath: "inset(0 0 0 0)" },
          ],
          duration: DURATION.slow,
          easing: EASE.standard,
        },
      ];
    }
    case "item":
    case "text": {
      const dir = dirOf(el, "bottom");
      return [{ frames: [{ opacity: 0, translate: offset(dir, DISTANCE.near, rtl) }, { opacity: 1, translate: "0 0" }], duration: DURATION.base, easing: EASE.enter }];
    }
    case "icon":
      return [{ frames: [{ opacity: 0, scale: "0.72", rotate: "-14deg" }, { opacity: 1, scale: "1", rotate: "0deg" }], duration: DURATION.slow, easing: EASE.spring }];
    case "bar":
      return [{ frames: [{ opacity: 0, scale: "1 0", transformOrigin: "50% 100%" }, { opacity: 1, scale: "1 1", transformOrigin: "50% 100%" }], duration: DURATION.slow, easing: EASE.enter }];
    case "node":
      return [{ frames: [{ opacity: 0, scale: "0", transformBox: "fill-box", transformOrigin: "50% 50%" }, { opacity: 1, scale: "1", transformBox: "fill-box", transformOrigin: "50% 50%" }], duration: DURATION.slow, easing: EASE.spring }];
    case "edge":
    case "line": {
      const L = pathLength(el);
      if (!L) return [{ frames: [{ opacity: 0 }, { opacity: 1 }], duration: DURATION.slow, easing: EASE.enter }];
      return [
        {
          frames: [
            { strokeDasharray: `${L} ${L}`, strokeDashoffset: `${L}`, opacity: 0.2 },
            { strokeDasharray: `${L} ${L}`, strokeDashoffset: "0", opacity: 1 },
          ],
          duration: role === "edge" ? DURATION.deliberate : DURATION.slow,
          easing: EASE.standard,
        },
      ];
    }
    default:
      return [];
  }
}

/** The frame's accent light: drawn in along its path, then a brief brightening that settles. */
function lightUp(group: Element, delay: number, out: Animation[]) {
  for (const p of group.querySelectorAll(":scope > .vx-frame .vx-frame-accent, :scope > .vx-frame .vx-frame-glow, :scope > .vx-frame .vx-frame-tail")) {
    const L = pathLength(p);
    const frames: Keyframe[] = L
      ? [{ strokeDasharray: `${L} ${L}`, strokeDashoffset: `${L}` }, { strokeDasharray: `${L} ${L}`, strokeDashoffset: "0" }]
      : [{ opacity: 0 }, { opacity: 1 }];
    const a = play(p, frames, { duration: DURATION.deliberate, delay: delay + 60, easing: EASE.standard, reduced: "skip" });
    if (a) out.push(a);
  }
  const svg = group.querySelector(":scope > .vx-frame");
  const glow = play(svg, [{ filter: "brightness(1)" }, { filter: "brightness(2.1)", offset: 0.35 }, { filter: "brightness(1)" }], {
    duration: DURATION.cinematic,
    delay: delay + 40,
    easing: EASE.standard,
    reduced: "skip",
  });
  if (glow) out.push(glow);
}

function choreography(animations: Animation[], duration: number, groupsAt = 0, membersAt = 0): Choreography {
  return { animations, finished: settled(animations), cancel: () => cancelAll(animations), duration, groupsAt, membersAt };
}

/** Plays the entrance of everything marked under `root`. */
export function reveal(root: Element | null | undefined, o: ChoreoOptions = {}): Choreography {
  const out: Animation[] = [];
  if (!root) return choreography(out, 0);
  const rtl = o.rtl ?? root.closest("[dir='rtl']") !== null;
  const stagger = o.stagger ?? STAGGER.loose;
  const base = o.delay ?? 0;
  const { groups, members, slot } = collect(root, o.self ?? false);
  // the timeline as it really plays (reduced motion shortens it; nothing plays where nothing can animate)
  let end = 0;
  let groupsAt = Infinity;
  let membersAt = Infinity;
  const run = (el: Element, delay: number, group: boolean) => {
    for (const spec of enterFrames(el, el.getAttribute("data-motion") ?? "", rtl)) {
      const a = play(el, spec.frames, { duration: spec.duration, delay, easing: spec.easing });
      if (!a) continue;
      out.push(a);
      const t = effectiveTiming(spec.duration, delay);
      end = Math.max(end, t.delay + t.duration);
      if (group) groupsAt = Math.min(groupsAt, t.delay);
      else membersAt = Math.min(membersAt, t.delay);
    }
  };
  groups.forEach((g) => {
    const gd = base + Math.min(slot.get(g) ?? 0, STAGGER_CAP) * stagger;
    run(g, gd, true);
    lightUp(g, gd, out);
    // the contents follow once the frame is mostly open
    (members.get(g) ?? []).forEach((m, j) => run(m, gd + 140 + Math.min(j, STAGGER_CAP) * STAGGER.tight, false));
  });
  // marked elements outside any group (the top bar's icons, the dock's items) after their own order
  (members.get(null) ?? [])
    .map((el, i) => ({ el, k: orderOf(el, i) }))
    .sort((a, b) => a.k - b.k)
    .forEach(({ el }, i) => run(el, base + 80 + Math.min(i, STAGGER_CAP * 2) * STAGGER.tight, false));
  if (groupsAt === Infinity) groupsAt = membersAt === Infinity ? 0 : membersAt;
  return choreography(out, end, groupsAt, membersAt === Infinity ? groupsAt : membersAt);
}

/** Plays the exit of everything marked under `root`, in reverse order; the last frame holds. */
export function conceal(root: Element | null | undefined, o: ChoreoOptions = {}): Choreography {
  const out: Animation[] = [];
  if (!root) return choreography(out, 0);
  const rtl = o.rtl ?? root.closest("[dir='rtl']") !== null;
  const base = o.delay ?? 0;
  const { groups, members, slot } = collect(root, o.self ?? false);
  let end = 0;
  const loose = (members.get(null) ?? []).slice().reverse();
  loose.forEach((el, i) => {
    const a = play(el, [{ opacity: 1 }, { opacity: 0, translate: offset(dirOf(el, "bottom"), DISTANCE.near / 2, rtl) }], {
      duration: DURATION.fast,
      delay: base + Math.min(i, STAGGER_CAP) * 10,
      easing: EASE.exit,
      hold: true,
    });
    if (a) out.push(a);
    end = Math.max(end, base + Math.min(i, STAGGER_CAP) * 10 + DURATION.fast);
  });
  const last = Math.max(0, ...groups.map((g) => slot.get(g) ?? 0));
  groups.forEach((g) => {
    const gd = base + Math.min(last - (slot.get(g) ?? 0), STAGGER_CAP) * STAGGER.tight;
    const role = g.getAttribute("data-motion") ?? "panel";
    const dir = dirOf(g, role === "window" ? "none" : "start");
    for (const m of members.get(g) ?? []) {
      const a = play(m, [{ opacity: 1 }, { opacity: 0 }], { duration: DURATION.fast, delay: gd, easing: EASE.exit, hold: true });
      if (a) out.push(a);
    }
    const a = play(
      g,
      [
        { opacity: 1, translate: "0 0", scale: "1", clipPath: "inset(0 0 0 0)" },
        { opacity: 0, translate: offset(dir, DISTANCE.near, rtl), scale: `${SCALE.exit}`, clipPath: role === "window" ? "inset(48% 0 48% 0)" : "inset(0 0 0 0)" },
      ],
      { duration: role === "window" ? DURATION.slow : DURATION.base + 40, delay: gd + 40, easing: EASE.exit, hold: true },
    );
    if (a) out.push(a);
    end = Math.max(end, gd + 40 + (role === "window" ? DURATION.slow : DURATION.base + 40));
  });
  return choreography(out, end);
}

/** A brief light sweep across a control or panel (selection, success): brightness up and back. */
export function flash(el: Element | null | undefined, strength = 1.8): Animation | null {
  return play(el, [{ filter: "brightness(1)" }, { filter: `brightness(${strength})`, offset: 0.3 }, { filter: "brightness(1)" }], {
    duration: DURATION.deliberate,
    easing: EASE.standard,
    reduced: "skip",
  });
}

/** Error feedback: a short horizontal shake, without any colour change of its own. */
export function shake(el: Element | null | undefined): Animation | null {
  return play(
    el,
    [{ translate: "0 0" }, { translate: "-4px 0" }, { translate: "4px 0" }, { translate: "-3px 0" }, { translate: "2px 0" }, { translate: "0 0" }],
    { duration: DURATION.slow, easing: EASE.standard, reduced: "skip" },
  );
}
