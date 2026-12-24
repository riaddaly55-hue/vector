/** Print layers or milling levels of a forge job, with a slider over the height. */
import { useEffect, useRef, useState } from "react";
import { api } from "../api/client";
import { useI18n } from "../i18n/I18n";
import type { MessageKey } from "../i18n/messages";
import { download, jobOfExecution } from "./AssemblyView";
import type { PathsData } from "./pathsMath";
import type { PathsViewer } from "./pathsViewer";

const css = (c: number) => `#${c.toString(16).padStart(6, "0")}`;

export function PathsView({ job, executionId }: { job?: string; executionId?: string }) {
  const { t } = useI18n();
  const host = useRef<HTMLDivElement>(null), viewer = useRef<PathsViewer | null>(null);
  const [on, setOn] = useState<{ job: string; d: PathsData } | null>(null), [colours, setColours] = useState<Record<string, number>>({});
  const [level, setLevel] = useState(0), [hidden, setHidden] = useState<ReadonlySet<string>>(new Set()), [play, setPlay] = useState(false), [problem, setProblem] = useState<string | null>(null);
  useEffect(() => {
    let live = true;
    (async () => {
      const id = job ?? (await jobOfExecution(executionId ?? "")).job, d = await api.get<PathsData>(`/forge/artifacts/${id}/paths.json`);
      if (live) { setOn({ job: id, d }); setLevel(d.levels.length); }
    })().catch((e: Error) => live && setProblem(e.message));
    return () => { live = false; };
  }, [job, executionId]);
  useEffect(() => {
    if (!on || !host.current) return;
    let live = true;
    import("./pathsViewer").then((m) => {
      if (!live || !host.current) return;
      viewer.current = new m.PathsViewer(host.current, on.d);
      setColours(m.COLOURS);
    }).catch(() => live && setProblem("webgl"));
    return () => { live = false; viewer.current?.dispose(); viewer.current = null; };
  }, [on]);
  useEffect(() => { viewer.current?.show(level, hidden); }, [level, hidden]);
  const count = on?.d.levels.length ?? 0;
  useEffect(() => {
    if (!play) return;
    const timer = window.setInterval(() => setLevel((l) => { if (l >= count) { setPlay(false); return l; } return l + 1; }), Math.max(40, 5000 / Math.max(count, 1)));
    return () => window.clearInterval(timer);
  }, [play, count]);
  if (problem) return <p className="vx-chat-meta" role="alert">{t("forge.unavailable")} ({problem})</p>;
  if (!on) return <p className="vx-chat-meta">{t("forge.loading")}</p>;
  const kinds = [...new Set(on.d.levels.flatMap((l) => Object.keys(l.paths)))], print = on.d.kind === "print", z = on.d.levels[Math.max(0, level - 1)]?.z ?? 0;
  const save = (name: string) => void download(on.job, name).catch((e: Error) => setProblem(e.message));
  return (
    <figure className="vx-part vx-forge vx-paths" data-testid="paths-view">
      <div className="vx-part-canvas" ref={host} role="img" aria-label={t(print ? "paths.print" : "paths.mill")} />
      <div className="vx-paths-row">
        <button type="button" className="vx-btn" data-testid="paths-play" onClick={() => { if (!play && level >= count) setLevel(1); setPlay((p) => !p); }}>{t(play ? "paths.stop" : "paths.play")}</button>
        <label><span>{t(print ? "paths.layer" : "paths.level")} <bdi dir="ltr">{z.toFixed(2)} mm</bdi></span>
          <input type="range" min={1} max={count} value={level} data-testid="paths-level" onChange={(e) => { setPlay(false); setLevel(Number(e.target.value)); }} /></label>
        <button type="button" className="vx-btn" data-testid="paths-save" onClick={() => save(print ? "part.gcode" : "part.nc")}>G-code</button>
      </div>
      <div className="vx-paths-row">{kinds.map((k) => <button key={k} type="button" className="vx-btn vx-paths-kind" aria-pressed={!hidden.has(k)} onClick={() => setHidden((h) => { const n = new Set(h); if (!n.delete(k)) n.add(k); return n; })}><i style={{ background: css(colours[k] ?? 0xdca43c) }} />{t(`paths.k.${k}` as MessageKey)}</button>)}</div>
    </figure>
  );
}
export default PathsView;
