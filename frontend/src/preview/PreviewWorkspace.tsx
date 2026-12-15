/**
 * The V.E.C.T.O.R. Integrated Preview (temporary engineering workspace).
 *
 * One card per approved capability domain: its maturity as the capability registry states it, its live status
 * read from the gateway now, what is genuinely available, and a small "Try" panel that performs one real
 * operation against the existing API. Domains that already have a workspace link to it instead of duplicating
 * it. Endpoints other work packages are still adding are probed, and shown as "not available in this build"
 * from the real 404 until they answer. Nothing on this page starts a camera or a microphone, approves anything
 * or shows a result the gateway did not return.
 */
import { useEffect, useMemo, useState } from "react";
import type { CapabilitiesResponse } from "../api/types";
import { attempt, FUTURE_ENDPOINTS, previewApi, type Json, type Outcome } from "./api";
import { DOMAINS, type Domain, type LiveStatus } from "./domains";
import { usePreviewText, type PreviewKey } from "./messages";
import { fmt, type OpenFn } from "./TryPanels";
import "../missions/missions.css";
import "../research/research.css";
import "./preview.css";

export interface PreviewWorkspaceProps {
  onClose: () => void;
  /** opens another workspace (missions, research, modeling, spatial), the approvals or the conversation */
  onOpen?: OpenFn;
}

type Failed = Extract<Outcome<unknown>, { ok: false }>;

const LEVEL_KEY: Record<LiveStatus["level"], PreviewKey> = {
  ok: "pv.status_ok",
  off: "pv.status_off",
  warn: "pv.status_warn",
  err: "pv.status_err",
};

function failureText(f: Failed, noAnswer: string): string {
  return `${f.status ? `HTTP ${f.status}` : noAnswer}${f.code ? ` · ${f.code}` : ""} · ${f.message}`;
}

function Future({ name }: { name: keyof typeof FUTURE_ENDPOINTS }) {
  const { t } = usePreviewText();
  const path = FUTURE_ENDPOINTS[name];
  const [out, setOut] = useState<Outcome<Json> | null>(null);
  useEffect(() => {
    let live = true;
    void attempt(() => previewApi.probe(path)).then((o) => live && setOut(o));
    return () => {
      live = false;
    };
  }, [path]);
  return (
    <div className="vx-pv-future" data-testid={`pv-future-${name}`} data-state={out ? (out.ok ? "ok" : "missing") : "loading"}>
      <span className="vx-ms-pill">{t("pv.in_progress")}</span>{" "}
      {!out ? (
        <span className="vx-ms-dim">{t("pv.status_loading")}</span>
      ) : out.ok ? (
        <span>
          {t("pv.status_ok")} · <code>{path}</code> · {fmt(Object.keys(out.data))}
        </span>
      ) : (
        <span className="vx-ms-dim">
          {out.status === 404 ? t("pv.not_in_build") : t("pv.status_err")} ({failureText(out, t("pv.no_answer"))}) · {t("pv.probe_at")}{" "}
          <code>{path}</code>
        </span>
      )}
    </div>
  );
}

function Card({ d, caps, capsError, onOpen }: { d: Domain; caps: CapabilitiesResponse | null; capsError: Failed | null; onOpen?: OpenFn }) {
  const { t } = usePreviewText();
  const [status, setStatus] = useState<Outcome<LiveStatus> | null>(null);
  useEffect(() => {
    if (!d.status) return;
    let live = true;
    void attempt(d.status).then((o) => live && setStatus(o));
    return () => {
      live = false;
    };
  }, [d]);
  const headingId = `pv-h-${d.id}`;
  const level = status ? (status.ok ? status.data.level : "err") : null;
  return (
    <article className="vx-pv-card" aria-labelledby={headingId} data-testid={`pv-card-${d.id}`} data-level={level ?? "none"}>
      <header className="vx-pv-card-head">
        <h3 id={headingId}>{t(d.title)}</h3>
        {level && (
          <span className="vx-ms-pill" data-testid={`pv-level-${d.id}`} data-level={level}>
            {t(LEVEL_KEY[level])}
          </span>
        )}
      </header>

      <h4>{t("pv.maturity")}</h4>
      {capsError ? (
        <p className="vx-ms-err">{failureText(capsError, t("pv.no_answer"))}</p>
      ) : (
        <ul className="vx-pv-caps">
          {d.caps.map((id) => {
            const c = caps?.items.find((x) => x.id === id);
            return (
              <li key={id} title={c?.notes ?? ""}>
                <code>{id}</code>{" "}
                {caps ? (
                  c ? (
                    <span className="vx-pv-mat" data-maturity={c.maturity}>
                      {c.maturity} · {caps.labels[c.maturity] ?? ""}
                    </span>
                  ) : (
                    <span className="vx-ms-dim">{t("pv.maturity_missing")}</span>
                  )
                ) : (
                  <span className="vx-ms-dim">…</span>
                )}
              </li>
            );
          })}
        </ul>
      )}

      <h4>{t("pv.status")}</h4>
      {!d.status ? null : !status ? (
        <p className="vx-ms-dim">{t("pv.status_loading")}</p>
      ) : status.ok ? (
        <dl className="vx-rs-dl" data-testid={`pv-status-${d.id}`}>
          {status.data.facts.map(([k, v]) => (
            <div key={k} className="vx-pv-pair">
              <dt>{t(k)}</dt>
              <dd>{fmt(v, t("pv.yes"), t("pv.no"))}</dd>
            </div>
          ))}
        </dl>
      ) : (
        <p className="vx-ms-err" data-testid={`pv-status-${d.id}`}>
          {failureText(status, t("pv.no_answer"))}
        </p>
      )}
      {d.future && <Future name={d.future} />}

      <h4>{t("pv.available")}</h4>
      <p className="vx-pv-avail">{t(d.available)}</p>
      {d.hint && <p className="vx-ms-dim">{t(d.hint)}</p>}

      {(d.link || d.Try) && (
        <div className="vx-pv-try">
          {d.link && (
            <div className="vx-pv-actions">
              {onOpen && (
                <button type="button" data-testid={`pv-open-${d.id}`} onClick={() => onOpen(d.link!.to)}>
                  {d.link.to === "approvals" ? t("pv.open_approvals") : `${t("pv.open")} ${t(d.title)}`}
                </button>
              )}
              {d.link.command && (
                <span className="vx-ms-dim">
                  {t("pv.open_cmd")} <code>{d.link.command}</code>
                </span>
              )}
            </div>
          )}
          {d.Try && (
            <>
              <h4>{t("pv.try")}</h4>
              <d.Try onOpen={onOpen} />
            </>
          )}
        </div>
      )}
    </article>
  );
}

export default function PreviewWorkspace({ onClose, onOpen }: PreviewWorkspaceProps) {
  const { t, dir } = usePreviewText();
  const [caps, setCaps] = useState<CapabilitiesResponse | null>(null);
  const [capsError, setCapsError] = useState<Failed | null>(null);
  const [filter, setFilter] = useState("");

  useEffect(() => {
    let live = true;
    void attempt(previewApi.capabilities).then((o) => {
      if (!live) return;
      if (o.ok) setCaps(o.data);
      else setCapsError(o);
    });
    return () => {
      live = false;
    };
  }, []);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape" && !e.defaultPrevented) {
        e.preventDefault();
        onClose();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  const shown = useMemo(() => {
    const f = filter.trim().toLowerCase();
    if (!f) return DOMAINS;
    return DOMAINS.filter((d) => [t(d.title), d.id, ...d.caps].some((s) => s.toLowerCase().includes(f)));
  }, [filter, t]);

  return (
    <section className="vx-ms vx-pv" role="dialog" aria-modal="true" aria-label={t("pv.title")} data-testid="preview" dir={dir}>
      <header className="vx-ms-head">
        <span className="vx-ms-emblem" aria-hidden />
        <h2>{t("pv.title")}</h2>
        <span className="vx-ms-note">{t("pv.subtitle")}</span>
        <button type="button" className="vx-ms-x" aria-label={t("pv.close")} onClick={onClose}>
          ×
        </button>
      </header>
      <main className="vx-ms-main vx-pv-main">
        <div className="vx-pv-bar">
          <label htmlFor="pv-filter">{t("pv.filter")}</label>
          <input
            id="pv-filter"
            type="search"
            value={filter}
            placeholder={t("pv.filter_placeholder")}
            onChange={(e) => setFilter(e.target.value)}
          />
          <p className="vx-ms-dim">{t("pv.honesty")}</p>
        </div>
        {shown.length === 0 ? (
          <p className="vx-ms-dim">{t("pv.none_match")}</p>
        ) : (
          <div className="vx-pv-grid">
            {shown.map((d) => (
              <Card key={d.id} d={d} caps={caps} capsError={capsError} onOpen={onOpen} />
            ))}
          </div>
        )}
      </main>
    </section>
  );
}
