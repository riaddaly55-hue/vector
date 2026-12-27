/** Virtual laboratory (Directive #8): experiments on any calculation, investigations with honest
 * records, reference cases, sources, fields and the computer. Every run goes through Guardian. */
import { useEffect, useState } from "react";
import { useI18n } from "../i18n/I18n";
import type { MessageKey } from "../i18n/messages";
import { Compare, Verdict } from "./Compare";
import { TRIALS, type Trial } from "./compare";
import { Experiment, Numbers } from "./Experiment";
import { Investigations, Keep } from "./Investigations";
import { EXAMPLES, type Run, type Setup } from "./setup";
import { Benchmarks, Computer, Fields, Sources } from "./Tables";
import "../missions/missions.css";
import "../flight/flight.css";
import "../testlab/testlab.css";
import "./vlab.css";

export const VIEWS = ["experiment", "test", "investigations", "benchmarks", "sources", "fields", "computer"] as const;
export default function VlabWorkspace({ onClose }: { onClose: () => void }) {
  const { t, lang } = useI18n(), w = (k: string) => t(`vl.${k}` as MessageKey);
  const [view, setView] = useState<(typeof VIEWS)[number]>("experiment"), [setup, setSetup] = useState<Setup>(EXAMPLES.beam!), [run, setRun] = useState<Run | null>(null), [open, setOpen] = useState(""), [trial, setTrial] = useState<Trial>(TRIALS.boiling!), [beside, setBeside] = useState<Run | null>(null);
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => { if (e.key === "Escape" && !e.defaultPrevented) { e.preventDefault(); onClose(); } };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);
  return (
    <section className="vx-ms vx-fl vx-vl" data-view={view} data-sim="" role="dialog" aria-label={w("title")} data-testid="vlab" dir={lang === "ar" ? "rtl" : "ltr"}>
      <header className="vx-ms-head">
        <span className="vx-ms-emblem" aria-hidden /><h2>{w("title")}</h2>
        <nav className="vx-vl-tabs">{VIEWS.map((v) => <button key={v} type="button" aria-pressed={view === v} data-testid={`vl-view-${v}`} onClick={() => setView(v)}>{w(`view.${v}`)}</button>)}</nav>
        <span className="vx-ms-note">{w("note")}</span>
        <button type="button" className="vx-ms-x" aria-label={w("close")} onClick={onClose}>×</button>
      </header>
      {view === "experiment" && <><Experiment w={w} setup={setup} setSetup={setSetup} run={run} setRun={setRun} /><aside className="vx-ms-verify" data-testid="vl-results">{run && <><Numbers w={w} run={run} /><Keep key={run.id} w={w} run={run} onKept={(id) => { setOpen(id); setView("investigations"); }} /></>}</aside></>}
      {view === "test" && <><Compare w={w} trialOf={trial} setTrial={setTrial} run={beside} setRun={setBeside} /><aside className="vx-ms-verify" data-testid="vl-results">{beside && <><Verdict w={w} d={beside.data} text={beside.text} /><Keep key={beside.id} w={w} run={beside} onKept={(id) => { setOpen(id); setView("investigations"); }} /></>}</aside></>}
      {view === "investigations" && <Investigations w={w} setup={setup} open={open} setOpen={setOpen} />}
      {view === "benchmarks" && <Benchmarks w={w} />}
      {view === "sources" && <Sources w={w} />}
      {view === "fields" && <Fields w={w} />}
      {view === "computer" && <Computer w={w} />}
    </section>
  );
}
