import { useEffect, useRef } from "react";
import { viewers } from "./control";

/** A motion on the screen answers "play" and "pause" while it is shown (`on` false: nothing to play now). */
export function usePlayback(set: (playing: boolean) => void, on = true): void {
  const now = useRef(set);
  now.current = set;
  useEffect(() => (on ? viewers.register({ play: () => now.current(true), pause: () => now.current(false) }) : undefined), [on]);
}
