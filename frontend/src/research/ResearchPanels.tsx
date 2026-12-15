/**
 * Research workspace panels: source browsing, evidence inspection and document upload.
 *
 * Everything shown here is what the gateway stored: source rows (with the provider's metadata and why a source
 * was skipped, refused or failed), the retrieved document text (untrusted external data, shown as plain text),
 * and evidence items with their exact location in the source. The only writes are the user's own decisions:
 * marking an evidence item verified or rejected (audited) and uploading a document. Nothing here fetches from the
 * network; retrievals go through Guardian approvals in the workspace.
 */
import { useState, type ChangeEvent, type ReactNode } from "react";
import { useI18n } from "../i18n/I18n";
import type { EvidenceRow, SourceDetail, SourceRow } from "./api";

const META_KEYS = ["authors", "published", "venue", "doi", "work_type", "publication_type", "arxiv_id", "version"] as const;

const metaText = (v: unknown): string =>
  Array.isArray(v) ? v.slice(0, 6).join(", ") + (v.length > 6 ? ` +${v.length - 6}` : "") : String(v);

/** Only http(s) links are rendered as links; anything else stays text. */
const safeHref = (ref: string): string | undefined => (/^https?:\/\//i.test(ref) ? ref : undefined);

export function SourcesPanel({
  sources,
  evidence,
  onOpen,
}: {
  sources: SourceRow[];
  evidence: EvidenceRow[];
  onOpen: (id: string) => void;
}) {
  const { t } = useI18n();
  if (!sources.length) return <p className="vx-ms-dim">{t("rs.no_sources")}</p>;
  const counts = new Map<string, number>();
  for (const e of evidence) counts.set(e.source_id, (counts.get(e.source_id) ?? 0) + 1);
  return (
    <table className="vx-ms-table" data-testid="research-sources">
      <thead>
        <tr>
          <th>{t("rs.col_source")}</th>
          <th>{t("rs.col_kind")}</th>
          <th>{t("rs.col_status")}</th>
          <th>{t("rs.col_relevance")}</th>
          <th>{t("rs.col_evidence")}</th>
        </tr>
      </thead>
      <tbody>
        {sources.map((s) => (
          <tr key={s.id} data-testid="research-source" data-status={s.status}>
            <td>
              <button type="button" className="vx-rs-link" onClick={() => onOpen(s.id)}>
                {s.title || s.ref}
              </button>
            </td>
            <td>
              {s.kind} · {s.provider}
            </td>
            <td>
              {s.status}
              {s.body.error?.code ? <span className="vx-ms-dim"> ({s.body.error.code})</span> : null}
            </td>
            <td>{s.body.relevance?.current?.class ?? "—"}</td>
            <td>{counts.get(s.id) ?? 0}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

export function SourceView({
  source,
  evidence,
  highlight,
  onClose,
}: {
  source: SourceDetail;
  evidence: EvidenceRow[];
  /** an evidence item whose excerpt is marked in the document text */
  highlight?: EvidenceRow | null;
  onClose: () => void;
}) {
  const { t } = useI18n();
  const meta = source.body.provider_metadata ?? {};
  const href = safeHref(source.ref);
  const doc = source.document;
  const loc = highlight?.body.location;
  let text: ReactNode = doc?.text ?? "";
  const off = doc?.text_offset ?? 0;
  const a = loc?.char_start != null ? loc.char_start - off : -1;
  const b = loc?.char_end != null ? loc.char_end - off : -1;
  if (doc && a >= 0 && b > a && b <= doc.text.length) {
    text = (
      <>
        {doc.text.slice(0, a)}
        <mark data-testid="research-excerpt-mark">{doc.text.slice(a, b)}</mark>
        {doc.text.slice(b)}
      </>
    );
  }
  const mine = evidence.filter((e) => e.source_id === source.id);
  return (
    <div className="vx-rs-source" data-testid="research-source-detail">
      <div className="vx-rs-row">
        <h4>{source.title || source.ref}</h4>
        <button type="button" onClick={onClose}>
          {t("rs.back")}
        </button>
      </div>
      <dl className="vx-rs-dl">
        <dt>{t("rs.col_kind")}</dt>
        <dd>
          {source.kind} · {source.provider} · {t("rs.trust")} {source.trust}
        </dd>
        <dt>{t("rs.col_status")}</dt>
        <dd data-testid="research-source-status">
          {source.status}
          {source.body.error?.message ? ` · ${source.body.error.message}` : ""}
        </dd>
        <dt>{t("rs.address")}</dt>
        <dd>
          {href ? (
            <a href={href} target="_blank" rel="noreferrer noopener">
              {source.ref}
            </a>
          ) : (
            source.ref
          )}
        </dd>
        {META_KEYS.filter((k) => meta[k] != null && meta[k] !== "").map((k) => (
          <FragmentRow key={k} k={k} v={metaText(meta[k])} />
        ))}
        {source.retrieved_at && <FragmentRow k={t("rs.retrieved")} v={source.retrieved_at} />}
        {source.content_sha256 && <FragmentRow k="sha256" v={source.content_sha256} />}
        {source.body.quality?.tier && <FragmentRow k={t("rs.quality")} v={source.body.quality.tier} />}
        {source.body.title_basis && <FragmentRow k={t("rs.title_basis")} v={source.body.title_basis} />}
      </dl>
      {Array.isArray(source.body.suspicious_instructions) && source.body.suspicious_instructions.length > 0 && (
        <p className="vx-ms-error" role="note">
          {t("rs.suspicious")}
        </p>
      )}
      <p className="vx-ms-dim">
        {mine.length} {t("rs.evidence_from_source")}
      </p>
      {doc ? (
        <>
          <p className="vx-ms-dim">
            {t("rs.document")} {doc.format} · {doc.status} · {doc.text_chars} {t("rs.chars")}
            {doc.text_chars > doc.text.length ? ` · ${t("rs.truncated")} ${off}–${off + doc.text.length}` : ""}
          </p>
          <pre className="vx-rs-doc" data-testid="research-source-text">
            {text}
          </pre>
        </>
      ) : (
        <p className="vx-ms-dim">{t("rs.no_document")}</p>
      )}
    </div>
  );
}

function FragmentRow({ k, v }: { k: string; v: string }) {
  return (
    <>
      <dt>{k}</dt>
      <dd>{v}</dd>
    </>
  );
}

export function EvidencePanel({
  evidence,
  sources,
  busy,
  onShow,
  onDecide,
}: {
  evidence: EvidenceRow[];
  sources: SourceRow[];
  busy: boolean;
  onShow: (e: EvidenceRow) => void;
  onDecide: (e: EvidenceRow, status: "user_verified" | "rejected") => void;
}) {
  const { t } = useI18n();
  if (!evidence.length) return <p className="vx-ms-dim">{t("rs.no_evidence")}</p>;
  const title = new Map(sources.map((s) => [s.id, s.title || s.ref]));
  return (
    <ul className="vx-ms-list vx-rs-evidence" data-testid="research-evidence">
      {evidence.map((e) => {
        const b = e.body;
        const last = b.user_decisions?.[b.user_decisions.length - 1];
        return (
          <li key={e.id} data-testid="research-evidence-item" data-verification={e.verification_status}>
            <blockquote>{b.excerpt ?? b.claim}</blockquote>
            <div className="vx-ms-dim">
              {e.evidence_type} · {e.verification_status} · {t("rs.from")} {title.get(e.source_id) ?? e.source_id}
              {b.location?.char_start != null ? ` · ${t("rs.chars")} ${b.location.char_start}–${b.location.char_end}` : ""}
              {b.location?.page != null ? ` · p. ${b.location.page}` : ""}
            </div>
            {(b.quantities?.length || b.methods?.length || b.conditions?.length) && (
              <div className="vx-ms-dim">
                {b.quantities?.length ? `${t("rs.quantities")} ${b.quantities.map((q) => q.text).join(", ")} ` : ""}
                {b.methods?.length ? `· ${t("rs.methods")} ${b.methods.join(", ")} ` : ""}
                {b.conditions?.length ? `· ${t("rs.conditions")} ${b.conditions.join(", ")}` : ""}
              </div>
            )}
            {b.type_basis?.length ? (
              <div className="vx-ms-dim">
                {t("rs.why_type")} {b.type_basis.join("; ")}
              </div>
            ) : null}
            {last && (
              <div className="vx-ms-dim" data-testid="research-evidence-decision">
                {t("rs.your_decision")} {last.status}
              </div>
            )}
            <div>
              <button type="button" onClick={() => onShow(e)}>
                {t("rs.show_in_source")}
              </button>{" "}
              <button type="button" disabled={busy} onClick={() => onDecide(e, "user_verified")}>
                {t("rs.verify")}
              </button>{" "}
              <button type="button" disabled={busy} onClick={() => onDecide(e, "rejected")}>
                {t("rs.reject")}
              </button>
            </div>
          </li>
        );
      })}
    </ul>
  );
}

const ACCEPT = ".txt,.md,.markdown,.csv,.docx,.pdf";
export const MAX_UPLOAD_BYTES = 10 * 1024 * 1024;

/** base64 of a file's bytes (FileReader data URL without its `data:…;base64,` prefix). */
export function fileBase64(file: Blob): Promise<string> {
  return new Promise((resolve, reject) => {
    const r = new FileReader();
    r.onerror = () => reject(r.error ?? new Error("could not read the file"));
    r.onload = () => {
      const url = String(r.result ?? "");
      resolve(url.slice(url.indexOf(",") + 1));
    };
    r.readAsDataURL(file);
  });
}

export function UploadForm({
  disabled,
  onUpload,
}: {
  disabled: boolean;
  onUpload: (file: File) => Promise<void>;
}) {
  const { t } = useI18n();
  const [note, setNote] = useState<string | null>(null);
  const pick = async (ev: ChangeEvent<HTMLInputElement>) => {
    const f = ev.target.files?.[0];
    ev.target.value = "";
    if (!f) return;
    if (f.size > MAX_UPLOAD_BYTES) {
      setNote(t("rs.too_large"));
      return;
    }
    setNote(null);
    await onUpload(f);
    setNote(`${f.name}: ${t("rs.uploaded")}`);
  };
  return (
    <div className="vx-ms-form">
      <label htmlFor="rs-up">{t("rs.upload")}</label>
      <input id="rs-up" data-testid="research-upload" type="file" accept={ACCEPT} disabled={disabled} onChange={(e) => void pick(e)} />
      <p className="vx-ms-dim">{note ?? t("rs.upload_note")}</p>
    </div>
  );
}
