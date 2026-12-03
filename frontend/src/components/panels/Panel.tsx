import type { CSSProperties, ReactNode } from "react";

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
}

/** Glass panel positioned in 1600×900 stage coordinates. */
export function Panel({ title, box, children, testId, action, className }: PanelProps) {
  return (
    <section
      className={`vx-panel${className ? ` ${className}` : ""}`}
      style={boxStyle(box)}
      aria-label={title}
      data-testid={testId}
    >
      <header className="vx-panel-head">
        <h2>{title}</h2>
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
