/** Lamps in real units for the studio model (Directive #6 M8). */
import { useI18n } from "../i18n/I18n";
import type { MessageKey } from "../i18n/messages";
import { cctHex, luxOf, newLamp, type Glow, type Lamp, type LampKind } from "../render3d/lamps";
import "../lighting/lighting.css";

export interface LightState { lamps: Lamp[]; level: number; nits: number; exposure: number; white: number; glows: Record<string, Glow> }
export const NO_LAMPS: LightState = { lamps: [], level: 0.12, nits: 400, exposure: 0.7, white: 5000, glows: {} };
/** Illuminance that looks white: the camera follows the light at the model, ``exposure`` in stops.
 * Glowing parts count with their light at the model's radius. */
export const referenceLux = (s: LightState, radius = 200) => Math.max(1, s.lamps.reduce((a, l) => a + luxOf(l), 0) + Object.values(s.glows).reduce((a, g) => a + g.lumen / (4 * Math.PI * (radius / 1000) ** 2), 0)) / 2 ** s.exposure;
const round = (v: number) => (v >= 100 ? Math.round(v).toLocaleString("en") : v.toPrecision(2));

export function LightPanel({ s, set, radius, selected }: { s: LightState; set: (s: LightState) => void; radius: number; selected: string | null }) {
  const { t } = useI18n();
  const put = (i: number, more: Partial<Lamp>) => set({ ...s, lamps: s.lamps.map((l, j) => (j === i ? { ...l, ...more } : l)) });
  const shine = (name: string, g: Glow | null) => { const glows = { ...s.glows }; if (g) glows[name] = g; else delete glows[name]; set({ ...s, glows }); };
  const on = s.lamps.length > 0 || Object.keys(s.glows).length > 0;
  const add = () => { const n = s.lamps.length; set({ ...s, lamps: [...s.lamps, newLamp(radius, n ? { around: 35 - 110 * n, cct: n % 2 ? 2700 : 5000, lumen: 400 } : {})] }); };
  const slide = (k: string, v: number, min: number, max: number, step: number, show: string, on: (v: number) => void, test: string) => (
    <label key={k}><span>{t(`studio.light.${k}` as MessageKey)}</span><input type="range" min={min} max={max} step={step} value={v} data-testid={test} onChange={(e) => on(Number(e.target.value))} /><output>{show}</output></label>
  );
  return (
    <div className="vx-studio-light" data-testid="studio-light">
      {s.lamps.map((l, i) => (
        <div key={i} className="vx-studio-lamp" data-testid={`studio-lamp-${i}`}>
          <header><i className="vx-li-dot" style={{ background: l.hex ?? cctHex(l.cct) }} /><select value={l.kind} aria-label={t("studio.light.kind")} data-testid={`lamp-kind-${i}`} onChange={(e) => put(i, { kind: e.target.value as LampKind })}>{(["spot", "bulb", "panel"] as const).map((k) => <option key={k} value={k}>{t(`studio.light.${k}`)}</option>)}</select><button type="button" data-testid={`lamp-remove-${i}`} onClick={() => set({ ...s, lamps: s.lamps.filter((_, j) => j !== i) })}>{t("studio.light.remove")}</button></header>
          {slide("lumen", Math.log10(l.lumen), 0, 4.5, 0.02, `${round(l.lumen)} lm`, (v) => put(i, { lumen: Number((10 ** v).toPrecision(2)) }), `lamp-lumen-${i}`)}
          {!l.hex && slide("cct", l.cct, 1800, 8000, 50, `${l.cct} K`, (v) => put(i, { cct: v }), `lamp-cct-${i}`)}
          {l.kind === "spot" && slide("beam", l.beam, 5, 160, 1, `${l.beam}°`, (v) => put(i, { beam: v }), `lamp-beam-${i}`)}
          {slide("around", l.around, -180, 180, 1, `${l.around}°`, (v) => put(i, { around: v }), `lamp-around-${i}`)}
          {slide("up", l.up, -10, 89, 1, `${l.up}°`, (v) => put(i, { up: v }), `lamp-up-${i}`)}
          {slide("far", l.far, Math.round(radius * 1.2), Math.round(radius * 8), 1, `${Math.round(l.far)} mm`, (v) => put(i, { far: v }), `lamp-far-${i}`)}
          <small className="vx-ms-dim" data-testid={`lamp-lux-${i}`}>{t("studio.light.lux")} <bdi>{round(luxOf(l))} lx</bdi></small>
        </div>
      ))}
      <button type="button" data-testid="studio-add-lamp" disabled={s.lamps.length >= 6} onClick={add}>{t("studio.light.add")}</button>
      <button type="button" data-testid="studio-add-glow" disabled={!selected || selected in s.glows || Object.keys(s.glows).length >= 8} title={t("studio.light.glowHint")} onClick={() => selected && shine(selected, { lumen: 100, cct: 3000 })}>{t("studio.light.glow")}</button>
      {on && <>
        {Object.entries(s.glows).map(([name, g]) => (
          <div key={name} className="vx-studio-lamp" data-testid={`studio-glow-${name}`}>
            <header><i className="vx-li-dot" style={{ background: cctHex(g.cct) }} /><bdi>{name}</bdi><button type="button" onClick={() => shine(name, null)}>{t("studio.light.remove")}</button></header>
            {slide("lumen", Math.log10(g.lumen), -1, 4, 0.02, `${round(g.lumen)} lm`, (v) => shine(name, { ...g, lumen: Number((10 ** v).toPrecision(2)) }), "glow-lumen")}
            {slide("cct", g.cct, 1800, 8000, 50, `${g.cct} K`, (v) => shine(name, { ...g, cct: v }), "glow-cct")}
          </div>
        ))}
        {slide("level", s.level, 0, 1, 0.01, `${Math.round(s.level * 100)} %`, (v) => set({ ...s, level: v }), "light-level")}
        {slide("nits", Math.log10(s.nits), 0, 5, 0.02, `${round(s.nits)} cd/m²`, (v) => set({ ...s, nits: Number((10 ** v).toPrecision(2)) }), "light-nits")}
        {slide("exposure", s.exposure, -4, 4, 0.1, `${s.exposure > 0 ? "+" : ""}${s.exposure.toFixed(1)}`, (v) => set({ ...s, exposure: v }), "light-exposure")}
        {slide("white", s.white, 2500, 8000, 50, `${s.white} K`, (v) => set({ ...s, white: v }), "light-white")}
        <p className="vx-ms-dim">{t("studio.light.note")} <bdi>{round(referenceLux(s, radius))} lx</bdi></p>
      </>}
    </div>
  );
}
