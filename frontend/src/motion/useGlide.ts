/**
 * The travelling light of a navigation group (docs/design/vector-motion-system.md §4.4): when the selection
 * moves, a short streak of accent light glides from the previous item to the new one and fades, while the
 * new item's own mark arrives on the spring (motion.css). Items carry `data-glide-key`; the streak is one
 * `.vx-glide` element inside the group. Under reduced motion nothing travels (the marks still change).
 */
import { useLayoutEffect, useRef, type RefObject } from "react";
import { play } from "./animate";
import { DURATION, EASE } from "./tokens";

const centre = (el: HTMLElement) => ({ x: el.offsetLeft + el.offsetWidth / 2, y: el.offsetTop + el.offsetHeight / 2, bottom: el.offsetTop + el.offsetHeight });

export function useGlide(group: RefObject<HTMLElement>, glide: RefObject<HTMLElement>, active: string, axis: "x" | "y") {
  const prev = useRef(active);
  useLayoutEffect(() => {
    const from = prev.current;
    prev.current = active;
    const root = group.current;
    const g = glide.current;
    if (from === active || !root || !g) return;
    const find = (k: string) => root.querySelector<HTMLElement>(`[data-glide-key="${k}"]`);
    const a = find(from);
    const b = find(active);
    if (!a || !b) return;
    const p = centre(a);
    const q = centre(b);
    const w = g.offsetWidth;
    const h = g.offsetHeight;
    // horizontal groups: along the items' lower edge; vertical groups: through the icons' centres
    const at = (c: ReturnType<typeof centre>) => (axis === "x" ? `${c.x - w / 2}px ${c.bottom - h}px` : `${c.x - w / 2}px ${c.y - h / 2}px`);
    const anim = play(
      g,
      [
        { opacity: 0, translate: at(p) },
        { opacity: 1, offset: 0.2 },
        { opacity: 1, offset: 0.72 },
        { opacity: 0, translate: at(q) },
      ],
      { duration: DURATION.slow + 120, easing: EASE.move, reduced: "skip" },
    );
    return () => anim?.cancel();
  }, [active, axis, group, glide]);
}
