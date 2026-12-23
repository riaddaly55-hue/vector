/** Experiments on a model written as equations or on one of VECTOR's calculations. */
import { useCallback, useEffect, useRef, useState } from "react";
import { getJob, lab, say, startJob } from "./api";
import { ModelPicture, StudyPicture } from "./charts";
import { EXAMPLES, GOALS, KINDS, known, results, study, target, type Any, type Factor, type Output, type Run, type Setup } from "./setup";

type Word = (k: string) => string;
export function Experiment({ w, setup, setSetup, run, setRun }: { w: Word; setup: Setup; setSetup: (s: Setup) => void; run: Run | null; setRun: (r: Run) => void }) {
  const [example, setExample] = useState("beam"), [busy, setBusy] = useState<string | null>(null), [error, setError] = useState<string | null>(null), [back, setBack] = useState(false), live = useRef(true), last = useRef(0);
  useEffect(() => { live.current = true; return () => { live.current = false; }; }, []);
  const go = useCallback(async (kind: "model" | "study", s: Setup, behind = false) => {
    const id = ++last.current, mine = () => live.current && id === last.current;
    setError(null); setBusy(kind);
    try {
      if (behind) {
        let j = await startJob("study", study(s));
        while (mine() && (j.status === "queued" || j.status === "running")) { await new Promise((r) => setTimeout(r, 900)); j = await getJob(j.id); }
        if (!mine()) return;
        if (!j.output || !j.execution) throw new Error(j.error?.message ?? j.status);
        setRun({ id: j.execution, tool: j.output.tool, data: j.output.data, text: j.output.text });
      } else {
        const r = kind === "model" ? await lab("model", { ...target(s) }) : await lab("study", study(s));
        if (mine()) setRun(r);
      }
    } catch (e) { if (mine()) setError(say(e)); } finally { if (mine()) setBusy(null); }
  }, [setRun]);
  useEffect(() => { if (!run) void go("study", setup); }, []); // eslint-disable-line react-hooks/exhaustive-deps
  const put = (x: Partial<Setup>) => setSetup({ ...setup, ...x });
  const values = known(setup), names = [...new Set([...(setup.tool ? [] : results(setup.model)), ...(setup.tool && run?.data.target === setup.tool ? Object.keys(run.data.base ?? {}) : [])])];
  const factor = (i: number, x: Partial<Factor>) => put({ factors: setup.factors.map((f, k) => (k === i ? { ...f, ...x } : f)) }), output = (i: number, x: Partial<Output>) => put({ outputs: setup.outputs.map((f, k) => (k === i ? { ...f, ...x } : f)) });
  const free = Object.keys(values).filter((k) => !setup.factors.some((f) => f.name === k));
  const add = (k: string) => { const v = values[k] ?? 1; put({ factors: [...setup.factors, { name: k, low: String(Number((v > 0 ? v * 0.7 : v < 0 ? v * 1.3 : -1).toPrecision(3))), high: String(Number((v > 0 ? v * 1.3 : v < 0 ? v * 0.7 : 1).toPrecision(3))) }] }); };
  return <>
    <aside className="vx-ms-side">
      <form className="vx-fl-form vx-vl-form" onSubmit={(e) => { e.preventDefault(); void go("study", setup, back); }}>
        <label className="wide"><span>{w("example")}</span><select value={example} data-testid="vl-example" onChange={(e) => { const s = EXAMPLES[e.target.value]!; setExample(e.target.value); setSetup(s); void go("study", s); }}>{Object.keys(EXAMPLES).map((k) => <option key={k} value={k}>{w(`e.${k}`)}</option>)}</select></label>
        <div className="vx-vl-two" role="group"><button type="button" className="vx-btn" aria-pressed={!setup.tool} data-testid="vl-of-model" onClick={() => setSetup({ ...EXAMPLES.beam!, ...(setup.model ? { model: setup.model } : {}) })}>{w("of_model")}</button><button type="button" className="vx-btn" aria-pressed={!!setup.tool} data-testid="vl-of-tool" onClick={() => { if (!setup.tool) setSetup(EXAMPLES.gears!); }}>{w("of_tool")}</button></div>
        {setup.tool ? <>
          <label className="wide"><span>{w("tool")}</span><input dir="ltr" value={setup.tool} data-testid="vl-tool" onChange={(e) => put({ tool: e.target.value })} /></label>
          <label className="wide"><span>{w("args")}</span><textarea dir="ltr" rows={4} spellCheck={false} value={setup.args} data-testid="vl-args" onChange={(e) => put({ args: e.target.value })} /></label>
        </> : <>
          <label className="wide"><span>{w("equations")}</span><textarea dir="ltr" rows={9} spellCheck={false} value={setup.model} data-testid="vl-model" onChange={(e) => put({ model: e.target.value })} /></label>
          {/dt\s*=/.test(setup.model) && <label><span>{w("end")}</span><input type="number" step="any" value={setup.end} data-testid="vl-end" onChange={(e) => put({ end: e.target.value })} /></label>}
          <button type="button" className="vx-btn" disabled={busy !== null} data-testid="vl-once" onClick={() => void go("model", setup)}>{w(busy === "model" ? "running" : "once")}</button>
        </>}
        <label className="wide"><span>{w("kind")}</span><select value={setup.kind} data-testid="vl-kind" onChange={(e) => put({ kind: e.target.value as Setup["kind"] })}>{KINDS.map((k) => <option key={k} value={k}>{w(`k.${k}`)}</option>)}</select></label>
        <fieldset><legend>{w("factors")}</legend>
          {setup.factors.map((f, i) => <div key={i} className="vx-vl-row"><select dir="ltr" aria-label={w("name")} value={f.name} data-testid={`vl-factor-${i}`} onChange={(e) => factor(i, { name: e.target.value })}>{[...new Set([f.name, ...Object.keys(values)])].map((k) => <option key={k}>{k}</option>)}</select><input type="number" step="any" aria-label={`${f.name} ${w("from")}`} value={f.low} onChange={(e) => factor(i, { low: e.target.value })} /><input type="number" step="any" aria-label={`${f.name} ${w("to")}`} value={f.high} onChange={(e) => factor(i, { high: e.target.value })} /><button type="button" aria-label={`${w("drop")} ${f.name}`} onClick={() => put({ factors: setup.factors.filter((_, k) => k !== i) })}>×</button></div>)}
          {free.length > 0 && setup.factors.length < 8 && <select value="" data-testid="vl-add-factor" aria-label={w("add_factor")} onChange={(e) => e.target.value && add(e.target.value)}><option value="">{w("add_factor")}</option>{free.map((k) => <option key={k}>{k}</option>)}</select>}
        </fieldset>
        <fieldset><legend>{w("outputs")}</legend>
          <datalist id="vl-names">{names.map((k) => <option key={k} value={k} />)}</datalist>
          {setup.outputs.map((f, i) => <div key={i} className="vx-vl-row"><input dir="ltr" list="vl-names" aria-label={w("name")} value={f.name} data-testid={`vl-output-${i}`} onChange={(e) => output(i, { name: e.target.value })} /><input type="number" step="any" placeholder="≥" aria-label={`${f.name} ${w("least")}`} value={f.least} onChange={(e) => output(i, { least: e.target.value })} /><input type="number" step="any" placeholder="≤" aria-label={`${f.name} ${w("most")}`} value={f.most} data-testid={`vl-most-${i}`} onChange={(e) => output(i, { most: e.target.value })} /><button type="button" aria-label={`${w("drop")} ${f.name}`} onClick={() => put({ outputs: setup.outputs.filter((_, k) => k !== i) })}>×</button></div>)}
          {setup.outputs.length < 6 && <button type="button" className="vx-btn" data-testid="vl-add-output" onClick={() => put({ outputs: [...setup.outputs, { name: names.find((k) => !setup.outputs.some((o) => o.name === k)) ?? "", least: "", most: "" }] })}>{w("add_output")}</button>}
        </fieldset>
        {setup.kind === "best" && <label className="wide"><span>{w("goal")}</span><select value={setup.goal} data-testid="vl-goal" onChange={(e) => put({ goal: e.target.value as Setup["goal"] })}>{GOALS.map((k) => <option key={k} value={k}>{w(`g.${k}`)}</option>)}</select></label>}
        {setup.kind === "best" && setup.goal === "target" && <label><span>{w("target")}</span><input type="number" step="any" value={setup.target} onChange={(e) => put({ target: e.target.value })} /></label>}
        <label><span>{w("seconds")}</span><input type="number" min={5} max={240} value={setup.seconds} data-testid="vl-seconds" onChange={(e) => put({ seconds: e.target.value })} /></label>
        <label className="check"><input type="checkbox" checked={back} data-testid="vl-back" onChange={(e) => setBack(e.target.checked)} /><span>{w("back")}</span></label>
        <button type="submit" className="vx-btn vx-btn--primary" disabled={busy !== null || !setup.factors.length || !setup.outputs.length} data-testid="vl-run">{w(busy === "study" ? "running" : "run")}</button>
      </form>
      {error && <p className="vx-ms-error" role="alert" data-testid="vl-error" dir="auto">{error}</p>}
    </aside>
    <main className="vx-ms-main vx-fl-main vx-vl-main" aria-busy={busy !== null}>
      {!run ? <p className="vx-ms-dim">{w(busy ? "running" : "empty")}</p> : <div className="vx-vl-stack" key={run.id}>{run.tool === "lab.model" ? <ModelPicture d={run.data} /> : <StudyPicture d={run.data} />}</div>}
    </main>
  </>;
}

/** Numbers of the last run, beside the picture. */
export function Numbers({ w, run }: { w: Word; run: Run }) {
  const d = run.data, r = (d.result ?? {}) as Any, tiles: [string, number][] = [];
  if (run.tool === "lab.model") for (const k of (d.names as string[]).slice(0, 8)) tiles.push([k, d[k]]);
  else {
    if (d.kind === "best") for (const [k, v] of [...Object.entries(r.setting ?? {}), ...Object.entries(r.outputs ?? {})]) tiles.push([k, v as number]);
    if (d.kind === "map") tiles.push([w("highest"), r.most.value], [w("lowest"), r.least.value]);
    tiles.push([w("runs"), d.runs]);
  }
  return <>
    <dl className="vx-fl-tiles" data-testid="vl-tiles">{tiles.map(([k, v]) => <div key={k}><dt dir="auto">{k}</dt><dd><bdi>{typeof v === "number" ? Number(v.toPrecision(4)) : "–"}</bdi></dd></div>)}</dl>
    <p className="vx-fl-text" role="status" data-testid="vl-text" dir="ltr">{run.text}</p>
  </>;
}
