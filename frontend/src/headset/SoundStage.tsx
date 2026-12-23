/** Beam pattern of a microphone array, pictures of the sound before and after, and the sound. */
import { useEffect, useRef, useState } from "react";
import { api } from "../api/client";
import { useI18n } from "../i18n/I18n";
import type { MessageKey } from "../i18n/messages";
import { pick, type Data } from "../sensors/spec";

const TINT = ["#8a6a3a", "#ef792f", "#dca43c", "#ffe2ab"], R = 118;

export function polar(angle: number, db: number): [number, number] {
  // the talker's side is up; 0 dB at the rim, −30 dB in the middle
  const r = R * Math.max(0, 1 + db / 30), a = (angle * Math.PI) / 180;
  return [150 - r * Math.sin(a), 150 - r * Math.cos(a)];
}

function Polar({ d }: { d: Data }) {
  const { t } = useI18n(), ang = d.angle_deg as number[], rows = d.patterns as { hz: number; db: number[] }[], places = d.places_mm as number[][], most = Math.max(1, ...places.flat().map(Math.abs));
  return (
    <figure className="vx-hs-polar"><figcaption>{t("hs.s.pattern")}</figcaption>
      <svg viewBox="0 0 300 300" role="img" aria-label={t("hs.s.pattern")} data-testid="hs-polar">
        {[0, -10, -20].map((v) => <g key={v}><circle cx={150} cy={150} r={R * (1 + v / 30)} className="ring" /><text x={152} y={150 - R * (1 + v / 30) - 2}>{v} dB</text></g>)}
        {[0, 90, 180, -90].map((a) => { const [x, y] = polar(a, 5); return <text key={a} x={x} y={y + 4} textAnchor="middle">{a}°</text>; })}
        {rows.map((r, i) => <polyline key={r.hz} fill="none" stroke={TINT[i]} strokeWidth={1.8} points={r.db.map((v, k) => polar(ang[k]!, v).map((q) => q.toFixed(1)).join(",")).join(" ")} />)}
        {places.map((p, i) => <circle key={i} cx={150 - (p[1]! / most) * 20} cy={150 - (p[0]! / most) * 20} r={3} fill="#fff0cc" />)}
      </svg>
      <p className="vx-sn-key">{rows.map((r, i) => <span key={r.hz}><i style={{ background: TINT[i] }} />{r.hz >= 1000 ? `${r.hz / 1000} kHz` : `${r.hz} Hz`}</span>)}<span><i style={{ background: "#fff0cc", borderRadius: "50%", width: 8 }} />{t("hs.k.mic")}</span></p>
    </figure>
  );
}

function Spectrogram({ rows, label, db }: { rows: string[]; label: string; db: number }) {
  const ref = useRef<HTMLCanvasElement>(null);
  useEffect(() => {
    const c = ref.current, g = c?.getContext("2d");
    if (!c || !g) return;
    const h = rows.length, w = rows[0]!.length / 2, img = g.createImageData(w, h);
    c.width = w; c.height = h;
    for (let y = 0; y < h; y++) for (let x = 0; x < w; x++) { const v = Number(rows[h - 1 - y]!.slice(2 * x, 2 * x + 2)) / 99; img.data.set([Math.min(255, 14 + 420 * v ** 1.2), Math.max(0, 330 * v ** 1.6 - 22), Math.max(0, 420 * (v - 0.62)), 255], (y * w + x) * 4); }
    g.putImageData(img, 0, 0);
  }, [rows]);
  return <figure className="vx-hs-spec"><figcaption>{label}<b><bdi>{db.toFixed(1)} dB</bdi></b></figcaption><canvas ref={ref} role="img" aria-label={label} /></figure>;
}

export function SoundStage({ d, body }: { d: Data; body: Data }) {
  const { t } = useI18n(), [state, setState] = useState<"" | "busy" | "before" | "after" | "failed">(""), play = useRef<{ ctx: AudioContext; node: AudioBufferSourceNode } | null>(null), made = useRef<{ body: Data; wav: Record<string, string> } | null>(null);
  const stop = () => { const p = play.current; play.current = null; if (p) { p.node.onended = null; p.node.stop(); void p.ctx.close(); } };
  useEffect(() => stop, [d]);
  const listen = async (k: "before" | "after") => {
    stop();
    if (state === k) { setState(""); return; }
    try {
      if (made.current?.body !== body) {
        setState("busy");
        const a = await api.post<{ output: { data: Data } | null }>("/headset/microphones", { ...body, listen: true });
        if (!a.output) throw new Error("no sound");
        made.current = { body, wav: a.output.data.wav as Record<string, string> };
      }
      const raw = Uint8Array.from(atob(made.current.wav[k]!), (c) => c.charCodeAt(0)), ctx = new AudioContext(), node = ctx.createBufferSource();
      node.buffer = await ctx.decodeAudioData(raw.buffer);
      node.connect(ctx.destination);
      node.onended = () => { play.current = null; void ctx.close(); setState(""); };
      play.current = { ctx, node };
      node.start();
      setState(k);
    } catch { setState("failed"); }
  };
  const names = [["hs.k.before", "one_mic_db"], ["hs.k.array", "array_db"], ["hs.k.after", "both_db"]] as const;
  return (
    <div className="vx-hs-sound">
      <Polar d={d} />
      <div>{(pick(d, "spectrograms.rows") as string[][]).map((r, i) => <Spectrogram key={i} rows={r} label={t(names[i]![0])} db={Number(d[names[i]![1]])} />)}
        <p className="vx-ms-dim">{t("hs.s.spec")}</p>
        <div className="vx-fl-transport">{(["before", "after"] as const).map((k) => <button key={k} type="button" className="vx-btn" disabled={state === "busy"} aria-pressed={state === k} data-testid={`hs-listen-${k}`} onClick={() => void listen(k)}>{state === k ? "■" : "▶"} {t(`hs.k.${k}` as MessageKey)}</button>)}{(state === "busy" || state === "failed") && <span role="status">{t(state === "busy" ? "hs.running" : "hs.s.nosound")}</span>}</div>
      </div>
    </div>
  );
}
