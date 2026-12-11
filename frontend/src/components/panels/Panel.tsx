import type { CSSProperties, ReactNode } from "react";
import { Frame } from "../ui/Frame";

export interface Box {
  left: number;
  top: number;
  width: number;
  height: number;
}

export const boxStyle = (b: Box): CSSProperties => ({
  insetInlineStart: b.left,
  top: b.top,
  width: b.width,
  height: b.height,
});

interface PanelProps {
  title: string;
  box: Box;
  children: ReactNode;
  testId?: string;
  action?: ReactNode;
  className?: string;
  /** "lit": the panel that follows the Orb's state (Intelligence) carries a gold outline. */
  tone?: "panel" | "lit";
  /** side it emerges from in the wake sequence ("start" is the reading start) and its place in the order */
  from?: "start" | "end" | "top" | "bottom";
  order?: number;
}

/**
 * Dashboard card positioned in 1600×900 stage coordinates: dark transparent glass inside the V.E.C.T.O.R.
 * frame (chamfered hairline, gold accent line at the title's corner).
 */
export function Panel({ title, box, children, testId, action, className, tone = "panel", from = "start", order }: PanelProps) {
  return (
    <section
      className={`vx-panel vx-framed${className ? ` ${className}` : ""}`}
      style={boxStyle(box)}
      aria-label={title}
      data-testid={testId}
      data-tone={tone}
      data-motion="panel"
      data-motion-from={from}
      data-motion-order={order}
    >
      <Frame w={box.width} h={box.height} tone={tone} accent={Math.round(box.width * 0.42)} />
      <header className="vx-panel-head">
        <h2 data-motion="text" data-motion-from="start">{title}</h2>
        {action}
      </header>
      {children}
    </section>
  );
}

/** The "•••" menu button. Disabled buttons carry a "planned" tooltip. */
export function MoreButton({ label, onClick, disabled, muted }: { label: string; onClick?: () => void; disabled?: boolean; muted?: boolean }) {
  return (
    <button className="vx-more" data-muted={muted || undefined} aria-label={label} title={label} onClick={onClick} disabled={disabled}>
      <span />
      <span />
      <span />
    </button>
  );
}
