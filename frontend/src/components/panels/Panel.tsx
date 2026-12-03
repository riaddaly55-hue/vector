import type { ReactNode } from "react";

export function Panel({ title, children, testId }: { title: string; children: ReactNode; testId?: string }) {
  return (
    <section className="vx-panel" aria-label={title} data-testid={testId}>
      <h2>{title}</h2>
      {children}
    </section>
  );
}

export function Row({ label, value, percent }: { label: string; value: ReactNode; percent?: number }) {
  return (
    <div>
      <div className="vx-row">
        <span className="vx-label">{label}</span>
        <span className="vx-value">{value}</span>
      </div>
      {percent !== undefined && (
        <div className="vx-bar" role="presentation">
          <span style={{ width: `${Math.max(0, Math.min(100, percent))}%` }} />
        </div>
      )}
    </div>
  );
}
