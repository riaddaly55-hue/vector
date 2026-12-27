import { useEffect, useState } from "react";
import { getToken } from "../api/client";
import { useI18n } from "../i18n/I18n";
import { download, jobOfExecution } from "./AssemblyView";

const sheet = (n: number) => (n === 1 ? "drawing.svg" : `drawing_${n}.svg`);

/** A workshop drawing, light lines on the dark interface; the saved files are black on white. */
export function DrawingView({ job, executionId }: { job?: string; executionId?: string }) {
  const { t } = useI18n();
  const [on, setOn] = useState<{ job: string; urls: string[] } | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  useEffect(() => {
    let live = true;
    const urls: string[] = [];
    (async () => {
      const id = job ?? (await jobOfExecution(executionId ?? "")).job, token = getToken();
      for (let n = 1, more = true; more && n <= 9; n++) { // a long hole table goes on over further sheets
        const res = await fetch(`/api/v1/forge/artifacts/${id}/${sheet(n)}`, { headers: token ? { Authorization: `Bearer ${token}` } : {}, credentials: "same-origin" });
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        const svg = await res.text();
        if (!live) return;
        urls.push(URL.createObjectURL(new Blob([svg], { type: "image/svg+xml" })));
        more = svg.includes("on the next sheet");
      }
      setOn({ job: id, urls });
    })().catch((e: Error) => live && setProblem(e.message));
    return () => { live = false; urls.forEach((u) => URL.revokeObjectURL(u)); };
  }, [job, executionId]);
  if (problem) return <p className="vx-chat-meta" role="alert">{problem}</p>;
  if (!on) return <p className="vx-chat-meta">{t("forge.loading")}</p>;
  const save = (name: string) => void download(on.job, name).catch((e: Error) => setProblem(e.message));
  return (
    <figure className="vx-drawing" data-testid="drawing">
      {on.urls.map((u, i) => <img key={u} src={u} alt={`${t("drawing.alt")}${i ? ` (${i + 1})` : ""}`} />)}
      <figcaption>
        {on.urls.map((u, i) => <button key={u} type="button" className="vx-btn" onClick={() => save(sheet(i + 1))}>SVG{i ? ` ${i + 1}` : ""}</button>)}
        <button type="button" className="vx-btn" onClick={() => save("drawing.dxf")}>DXF</button>
      </figcaption>
    </figure>
  );
}

export default DrawingView;
