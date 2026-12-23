import { useEffect, useState } from "react";
import { getToken } from "../api/client";
import { useI18n } from "../i18n/I18n";
import { download, jobOfExecution } from "./AssemblyView";

/** A workshop drawing, light lines on the dark interface; the saved files are black on white. */
export function DrawingView({ job, executionId }: { job?: string; executionId?: string }) {
  const { t } = useI18n();
  const [on, setOn] = useState<{ job: string; url: string } | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  useEffect(() => {
    let live = true, url = "";
    (async () => {
      const id = job ?? (await jobOfExecution(executionId ?? "")).job, token = getToken();
      const res = await fetch(`/api/v1/forge/artifacts/${id}/drawing.svg`, { headers: token ? { Authorization: `Bearer ${token}` } : {}, credentials: "same-origin" });
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      url = URL.createObjectURL(new Blob([await res.text()], { type: "image/svg+xml" }));
      if (live) setOn({ job: id, url }); else URL.revokeObjectURL(url);
    })().catch((e: Error) => live && setProblem(e.message));
    return () => { live = false; if (url) URL.revokeObjectURL(url); };
  }, [job, executionId]);
  if (problem) return <p className="vx-chat-meta" role="alert">{problem}</p>;
  if (!on) return <p className="vx-chat-meta">{t("forge.loading")}</p>;
  const save = (name: string) => void download(on.job, name).catch((e: Error) => setProblem(e.message));
  return (
    <figure className="vx-drawing" data-testid="drawing">
      <a href={on.url} target="_blank" rel="noreferrer"><img src={on.url} alt={t("drawing.alt")} /></a>
      <figcaption>
        <button type="button" className="vx-btn" onClick={() => save("drawing.svg")}>SVG</button>
        <button type="button" className="vx-btn" onClick={() => save("drawing.dxf")}>DXF</button>
      </figcaption>
    </figure>
  );
}

export default DrawingView;
