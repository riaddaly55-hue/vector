/**
 * Presence: a view, window or drawer that enters and leaves with motion instead of appearing or vanishing in
 * one frame (docs/design/vector-motion-system.md §4). While `show` is true the children are rendered and their
 * marked elements (`data-motion`) are revealed; when it turns false the last children stay mounted, inert and
 * hidden from assistive technology, while the exit plays, then they unmount.
 *
 * Where the browser cannot animate (jsdom, very old engines) the children simply mount and unmount, so the
 * interface behaves exactly as it would without motion.
 */
import { useLayoutEffect, useRef, useState, type ReactNode } from "react";
import { canAnimate } from "./animate";
import { conceal, reveal, type ChoreoOptions, type Choreography } from "./choreo";

export interface PresenceProps {
  show: boolean;
  children: ReactNode;
  /** identity of the content: a new value while shown replays the entrance (one window replacing another) */
  contentKey?: string;
  /** entrance options (delay, stagger) */
  enter?: ChoreoOptions;
  /** exit options */
  exit?: ChoreoOptions;
  /** the entrance is starting (its timeline is known) */
  onEnter?: (c: Choreography) => void;
  /** every element of the entrance has settled */
  onEntered?: () => void;
  /** the exit finished and the children are gone */
  onExited?: () => void;
}

type Phase = "in" | "out" | "gone";

export function Presence({ show, children, contentKey, enter, exit, onEnter, onEntered, onExited }: PresenceProps) {
  const [phase, setPhase] = useState<Phase>(show ? "in" : "gone");
  const last = useRef<ReactNode>(children);
  if (show) last.current = children;
  // derived state: a change of `show` moves the phase during this render (no frame without the children)
  if (show && phase !== "in") setPhase("in");
  else if (!show && phase === "in") setPhase(canAnimate() ? "out" : "gone");

  const ref = useRef<HTMLDivElement>(null);
  const cb = useRef({ enter, exit, onEnter, onEntered, onExited });
  cb.current = { enter, exit, onEnter, onEntered, onExited };

  useLayoutEffect(() => {
    if (phase === "gone") return;
    let live = true;
    if (phase === "in") {
      const c = reveal(ref.current, cb.current.enter);
      cb.current.onEnter?.(c);
      void c.finished.then(() => {
        if (live) cb.current.onEntered?.();
      });
      return () => {
        live = false;
        c.cancel();
      };
    }
    // contentKey is read only to replay the entrance; the exit plays on what is shown
    const c = conceal(ref.current, cb.current.exit);
    void c.finished.then(() => {
      if (!live) return;
      setPhase("gone");
      cb.current.onExited?.();
    });
    return () => {
      live = false;
      c.cancel();
    };
  }, [phase, phase === "in" ? contentKey : undefined]);

  if (phase === "gone") return null;
  const leaving = phase === "out";
  return (
    <div
      ref={ref}
      className="vx-presence"
      data-motion-state={leaving ? "leaving" : "entering"}
      aria-hidden={leaving || undefined}
      // inert while leaving: nothing in a view on its way out can take focus or a click
      {...(leaving ? { inert: "" } : {})}
    >
      {show ? children : last.current}
    </div>
  );
}
