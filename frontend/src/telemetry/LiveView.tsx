/** Live readings: a simulated device behind a simulated link, or one device of the owner, by cable to this computer or
 * through the bridge script. Nothing is sent to a device. */
import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { useI18n } from "../i18n/I18n";
import type { MessageKey } from "../i18n/messages";
import { strip, worn } from "./draw";
import { DEVICE, Feed, address, type Event } from "./feed";
import { canCable, cable, type Cable } from "./cable";
import { WAYS, type Way } from "./spec";

type Source = "bench" | "head" | "own";
const RATES = [10, 25, 50, 100, 200], FAULTS = ["none", "sensor", "bearing", "cooling"] as const, BAUDS = [9600, 19200, 57600, 115200, 230400];
/** Sliders of a link: [key, least, most, step, shown per unit, unit]. */
const SLIDES: Record<Way["kind"], [keyof Way, number, number, number, number, string][]> = {
  serial: [["bit_error", 0, 0.002, 0.00005, 1000, "‰"], ["delay_ms", 0, 300, 1, 1, "ms"]],
  radio: [["loss", 0, 0.9, 0.01, 100, "%"], ["burst", 1, 60, 1, 1, ""], ["delay_ms", 0, 300, 1, 1, "ms"], ["jitter_ms", 0, 150, 1, 1, "ms"]],
};

export function LiveView({ tabs }: { tabs: ReactNode }) {
  const { t } = useI18n(), w = useCallback((k: string) => t(`tm.${k}` as MessageKey), [t]);
  const [source, setSource] = useState<Source>("bench"), [link, setLink] = useState<Way>(WAYS.cable!), [rate, setRate] = useState(100), [target, setTarget] = useState(3000), [load, setLoad] = useState(0.8), [fault, setFault] = useState<string>("none");
  const [ahead, setAhead] = useState(true), [note, setNote] = useState<string | null>(null), [closed, setClosed] = useState(false), [turn, setTurn] = useState(0), [, tick] = useState(0), [chans, setChans] = useState(0);
  const [code, setCode] = useState<string | null>(null), [format, setFormat] = useState<"firmware" | "frames">("firmware"), [baud, setBaud] = useState(115200), [names, setNames] = useState("speed rpm 0 6000, temperature °C -40 200"), [plug, setPlug] = useState<Cable | null>(null), [held, setHeld] = useState(false);
  const wanted = useRef({ source, link, rate });
  wanted.current = { source, link, rate };
  const feed = useMemo(() => new Feed((e: Event | { type: "closed" }) => {
    if (e.type === "error" || e.type === "gone") setNote(e.message);
    if (e.type === "closed") setClosed(true);
    if (e.type === "pair") setCode(e.code);
    if (e.type === "channels") { setChans((n) => n + 1); setNote(null); if (e.source === "device") setCode(null); }
  }), []);
  const start = useCallback((s: Source) => {
    if (s === "own") feed.send({ cmd: "stop" });
    else feed.send({ cmd: "start", device: s, rate_hz: wanted.current.rate, link: wanted.current.link });
  }, [feed]);
  useEffect(() => { setClosed(false); feed.connect(); start(wanted.current.source); return () => feed.close(); }, [feed, start, turn]);
  useEffect(() => { const id = setInterval(() => tick((n) => n + 1), 250); return () => clearInterval(id); }, []);
  useEffect(() => () => plug?.close(), [plug]);

  const r = feed.record, scene = useRef<HTMLCanvasElement>(null), strips = useRef<(HTMLCanvasElement | null)[]>([]), hold = useRef(false);
  hold.current = held;
  useEffect(() => {
    let raf = 0;
    const words = { speed: w("l.speed"), winding: w("l.winding"), lost: w("l.lost"), off: w("l.off") };
    const step = (now: number) => {
      if (!hold.current) {
        strips.current.forEach((c, k) => c && strip(c, r, k, now));
        if (scene.current) worn(scene.current, r, ahead ? "ahead" : "plain", now, words);
      }
      raf = requestAnimationFrame(step);
    };
    raf = requestAnimationFrame(step);
    return () => cancelAnimationFrame(raf);
  }, [r, ahead, w]);

  const change = (x: Partial<Way>) => { const next = { ...link, ...x }; setLink(next); feed.send({ cmd: "link", link: next }); };
  const machine = (x: { target?: number; load?: number; fault?: string }) => feed.send({ cmd: "machine", ...x });
  const choose = (s: Source) => { setSource(s); setCode(null); setNote(null); plug?.close(); setPlug(null); setTarget(3000); setLoad(0.8); setFault("none"); if (s === "own") r.begin("", []); start(s); };
  const hello = () => (format === "firmware" ? { format } : { format, channels: names.split(",").map((x) => x.trim().match(/^(.*?)(?:\s+(\S+))?\s+(-?[\d.]+)\s+(-?[\d.]+)$/)).filter((m) => m !== null).map((m) => ({ name: m[1]!, unit: m[2] ?? "", low: Number(m[3]), high: Number(m[4]) })) });
  const usb = () => {
    if (!code) return;
    setNote(null);
    cable(address("/api/v1/telemetry/device"), [DEVICE, `code.${code}`], baud, hello(), (why) => { setPlug(null); if (why) setNote(why); }).then(setPlug).catch((e: Error) => setNote(e.message));
  };
  const save = () => {
    const url = URL.createObjectURL(new Blob([r.csv()], { type: "text/csv" })), a = document.createElement("a");
    a.href = url; a.download = "telemetry.csv"; a.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  };
  const sim = source !== "own", state = r.last?.[3] ?? 0, s = r.stats, age = r.last?.[2] ?? 0, latest = r.last;
  const alarms = [...(closed ? ["closed"] : r.channels.length && r.stale ? ["stale"] : []), ...(state & 1 ? ["broken"] : []), ...(state & 2 && sim ? ["hot"] : [])];
  const tiles: [string, string, boolean][] = s && r.channels.length ? [
    ["share", `${(r.share() * 100).toFixed(1)} %`, r.share() > 0.05], ["age", `${age.toFixed(0)} ms`, age > 100], ["quiet", `${r.quiet.toFixed(0)} ms`, r.stale], ["longest", `${s.longest_ms.toFixed(0)} ms`, s.longest_ms > 1000],
    ["damaged", String(s.damaged), s.damaged > 0], ["late", String(s.late), false], ["outages", String(s.outages), s.outages > 0], ["got", String(s.got), false],
  ] : [];
  const slide = (id: string, label: string, v: number, lo: number, hi: number, step: number, text: string, on: (v: number) => void) => <label key={id} className="vx-tm-slide"><span>{label}</span><input type="range" min={lo} max={hi} step={step} value={v} data-testid={`tm-${id}`} onChange={(e) => on(Number(e.target.value))} /><output><bdi>{text}</bdi></output></label>;
  return (
    <>
      <aside className="vx-ms-side">
        {tabs}
        <h3>{w("source")}</h3>
        <div className="vx-tm-pick" role="group" aria-label={w("source")}>{(["bench", "head", "own"] as const).map((x) => <button key={x} type="button" className="vx-btn" aria-pressed={source === x} data-testid={`tm-source-${x}`} onClick={() => choose(x)}>{w(`s.${x}`)}</button>)}</div>
        {sim ? <>
          <h3>{w("way")}</h3>
          <div className="vx-tm-pick two" role="group" aria-label={w("way")}>{Object.entries(WAYS).map(([k, x]) => <button key={k} type="button" className="vx-btn" aria-pressed={JSON.stringify(x) === JSON.stringify(link)} data-testid={`tm-way-${k}`} onClick={() => change(x)}>{w(`w.${k}`)}</button>)}</div>
          {SLIDES[link.kind].map(([k, lo, hi, step, per, unit]) => slide(k, w(`f.${k}`), link[k] as number, lo, hi, step, `${Number(((link[k] as number) * per).toPrecision(3))} ${unit}`, (v) => change({ [k]: v })))}
          <label className="vx-tm-slide"><span>{w("f.rate_hz")}</span><select value={rate} data-testid="tm-rate" onChange={(e) => { const v = Number(e.target.value); setRate(v); wanted.current.rate = v; start(source); if (target !== 3000 || load !== 0.8 || fault !== "none") machine({ target, load, fault }); }}>{RATES.map((x) => <option key={x}>{x}</option>)}</select></label>
          <h3>{w("machine")}</h3>
          {slide("target", w("f.target"), target, 0, 4000, 50, `${target} rpm`, (v) => { setTarget(v); machine({ target: v }); })}
          {slide("load", w("f.load"), load, 0, 3, 0.05, `${load.toFixed(2)} N·m`, (v) => { setLoad(v); machine({ load: v }); })}
          <div className="vx-tm-pick two low" role="group" aria-label={w("fault")}>{FAULTS.map((x) => <button key={x} type="button" className="vx-btn" aria-pressed={fault === x} data-testid={`tm-fault-${x}`} onClick={() => { setFault(x); machine({ fault: x }); }}>{w(`x.${x}`)}</button>)}</div>
        </> : own()}
      </aside>
      <main className="vx-ms-main vx-tm-main" data-testid="tm-live">
        {alarms.length > 0 && <p className="vx-tm-alarm" role="alert" data-testid="tm-alarm">{alarms.map((x) => <span key={x}>{x === "stale" && s ? `${w("a.stale")} ${(r.quiet / 1000).toFixed(1)} s` : w(`a.${x}`)}</span>)}{closed && <button type="button" className="vx-btn" data-testid="tm-again" onClick={() => setTurn((n) => n + 1)}>{w("again")}</button>}</p>}
        {!r.channels.length && !closed && <p className="vx-ms-dim">{w(sim ? "loading" : "own.wait")}</p>}
        {r.source === "head" && <div className="vx-tm-scene"><canvas ref={scene} role="img" aria-label={w("l.scene")} data-testid="tm-scene" /></div>}
        <div className="vx-tm-strips" key={chans} data-few={r.channels.length < 5 || undefined}>{r.channels.map((c, k) => <figure key={c.name} data-dead={r.stale || undefined}><figcaption>{r.source === "device" ? <bdi>{c.name}</bdi> : w(`c.${c.name}`)}<span className="vx-sr" data-testid={`tm-value-${k}`}>{String(latest?.[5 + k] ?? "–")} {c.unit}</span></figcaption><canvas ref={(el) => { strips.current[k] = el; }} role="img" aria-label={`${c.name} ${c.unit}`} data-testid={`tm-strip-${k}`} /></figure>)}</div>
      </main>
      <aside className="vx-ms-verify">
        <h3>{w("quality")}</h3>
        <dl className="vx-fl-tiles" data-testid="tm-tiles">{tiles.map(([k, v, bad]) => <div key={k} data-bad={bad || undefined}><dt>{w(`t.${k}`)}</dt><dd><bdi>{v}</bdi></dd></div>)}</dl>
        {r.source === "head" && <>
          <h3>{w("tag")}</h3>
          <div className="vx-tm-pick two" role="group" aria-label={w("tag")}><button type="button" className="vx-btn" aria-pressed={!ahead} data-testid="tm-plain" onClick={() => setAhead(false)}>{w("plain")}</button><button type="button" className="vx-btn" aria-pressed={ahead} data-testid="tm-ahead" onClick={() => setAhead(true)}>{w("ahead")}</button></div>
          <dl className="vx-fl-tiles">{(["plain", "ahead"] as const).map((k) => <div key={k}><dt>{w(`e.${k}`)}</dt><dd data-testid={`tm-off-${k}`}><bdi>{r.off(k)?.toFixed(2) ?? "–"}°</bdi></dd></div>)}</dl>
        </>}
        <div className="vx-tm-row"><button type="button" className="vx-btn" aria-pressed={held} data-testid="tm-hold" onClick={() => setHeld(!held)}>{w(held ? "go" : "hold")}</button><button type="button" className="vx-btn" disabled={!r.rows.length} data-testid="tm-save" onClick={save}>{w("save")}</button></div>
        {r.skipped > 0 && <p className="vx-ms-dim">{r.skipped} {w("skipped")}</p>}
        {note && <p className="vx-ms-error" role="alert" data-testid="tm-note">{note}</p>}
        <p className="vx-ms-dim">{w(sim ? "about.sim" : "about.own")}</p>
      </aside>
    </>
  );

  function own() {
    const flags = format === "firmware" ? "--firmware" : `--channels "${names.replace(/[^\p{L}\p{N} ,_.\-°%/²³·]/gu, "")}"`;
    return <>
      <h3>{w("own.sends")}</h3>
      <div className="vx-tm-pick two" role="group" aria-label={w("own.sends")}>{(["firmware", "frames"] as const).map((x) => <button key={x} type="button" className="vx-btn" aria-pressed={format === x} data-testid={`tm-format-${x}`} onClick={() => setFormat(x)}>{w(`own.${x}`)}</button>)}</div>
      {format === "frames" && <label className="vx-tm-names"><span>{w("own.names")}</span><textarea dir="ltr" rows={3} defaultValue={names} data-testid="tm-names" onBlur={(e) => setNames(e.target.value)} /></label>}
      <label className="vx-tm-slide"><span>{w("f.baud")}</span><select value={baud} data-testid="tm-baud" onChange={(e) => setBaud(Number(e.target.value))}>{BAUDS.map((x) => <option key={x}>{x}</option>)}</select></label>
      {plug ? <button type="button" className="vx-btn" data-testid="tm-unplug" onClick={() => { plug.close(); setPlug(null); }}>{w("own.end")}</button>
        : <button type="button" className="vx-btn vx-btn--primary" data-testid="tm-pair" onClick={() => { setNote(null); feed.send({ cmd: "pair" }); }}>{w("own.pair")}</button>}
      {code && !plug && <div className="vx-tm-code">
        <p>{w("own.good")}</p>
        <p className="vx-tm-warn">{w("own.restart")}</p>
        {canCable() && <button type="button" className="vx-btn vx-btn--primary" data-testid="tm-usb" onClick={usb}>{w("own.usb")}</button>}
        <p className="vx-ms-dim">{w("own.script")}</p>
        <pre dir="ltr" data-testid="tm-command">{`cd backend && uv run python ../scripts/telemetry_bridge.py ${code} /dev/ttyUSB0 --baud ${baud} ${flags}`}</pre>
      </div>}
    </>;
  }
}
export default LiveView;
