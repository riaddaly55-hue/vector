import { useEffect, type ReactNode } from "react";
import { useI18n } from "../../i18n/I18n";
import { IconClose } from "../icons";
import { Frame } from "../ui/Frame";

/** Modal dialog for panel details, in the V.E.C.T.O.R. frame. Esc, the scrim or the close button dismisses it. */
export function Drawer({ title, onClose, children, wide }: { title: string; onClose: () => void; children: ReactNode; wide?: boolean }) {
  const { t } = useI18n();
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);
  return (
    <div className="vx-drawer-backdrop" onClick={onClose}>
      <section
        className="vx-drawer vx-framed"
        data-motion="window"
        data-wide={wide}
        role="dialog"
        aria-modal="true"
        aria-label={title}
        onClick={(e) => e.stopPropagation()}
      >
        <Frame tone="dialog" cut={14} accent={260} />
        <header className="vx-panel-head">
          <h2>{title}</h2>
          <button className="vx-icon-btn" data-icon="close" onClick={onClose} aria-label={t("close")} autoFocus>
            <IconClose size={18} />
          </button>
        </header>
        <div className="vx-drawer-body">{children}</div>
      </section>
    </div>
  );
}

export function KV({ label, value }: { label: string; value: ReactNode }) {
  return (
    <div className="vx-kv" data-motion="item">
      <span>{label}</span>
      <span>{value}</span>
    </div>
  );
}
