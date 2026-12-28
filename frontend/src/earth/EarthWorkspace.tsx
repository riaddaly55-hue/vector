/**
 * The Earth twin workspace (standing track, docs/earth-twin.md): a 3D globe with terrain relief, USGS or SCEDC
 * earthquakes with a time scrubber, ERA5 monthly anomaly frames with a month scrubber, the curated NOAA
 * GHCN-Daily stations, the observed global temperature with a forced two-layer hindcast, the Omori–Utsu
 * aftershock fit and the energy-balance model.
 *
 * Every layer is one `earth.*` tool execution on the gateway, decided by Guardian (network reads are R2),
 * and every result is shown with its kind (observation, reanalysis, reference, model, scenario), source,
 * time coverage, resolution and retrieval origin. Nothing is fetched from the browser except the gateway.
 */
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useI18n } from "../i18n/I18n";
import type { MessageKey } from "../i18n/messages";
import { explain } from "../missions/MissionWorkspace";
import "../missions/missions.css";
import {
  earthApi,
  type Check,
  type EnergyData,
  type Era5Data,
  type GlobalTempData,
  type HindcastData,
  type RegionalData,
  type GutenbergData,
  type LayersResponse,
  type Provenance,
  type QuakeData,
  type StationData,
  type TerrainData,
  type TrendData,
  type ToolAnswer,
  type Era5Variable,
  type Region,
  ERA5_VARIABLES,
} from "./api";
import { AnomalyLegend, GlobalTempChart, HindcastChart, OmoriChart } from "./ClimateCharts";
import { decodeGrid, quakesAt, sampleField, sampleGrid, type Field, type TerrainGrid } from "./grid";
import type { Globe, GlobePick } from "./globe";
import "./earth.css";

export interface EarthWorkspaceProps {
  onClose: () => void;
}

type Loaded<D> = { data: D; provenance: Provenance } | null;
const DAY = 86_400_000;

function unwrap<D>(a: ToolAnswer<D>, t: (k: MessageKey) => string): { data: D; provenance: Provenance } {
  if (a.execution.status === "awaiting_approval") throw new Error(t("earth.awaiting"));
  if (!a.output) throw new Error(a.execution.error?.message ?? a.execution.status);
  return { data: a.output.data, provenance: a.output.provenance };
}

const signed = (v: number) => `${v > 0 ? "+" : ""}${v}`;

function fmtTime(ms: number): string {
  return new Date(ms).toISOString().slice(0, 16).replace("T", " ") + " UTC";
}

function Prov({ p }: { p: Provenance }) {
  const { t } = useI18n();
  const last = p.retrieved[p.retrieved.length - 1];
  return (
    <dl className="vx-earth-dl" data-testid={`prov-${p.layer}`}>
      <dt>{t("earth.kind")}</dt>
      <dd>
        <span className="vx-earth-kind" data-kind={p.kind}>{t(`earth.kind.${p.kind}` as MessageKey)}</span>
      </dd>
      <dt>{t("earth.source")}</dt>
      <dd>{p.citation}</dd>
      <dt>{t("earth.time")}</dt>
      <dd>{p.time_coverage}</dd>
      <dt>{t("earth.resolution")}</dt>
      <dd>{p.resolution}</dd>
      <dt>{t("earth.licence")}</dt>
      <dd>{p.licence}</dd>
      <dt>{t("earth.origin")}</dt>
      <dd>
        {t(`earth.origin.${p.origin}` as MessageKey)}
        {last?.fetched_at ? ` · ${last.fetched_at}` : ""}
      </dd>
      {p.warnings.map((w) => (
        <dd key={w} className="vx-earth-warn">{w}</dd>
      ))}
    </dl>
  );
}

function Checks({ checks }: { checks: Check[] }) {
  const { t } = useI18n();
  return (
    <ul className="vx-earth-checks" aria-label={t("earth.checks")}>
      {checks.map((c) => (
        <li key={c.name} data-passed={String(c.passed)}>
          <strong>{c.passed === null ? t("earth.info") : c.passed ? t("earth.passed") : t("earth.failed")}</strong>
          {c.caveat && (
            <span className="vx-earth-caveat" data-testid="check-caveat" title={c.caveat}>
              {" "}⚠ {t("earth.caveat")}: {c.caveat}
            </span>
          )}{" "}
          {c.name}:{" "}
          {JSON.stringify(c.value)} ({t("earth.ref")} {JSON.stringify(c.reference)}
          {c.tolerance ? `, ${c.tolerance}` : ""})
        </li>
      ))}
    </ul>
  );
}

/** Annual means (fit years), hindcast years with their 95 % band, and the scenario point. SVG, no library. */
function TrendChart({ d }: { d: TrendData }) {
  const W = 300, H = 110;
  const pts = [
    ...d.fit_series.map((p) => [p.year, p.observed] as const),
    ...d.hindcast.rows.map((r) => [r.year, r.observed] as const),
  ];
  const bands = [...d.hindcast.rows.map((r) => [r.year, ...r.interval_95] as const)];
  if (d.scenario) bands.push([d.scenario.year, ...d.scenario.interval_95] as const);
  const xs = [...pts.map((p) => p[0]), ...bands.map((b) => b[0])];
  const ys = [...pts.map((p) => p[1]), ...bands.flatMap((b) => [b[1], b[2]])];
  const x0 = Math.min(...xs), x1 = Math.max(...xs), y0 = Math.min(...ys), y1 = Math.max(...ys);
  const x = (v: number) => ((v - x0) / Math.max(x1 - x0, 1)) * W;
  const y = (v: number) => H - ((v - y0) / Math.max(y1 - y0, 1e-6)) * H;
  const band =
    bands.map((b, i) => `${i ? "L" : "M"}${x(b[0]).toFixed(1)},${y(b[2]).toFixed(1)}`).join("") +
    [...bands].reverse().map((b) => `L${x(b[0]).toFixed(1)},${y(b[1]).toFixed(1)}`).join("") +
    "Z";
  return (
    <svg className="vx-earth-series" viewBox={`0 0 ${W} ${H}`} role="img" aria-label={`${x0}–${x1}`} data-testid="trend-chart">
      <path className="vx-earth-band" d={band} />
      {pts.map(([yr, v]) => (
        <circle key={yr} cx={x(yr)} cy={y(v)} r={1.6} data-test={yr >= d.hindcast.years[0] ? "1" : "0"} />
      ))}
      {d.scenario && <circle className="vx-earth-scenario" cx={x(d.scenario.year)} cy={y(d.scenario.value)} r={3} />}
      <text x={2} y={10}>{y1.toFixed(1)} °C</text>
      <text x={2} y={H - 2}>{y0.toFixed(1)} °C</text>
    </svg>
  );
}

/** Frequency–magnitude distribution: log10 of the cumulative count per bin and the fitted G–R line. SVG, no library. */
function FmdChart({ g }: { g: GutenbergData }) {
  const { t } = useI18n();
  const pts = g.fmd.filter((r) => r.cumulative > 0);
  if (pts.length < 2) return null;
  const W = 300, H = 110;
  const m0 = pts[0]!.magnitude, m1 = pts[pts.length - 1]!.magnitude;
  const l1 = Math.log10(pts[0]!.cumulative);
  const x = (m: number) => ((m - m0) / Math.max(m1 - m0, 1e-6)) * W;
  const y = (n: number) => H - (Math.log10(Math.max(n, 1)) / Math.max(l1, 1e-6)) * (H - 12);
  const fit = g.fit.filter((r) => r.cumulative >= 1);
  const line = fit.map((r, i) => `${i ? "L" : "M"}${x(r.magnitude).toFixed(1)},${y(r.cumulative).toFixed(1)}`).join("");
  return (
    <svg className="vx-earth-series" viewBox={`0 0 ${W} ${H}`} role="img" aria-label={t("earth.gr_chart")} data-testid="fmd-chart">
      <line className="vx-earth-mc" x1={x(g.completeness_magnitude)} x2={x(g.completeness_magnitude)} y1={0} y2={H} />
      {line && <path d={line} />}
      {pts.map((r) => (
        <circle key={r.magnitude} cx={x(r.magnitude)} cy={y(r.cumulative)} r={1.8} data-used={r.magnitude >= g.completeness_magnitude - 1e-9 ? "1" : "0"} />
      ))}
      <text x={2} y={10}>N ≥ M: {pts[0]!.cumulative}</text>
      <text x={2} y={H - 2}>M{m0} – M{m1}</text>
    </svg>
  );
}

function Gutenberg({ g, fixture, label, testId }: { g: GutenbergData; fixture: boolean; label?: string; testId?: string }) {
  const { t } = useI18n();
  return (
    <div className="vx-earth-gr" data-testid={testId ?? (fixture ? "gr-fixture" : "gr-feed")}>
      <h4>{t("earth.gr")}</h4>
      <p className="vx-ms-dim">
        <span className="vx-earth-kind" data-kind={fixture ? "fixture" : "model"}>{fixture ? "FIXTURE" : t("earth.kind.model")}</span>{" "}
        {fixture ? t("earth.gr_fixture") : (label ?? t("earth.gr_feed_label"))}
      </p>
      <dl className="vx-earth-dl">
        <dt>{t("earth.gr_b")}</dt>
        <dd>
          {g.b} ± {g.b_sigma} (95 % {g.b_95.join(" … ")})
        </dd>
        <dt>{t("earth.gr_mc")}</dt>
        <dd>
          M{g.completeness_magnitude} · {g.mc_method}
        </dd>
        <dt>{t("earth.gr_n")}</dt>
        <dd>
          {g.n_used} / {g.n_total}
        </dd>
        <dt>{t("earth.gr_a")}</dt>
        <dd>{g.a}</dd>
        {g.warnings.map((w) => (
          <dd key={w} className="vx-earth-warn">{w}</dd>
        ))}
      </dl>
      <FmdChart g={g} />
      {g.checks.length > 0 && <Checks checks={g.checks} />}
      <p className="vx-ms-dim">
        {t("earth.gr_method")}: {g.method}
      </p>
    </div>
  );
}

/** Small line chart of one station's daily values (SVG, no library). */
function Series({ time, values }: { time: string[]; values: number[] }) {
  if (values.length < 2) return null;
  const W = 300, H = 90;
  const lo = Math.min(...values), hi = Math.max(...values);
  const x = (i: number) => (i / (values.length - 1)) * W;
  const y = (v: number) => H - ((v - lo) / Math.max(hi - lo, 1e-6)) * H;
  const d = values.map((v, i) => `${i ? "L" : "M"}${x(i).toFixed(1)},${y(v).toFixed(1)}`).join("");
  return (
    <svg className="vx-earth-series" viewBox={`0 0 ${W} ${H}`} role="img" aria-label={`${time[0]} – ${time[time.length - 1]}`}>
      <path d={d} />
      <text x={2} y={10}>{hi.toFixed(1)} °C</text>
      <text x={2} y={H - 2}>{lo.toFixed(1)} °C</text>
    </svg>
  );
}

export default function EarthWorkspace({ onClose }: EarthWorkspaceProps) {
  const { t, lang } = useI18n();
  const host = useRef<HTMLDivElement>(null);
  const globe = useRef<Globe | null>(null);
  const [webgl, setWebgl] = useState<boolean | null>(null);
  const [info, setInfo] = useState<LayersResponse | null>(null);
  const [terrain, setTerrain] = useState<Loaded<TerrainData>>(null);
  const [grid, setGrid] = useState<TerrainGrid | null>(null);
  const [quakes, setQuakes] = useState<Loaded<QuakeData>>(null);
  const [feed, setFeed] = useState({ magnitude: "4.5", period: "week" });
  const [show, setShow] = useState({ quakes: true, stations: true });
  const [relief, setRelief] = useState(30);
  const [scrub, setScrub] = useState<number | null>(null);
  const [playing, setPlaying] = useState(false);
  const [pick, setPick] = useState<GlobePick | null>(null);
  const [station, setStation] = useState<Loaded<StationData>>(null);
  const [year, setYear] = useState(() => new Date().getUTCFullYear() - 1);
  const [co2, setCo2] = useState(2);
  const [energy, setEnergy] = useState<Loaded<EnergyData>>(null);
  const [trendRes, setTrendRes] = useState<Loaded<TrendData>>(null);
  const [grFixture, setGrFixture] = useState<Loaded<GutenbergData>>(null);
  const [gt, setGt] = useState<Loaded<GlobalTempData>>(null);
  const [hc, setHc] = useState<Loaded<HindcastData>>(null);
  const [era, setEra] = useState<Loaded<Era5Data>>(null);
  const [eraYear, setEraYear] = useState(2016);
  const [eraVar, setEraVar] = useState<Era5Variable>("temperature");
  const [eraMean, setEraMean] = useState(false);
  const [eraIdx, setEraIdx] = useState(0);
  const [eraShow, setEraShow] = useState(true);
  const [eraPlaying, setEraPlaying] = useState(false);
  const [regional, setRegional] = useState<Loaded<RegionalData>>(null);
  const [region, setRegion] = useState<Region>("southern_california");
  const [regYear, setRegYear] = useState(2019);
  const [regAfter, setRegAfter] = useState(true);
  const [source, setSource] = useState<"usgs" | "scedc">("usgs");
  const [busy, setBusy] = useState<Record<string, boolean>>({});
  const [errors, setErrors] = useState<Record<string, string>>({});

  const task = useCallback(async (key: string, fn: () => Promise<void>) => {
    setBusy((b) => ({ ...b, [key]: true }));
    setErrors((e) => ({ ...e, [key]: "" }));
    try {
      await fn();
    } catch (e) {
      setErrors((x) => ({ ...x, [key]: e instanceof Error && !("status" in e) ? e.message : explain(e) }));
    } finally {
      setBusy((b) => ({ ...b, [key]: false }));
    }
  }, []);

  const loadTerrain = useCallback(
    () =>
      task("terrain", async () => {
        const r = unwrap(await earthApi.terrain(2, 360), t);
        setTerrain(r);
        setGrid(decodeGrid(r.data.data, r.data.width, r.data.height, r.data.nodata));
      }),
    [task, t],
  );
  const loadQuakes = useCallback(
    (f = feed) =>
      task("quakes", async () => {
        const r = unwrap(await earthApi.earthquakes(f.magnitude, f.period), t);
        setQuakes(r);
        setScrub(null);
      }),
    [task, t, feed],
  );

  // registry first (no network), then the two default layers
  useEffect(() => {
    void task("layers", async () => setInfo(await earthApi.layers()));
    void loadTerrain();
    void loadQuakes();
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

  // the globe (its own chunk), only where WebGL2 exists
  useEffect(() => {
    let live = true;
    void import("./globe").then((m) => {
      if (!live) return;
      const ok = m.hasWebGL2();
      setWebgl(ok);
      if (ok && host.current) globe.current = new m.Globe(host.current, setPick);
    });
    return () => {
      live = false;
      globe.current?.dispose();
      globe.current = null;
    };
  }, []);

  useEffect(() => {
    if (grid && globe.current) globe.current.setTerrain(grid, relief);
  }, [grid, relief, webgl]);

  useEffect(() => {
    if (info && globe.current) globe.current.setStations(info.stations);
  }, [info, webgl]);

  const events = useMemo(
    () => (source === "scedc" && regional ? regional.data.events : (quakes?.data.events ?? [])),
    [quakes, regional, source],
  );
  const range = useMemo(() => {
    if (!events.length) return null;
    return { lo: events[0]!.time_ms, hi: events[events.length - 1]!.time_ms };
  }, [events]);
  const now = scrub ?? range?.hi ?? 0;
  const visible = useMemo(() => (range ? quakesAt(events, now) : []), [events, now, range]);

  useEffect(() => {
    globe.current?.setQuakes(visible, now, DAY);
  }, [visible, now, webgl]);
  useEffect(() => {
    globe.current?.setVisible("quakes", show.quakes);
    globe.current?.setVisible("stations", show.stations);
  }, [show, webgl]);

  // play: sweep the scrubber across the feed's time span in about 12 s
  useEffect(() => {
    if (!playing || !range) return;
    const step = Math.max((range.hi - range.lo) / 120, 60_000);
    const h = window.setInterval(() => {
      setScrub((s) => {
        const next = (s ?? range.lo) + step;
        if (next >= range.hi) {
          setPlaying(false);
          return range.hi;
        }
        return next;
      });
    }, 100);
    return () => window.clearInterval(h);
  }, [playing, range]);

  // the ERA5 frame on the globe (recolours the surface, relief kept), and its month scrubber
  const frame = era ? era.data.frames[Math.min(eraIdx, era.data.frames.length - 1)] : undefined;
  const unit = era?.data.unit ?? "";
  // one colour scale for the whole year, so that months can be compared
  const meanRange = useMemo((): [number, number] | null => {
    const all = era?.data.frames.flatMap((f) => f.mean.filter((v): v is number => v !== null)).sort((a, b) => a - b);
    return all?.length ? [all[Math.floor(all.length * 0.01)]!, all[Math.floor(all.length * 0.99)]!] : null;
  }, [era]);
  const field: Field | null = useMemo(
    () =>
      era && frame
        ? { width: era.data.grid.width, height: era.data.grid.height, lon0: era.data.grid.lon0, lat0: era.data.grid.lat0, step: era.data.grid.step_deg,
            ...(eraMean && meanRange ? { values: frame.mean, range: meanRange } : { values: frame.anomaly, span: era.data.anomaly_span }) }
        : null,
    [era, frame, eraMean, meanRange],
  );
  useEffect(() => {
    globe.current?.setAnomaly(eraShow ? field : null);
  }, [field, eraShow, webgl, grid]);
  useEffect(() => {
    if (!eraPlaying || !era) return;
    const n = era.data.frames.length;
    const h = window.setInterval(() => setEraIdx((i) => (i + 1) % n), 900);
    return () => window.clearInterval(h);
  }, [eraPlaying, era]);

  const picked = pick?.kind === "quake" ? events.find((e) => e.id === pick.id) : undefined;
  const pickedStation = pick?.kind === "station" ? info?.stations.find((s) => s.id === pick.id) : undefined;
  // results belong to one station: picking another clears them, and a late answer for the
  // previous station is dropped
  const stationId = pickedStation?.id ?? null;
  const currentStation = useRef<string | null>(null);
  useEffect(() => {
    if (stationId === null) return;
    currentStation.current = stationId;
    setStation((s) => (s && s.data.station !== stationId ? null : s));
    setTrendRes((r) => (r && r.data.station !== stationId ? null : r));
  }, [stationId]);
  const loadStation = (id: string, y: number) =>
    task("station", async () => {
      const r = unwrap(await earthApi.station(id, y, "TMAX"), t);
      if (currentStation.current === id) setStation(r);
    });
  const loadTrend = (id: string) =>
    task("trend", async () => {
      const r = unwrap(await earthApi.trend(id, 2040), t);
      if (currentStation.current === id) setTrendRes(r);
    });
  const runGrFixture = () => task("gr", async () => setGrFixture(unwrap(await earthApi.gutenbergSynthetic(), t)));
  const grFeed = quakes?.data.gutenberg_richter;
  const runEnergy = () => task("energy", async () => setEnergy(unwrap(await earthApi.energy({ co2_ratio: co2, years: 50 }), t)));

  const loadGt = () => task("gt", async () => setGt(unwrap(await earthApi.globalTemperature("hadcrut5"), t)));
  const runHc = () => task("hc", async () => setHc(unwrap(await earthApi.hindcast(1990), t)));
  const loadEra = () =>
    task("era", async () => {
      const r = unwrap(await earthApi.era5(eraYear, eraVar), t);
      setEra(r);
      setEraIdx(0);
      setEraPlaying(false);
    });
  const loadRegional = () =>
    task("regional", async () => {
      const r = unwrap(await earthApi.regional(region, regYear, regAfter), t);
      setRegional(r);
      setSource("scedc");
      setScrub(null);
      const m = r.data.aftershocks?.mainshock;
      globe.current?.focus(m?.latitude ?? (region === "northern_california" ? 38.5 : 34.5), m?.longitude ?? (region === "northern_california" ? -122.0 : -118.0));
    });

  const layerInfo = (id: string) => info?.layers.find((l) => l.id === id);
  const err = (k: string) => (errors[k] ? <p className="vx-ms-error" role="alert">{errors[k]}</p> : null);

  return (
    <section className="vx-ms vx-earth" role="dialog" aria-label={t("earth.title")} data-testid="earth" dir={lang === "ar" ? "rtl" : "ltr"}>
      <header className="vx-ms-head">
        <span className="vx-ms-emblem" aria-hidden />
        <h2>{t("earth.title")}</h2>
        {info && !info.status.online && <span className="vx-ms-note">{t("earth.offline")}</span>}
        <button type="button" className="vx-ms-x" aria-label={t("earth.close")} onClick={onClose}>
          ×
        </button>
      </header>

      <aside className="vx-ms-side">
        <h3>{t("earth.layers")}</h3>
        {err("layers")}

        <div className="vx-earth-layer">
          <div className="vx-rs-row">
            <h4>{t("earth.layer.terrain")}</h4>
            <button type="button" disabled={busy.terrain} onClick={() => void loadTerrain()}>
              {busy.terrain ? t("earth.loading_layer") : t("earth.load")}
            </button>
          </div>
          {err("terrain")}
          {terrain && (
            <>
              <Prov p={terrain.provenance} />
              <Checks checks={terrain.data.checks} />
            </>
          )}
          <label className="vx-earth-field">
            {t("earth.relief")} ×{relief}
            <input type="range" min={1} max={80} value={relief} onChange={(e) => setRelief(Number(e.target.value))} />
          </label>
        </div>

        <div className="vx-earth-layer">
          <div className="vx-rs-row">
            <label>
              <input type="checkbox" checked={show.quakes} onChange={(e) => setShow((s) => ({ ...s, quakes: e.target.checked }))} />{" "}
              {t("earth.layer.quakes")}
            </label>
            <button type="button" disabled={busy.quakes} onClick={() => void loadQuakes()}>
              {busy.quakes ? t("earth.loading_layer") : t("earth.load")}
            </button>
          </div>
          <label className="vx-earth-field">
            {t("earth.feed")}{" "}
            <select
              aria-label={t("earth.feed")}
              value={`${feed.magnitude}_${feed.period}`}
              onChange={(e) => {
                const [magnitude, period] = e.target.value.split("_") as [string, string];
                const f = { magnitude, period };
                setFeed(f);
                void loadQuakes(f);
              }}
            >
              {["significant_month", "4.5_day", "4.5_week", "4.5_month", "2.5_day", "2.5_week"].map((v) => (
                <option key={v} value={v}>{v.replace("_", " · ")}</option>
              ))}
            </select>
          </label>
          {err("quakes")}
          {quakes && (
            <>
              <p className="vx-ms-dim">
                {quakes.data.count} · M{quakes.data.max_magnitude ?? "–"} · {quakes.data.skipped} {t("earth.skipped")}
              </p>
              <Prov p={quakes.provenance} />
              {grFeed && "b" in grFeed ? (
                <Gutenberg g={grFeed} fixture={false} />
              ) : grFeed ? (
                <p className="vx-ms-dim" data-testid="gr-none">
                  {t("earth.gr_none")}: {grFeed.error}
                </p>
              ) : null}
            </>
          )}
          <button type="button" disabled={busy.gr} onClick={() => void runGrFixture()}>
            {busy.gr ? t("earth.loading_layer") : t("earth.gr_synthetic")}
          </button>
          {err("gr")}
          {grFixture && <Gutenberg g={grFixture.data} fixture />}
        </div>

        <div className="vx-earth-layer" data-testid="regional-layer">
          <div className="vx-rs-row">
            <h4>{t("earth.layer.regional")}</h4>
            <button type="button" disabled={busy.regional} onClick={() => void loadRegional()}>
              {busy.regional ? t("earth.loading_layer") : t("earth.load")}
            </button>
          </div>
          <label className="vx-earth-field">
            {t("earth.region")}{" "}
            <select value={region} onChange={(e) => setRegion(e.target.value as Region)} data-testid="region">
              <option value="southern_california">{t("earth.region.south")}</option>
              <option value="northern_california">{t("earth.region.north")}</option>
            </select>
          </label>
          <label className="vx-earth-field">
            {t("earth.reg_year")}{" "}
            <input type="number" min={region === "northern_california" ? 1966 : 1932} max={new Date().getUTCFullYear()} value={regYear} onChange={(e) => setRegYear(Number(e.target.value))} />
          </label>
          <label className="vx-earth-field">
            <input type="checkbox" checked={regAfter} onChange={(e) => setRegAfter(e.target.checked)} /> {t("earth.reg_aftershocks")}
          </label>
          {regional && (
            <label className="vx-earth-field">
              {t("earth.reg_source")}{" "}
              <select
                aria-label={t("earth.reg_source")}
                value={source}
                onChange={(e) => {
                  setSource(e.target.value as "usgs" | "scedc");
                  setScrub(null);
                }}
              >
                <option value="usgs">{t("earth.source_usgs")}</option>
                <option value="scedc">{t("earth.source_scedc").replace("{name}", regional.data.region === "northern_california" ? "NCEDC" : "SCEDC")}</option>
              </select>
            </label>
          )}
          {err("regional")}
          {regional && (
            <>
              <p className="vx-ms-dim">
                {regional.data.count} · M{regional.data.max_magnitude} · {regional.data.returned} {t("earth.shown")}
              </p>
              <Prov p={regional.provenance} />
              <Gutenberg g={{ ...regional.data.gutenberg_richter, checks: regional.data.checks }} fixture={false} label={t("earth.reg_label").replace("{name}", regional.data.region === "northern_california" ? "NCEDC" : "SCEDC")} testId="gr-regional" />
              {regional.data.aftershocks && (
                <div className="vx-earth-gr" data-testid="omori">
                  <h4>{t("earth.omori")}</h4>
                  <p className="vx-ms-dim">
                    {t("earth.mainshock")}: M{regional.data.aftershocks.mainshock.magnitude} {regional.data.aftershocks.mainshock.magnitude_type} ·{" "}
                    {regional.data.aftershocks.mainshock.time}
                  </p>
                  {regional.data.aftershocks.error && <p className="vx-earth-warn">{regional.data.aftershocks.error}</p>}
                  {regional.data.aftershocks.omori && (
                    <>
                      <p>
                        <span className="vx-earth-kind" data-kind="model">{t("earth.kind.model")}</span>
                      </p>
                      <dl className="vx-earth-dl">
                        <dt>p</dt>
                        <dd>
                          {regional.data.aftershocks.omori.p} ± {regional.data.aftershocks.omori.sigma.p ?? "–"}
                        </dd>
                        <dt>c</dt>
                        <dd>
                          {regional.data.aftershocks.omori.c_days} ± {regional.data.aftershocks.omori.sigma.c ?? "–"} {t("earth.days")}
                        </dd>
                        <dt>K</dt>
                        <dd>{regional.data.aftershocks.omori.K}</dd>
                        <dt>{t("earth.omori_n")}</dt>
                        <dd>
                          {regional.data.aftershocks.omori.n} · M ≥ {regional.data.aftershocks.omori.min_magnitude} ({regional.data.aftershocks.omori.min_magnitude_rule})
                        </dd>
                        <dt>{t("earth.ks")}</dt>
                        <dd>
                          {regional.data.aftershocks.omori.ks_distance} ({regional.data.aftershocks.omori.ks_critical_5pct})
                        </dd>
                        {regional.data.aftershocks.omori.warnings.map((w) => (
                          <dd key={w} className="vx-earth-warn">{w}</dd>
                        ))}
                      </dl>
                      <OmoriChart a={regional.data.aftershocks} />
                      <p className="vx-ms-dim">{regional.data.aftershocks.omori.method}</p>
                    </>
                  )}
                </div>
              )}
            </>
          )}
        </div>

        <div className="vx-earth-layer" data-testid="era-layer">
          <div className="vx-rs-row">
            <h4>{t("earth.layer.era5")}</h4>
            <button type="button" disabled={busy.era} onClick={() => void loadEra()}>
              {busy.era ? t("earth.loading_layer") : t("earth.load")}
            </button>
          </div>
          <label className="vx-earth-field">
            {t("earth.era_var")}{" "}
            <select value={eraVar} onChange={(e) => setEraVar(e.target.value as Era5Variable)} data-testid="era-variable">
              {ERA5_VARIABLES.map((v) => (
                <option key={v} value={v}>
                  {t(`earth.var.${v}`)}
                </option>
              ))}
            </select>
          </label>
          <label className="vx-earth-field">
            {t("earth.era_year")}{" "}
            <input type="number" min={1959} max={2022} value={eraYear} onChange={(e) => setEraYear(Number(e.target.value))} />
          </label>
          <label className="vx-earth-field">
            <input type="checkbox" checked={eraShow} onChange={(e) => setEraShow(e.target.checked)} /> {t("earth.era_show")}
          </label>
          <label className="vx-earth-field">
            <input type="checkbox" checked={eraMean} onChange={(e) => setEraMean(e.target.checked)} data-testid="era-mean" /> {t("earth.era_mean")}
          </label>
          {err("era")}
          {era && frame && (
            <>
              <AnomalyLegend span={era.data.anomaly_span} unit={unit} range={eraMean ? meanRange : null} />
              <p className="vx-ms-dim" data-testid="era-frame">
                {frame.month} · {t("earth.era_global")} {frame.global_mean} {unit} · {t("earth.era_anom")} {signed(frame.global_anomaly)} {unit}
                {typeof frame.hadcrut5_anomaly === "number" ? ` · ${t("earth.era_hadcrut")} ${signed(frame.hadcrut5_anomaly)} K` : ""}
              </p>
              {typeof frame.nino34_anomaly === "number" && (
                <p data-testid="nino">
                  {t("earth.nino")} <strong>{signed(frame.nino34_anomaly)} K</strong>{" "}
                  {t(frame.nino34_anomaly >= 0.5 ? "earth.nino_warm" : frame.nino34_anomaly <= -0.5 ? "earth.nino_cold" : "earth.nino_neutral")}
                </p>
              )}
              <Prov p={era.provenance} />
              <Checks checks={era.data.checks} />
              <p className="vx-ms-dim">{era.data.method}</p>
            </>
          )}
        </div>

        <div className="vx-earth-layer">
          <label>
            <input type="checkbox" checked={show.stations} onChange={(e) => setShow((s) => ({ ...s, stations: e.target.checked }))} />{" "}
            {t("earth.layer.stations")} ({info?.stations.length ?? 0})
          </label>
          <label className="vx-earth-field">
            <select
              aria-label={t("earth.layer.stations")}
              value={pick?.kind === "station" ? pick.id : ""}
              onChange={(e) => {
                const st = info?.stations.find((x) => x.id === e.target.value);
                if (!st) return;
                setPick({ kind: "station", id: st.id, lat: st.latitude, lon: st.longitude });
                globe.current?.focus(st.latitude, st.longitude);
              }}
            >
              <option value="">–</option>
              {info?.stations.map((st) => (
                <option key={st.id} value={st.id}>
                  {st.name} ({st.country})
                </option>
              ))}
            </select>
          </label>
          {layerInfo("ghcn_daily") && (
            <p className="vx-ms-dim">
              <span className="vx-earth-kind" data-kind="observation">{t("earth.kind.observation")}</span> {layerInfo("ghcn_daily")!.citation}
            </p>
          )}
        </div>
      </aside>

      <main className="vx-ms-main vx-earth-main">
        <div className="vx-earth-globe" ref={host} data-testid="globe">
          {webgl === false && <p className="vx-ms-dim">{t("earth.no_webgl")}</p>}
        </div>
        {range && (
          <div className="vx-earth-scrub">
            <button type="button" onClick={() => setPlaying((p) => !p)} aria-pressed={playing}>
              {playing ? t("earth.pause") : t("earth.play")}
            </button>
            <input
              type="range"
              aria-label={t("earth.scrub")}
              min={range.lo}
              max={range.hi}
              step={60_000}
              value={now}
              onChange={(e) => {
                setPlaying(false);
                setScrub(Number(e.target.value));
              }}
            />
            <span data-testid="scrub-label">
              {fmtTime(now)} · {visible.length} {t("earth.shown")}
            </span>
          </div>
        )}
        {era && era.data.frames.length > 1 && (
          <div className="vx-earth-scrub">
            <button type="button" onClick={() => setEraPlaying((p) => !p)} aria-pressed={eraPlaying}>
              {eraPlaying ? t("earth.pause") : t("earth.play")}
            </button>
            <input
              type="range"
              aria-label={t("earth.era_month")}
              min={0}
              max={era.data.frames.length - 1}
              step={1}
              value={eraIdx}
              onChange={(e) => {
                setEraPlaying(false);
                setEraIdx(Number(e.target.value));
              }}
            />
            <span data-testid="era-scrub-label">
              ERA5 {t(`earth.var.${era.data.variable}`)} · {frame?.month} · {frame ? signed(frame.global_anomaly) : ""} {unit}
            </span>
          </div>
        )}
        <p className="vx-ms-dim">{t("earth.pick_hint")}</p>
      </main>

      <aside className="vx-ms-verify">
        <h3>{t("earth.inspector")}</h3>
        {picked && (
          <dl className="vx-earth-dl" data-testid="quake-detail">
            <dt>{t("earth.place")}</dt>
            <dd>{picked.place}</dd>
            <dt>{t("earth.time")}</dt>
            <dd>{picked.time}</dd>
            <dt>{t("earth.magnitude")}</dt>
            <dd>
              {picked.magnitude} {picked.magnitude_type ?? ""}
            </dd>
            <dt>{t("earth.depth")}</dt>
            <dd>{picked.depth_km ?? "–"} km</dd>
            {picked.url && (
              <dd>
                <a href={picked.url} target="_blank" rel="noreferrer noopener">{t("earth.event_page")}</a>
              </dd>
            )}
            <dd className="vx-ms-dim">{t("earth.untrusted")}</dd>
          </dl>
        )}
        {pickedStation && (
          <div data-testid="station-detail">
            <h4>
              {pickedStation.name} ({pickedStation.id})
            </h4>
            <label className="vx-earth-field">
              {t("earth.station_year")}{" "}
              <input type="number" min={1900} max={new Date().getUTCFullYear()} value={year} onChange={(e) => setYear(Number(e.target.value))} />
            </label>
            <button type="button" disabled={busy.station} onClick={() => void loadStation(pickedStation.id, year)}>
              {busy.station ? t("earth.loading_layer") : t("earth.load")}
            </button>
            {err("station")}
            <h4>{t("earth.trend")}</h4>
            <button type="button" disabled={busy.trend} onClick={() => void loadTrend(pickedStation.id)}>
              {busy.trend ? t("earth.loading_layer") : t("earth.trend_run")}
            </button>
            {err("trend")}
          </div>
        )}
        {trendRes && (
          <div className="vx-earth-layer" data-testid="trend">
            <h4>
              {trendRes.data.station_name ?? trendRes.data.station} · {t("earth.trend")}
            </h4>
            <TrendChart d={trendRes.data} />
            <dl className="vx-earth-dl">
              <dt>{t("earth.trend_slope")}</dt>
              <dd>
                {trendRes.data.fit.slope_per_decade} {t("earth.per_decade")} ({trendRes.data.fit.slope_per_decade_95.join(" … ")}) ·{" "}
                {trendRes.data.fit.years.join("–")}
              </dd>
              <dt>{t("earth.hindcast")}</dt>
              <dd>
                {trendRes.data.hindcast.years.join("–")} · {t("earth.rmse")} {trendRes.data.hindcast.rmse} °C · {t("earth.rmse_clim")}{" "}
                {trendRes.data.hindcast.rmse_climatology} °C · {t("earth.bias")} {trendRes.data.hindcast.bias} °C
              </dd>
              <dt>{t("earth.skill")}</dt>
              <dd>
                {trendRes.data.hindcast.skill_vs_climatology ?? "–"} · {trendRes.data.hindcast.inside_95}/{trendRes.data.hindcast.n_years}{" "}
                {t("earth.inside")}
              </dd>
              {trendRes.data.scenario && (
                <>
                  <dt>
                    <span className="vx-earth-kind" data-kind="scenario">{t("earth.kind.scenario")}</span> {trendRes.data.scenario.year}
                  </dt>
                  <dd>
                    {trendRes.data.scenario.value} °C ({trendRes.data.scenario.interval_95.join(" … ")}) · {t("earth.scenario_note")}
                  </dd>
                </>
              )}
            </dl>
            <Prov p={trendRes.provenance} />
          </div>
        )}
        {pick?.kind === "surface" && (
          <dl className="vx-earth-dl" data-testid="surface-detail">
            <dt>{t("earth.position")}</dt>
            <dd>
              {pick.lat.toFixed(2)}°, {pick.lon.toFixed(2)}°
            </dd>
            {grid && terrain && (
              <>
                <dt>{t("earth.layer.terrain")}</dt>
                <dd>
                  {Number.isFinite(sampleGrid(grid, pick.lat, pick.lon)) ? `${Math.round(sampleGrid(grid, pick.lat, pick.lon))} m` : "–"} ({terrain.data.width}×
                  {terrain.data.height} {t("earth.grid")}, {t("earth.kind.reference")})
                </dd>
              </>
            )}
            {field && frame && (
              <>
                <dt>ERA5 {frame.month}</dt>
                <dd data-testid="era-pick">
                  {Number.isNaN(sampleField(field, pick.lat, pick.lon)) ? "–" : sampleField(field, pick.lat, pick.lon).toFixed(2)} {unit} {eraMean ? "" : t("earth.era_anom")} ({t("earth.kind.reanalysis")})
                </dd>
              </>
            )}
          </dl>
        )}
        {station && (
          <div className="vx-earth-layer" data-testid="station-series">
            <h4>
              {station.data.station_meta?.name ?? station.data.station} · {station.data.year} · {t("earth.tmax")}
            </h4>
            <Series time={station.data.time} values={station.data.values} />
            <p>
              {station.data.days_with_data} {t("earth.days")} · {t("earth.mean")} {station.data.mean} °C · {t("earth.max")} {station.data.max} °C ·{" "}
              {t("earth.min")} {station.data.min} °C · {station.data.quality_flagged_excluded} {t("earth.flagged")}
            </p>
            <Prov p={station.provenance} />
          </div>
        )}

        <h3>{t("earth.climate")}</h3>
        <div className="vx-earth-field">
          <button type="button" disabled={busy.gt} onClick={() => void loadGt()}>
            {busy.gt ? t("earth.loading_layer") : t("earth.gt_load")}
          </button>
          <button type="button" disabled={busy.hc} onClick={() => void runHc()}>
            {busy.hc ? t("earth.loading_layer") : t("earth.hc_run")}
          </button>
        </div>
        {err("gt")}
        {gt && (
          <div className="vx-earth-layer" data-testid="global-temp">
            <h4>{gt.data.dataset_name}</h4>
            <GlobalTempChart d={gt.data} />
            <dl className="vx-earth-dl">
              <dt>{t("earth.gt_latest")}</dt>
              <dd>
                {gt.data.latest_month}
                {gt.data.incomplete_years.map((y) => ` · ${y.year}: ${y.months}/12, ${t("earth.gt_incomplete")}`).join("")}
              </dd>
            </dl>
            <Checks checks={gt.data.checks} />
            <Prov p={gt.provenance} />
          </div>
        )}
        {err("hc")}
        {hc && (
          <div className="vx-earth-layer" data-testid="hindcast">
            <p>
              <span className="vx-earth-kind" data-kind="model">{t("earth.kind.model")}</span> {hc.data.observed_label}
            </p>
            <HindcastChart d={hc.data} />
            <p className="vx-ms-dim">{t("earth.hc_chart")}</p>
            <dl className="vx-earth-dl">
              <dt>{t("earth.hc_lambda")}</dt>
              <dd>{hc.data.lambda_w_m2_k} W m⁻² K⁻¹</dd>
              <dt>{t("earth.hc_ecs")}</dt>
              <dd>{hc.data.implied_ecs_k} K</dd>
              <dt>{t("earth.hc_fit")}</dt>
              <dd>
                {hc.data.fit.years.join("–")} · {t("earth.rmse")} {hc.data.fit.rmse} °C
              </dd>
              <dt>{t("earth.hindcast")}</dt>
              <dd>
                {hc.data.hindcast.years.join("–")} · {t("earth.rmse")} {hc.data.hindcast.rmse} °C · {t("earth.bias")} {hc.data.hindcast.bias} °C
              </dd>
              <dt>{t("earth.skill")}</dt>
              <dd>
                {hc.data.hindcast.skill_vs_climatology} · {t("earth.hc_skill_lin")} {hc.data.hindcast.skill_vs_linear_trend}
              </dd>
              <dt>{t("earth.hc_cmip")}</dt>
              <dd>
                λ {hc.data.uncalibrated_cmip5_mean.lambda_w_m2_k} · {t("earth.rmse")} {hc.data.uncalibrated_cmip5_mean.rmse} °C
              </dd>
              <dt>{t("earth.hc_forcing")}</dt>
              <dd>{hc.data.forcing_label}</dd>
            </dl>
            <Checks checks={hc.data.checks} />
            <ul className="vx-ms-dim">
              {hc.data.assumptions.map((a) => (
                <li key={a}>{a}</li>
              ))}
            </ul>
            <Prov p={hc.provenance} />
          </div>
        )}

        <h3>{t("earth.ebm")}</h3>
        <div className="vx-earth-field">
          <label>
            {t("earth.co2")}{" "}
            <input type="number" min={0.25} max={8} step={0.25} value={co2} onChange={(e) => setCo2(Number(e.target.value))} />
          </label>
          <button type="button" disabled={busy.energy} onClick={() => void runEnergy()}>
            {t("earth.run")}
          </button>
        </div>
        {err("energy")}
        {energy && (
          <div data-testid="energy">
            <p>
              <span className="vx-earth-kind" data-kind={energy.data.kind}>{t(`earth.kind.${energy.data.kind}` as MessageKey)}</span>
            </p>
            <dl className="vx-earth-dl">
              <dt>{t("earth.te")}</dt>
              <dd>{energy.data.effective_temperature_k} K</dd>
              <dt>{t("earth.ts")}</dt>
              <dd>{energy.data.surface_temperature_equilibrium_k} K</dd>
              <dt>{t("earth.warming")}</dt>
              <dd>{energy.data.warming_k} K</dd>
              <dt>{t("earth.tau")}</dt>
              <dd>
                {energy.data.e_folding_years} {t("earth.years")}
              </dd>
            </dl>
            <Checks checks={energy.data.checks} />
            <ul className="vx-ms-dim">
              {energy.data.assumptions.map((a) => (
                <li key={a}>{a}</li>
              ))}
            </ul>
          </div>
        )}
      </aside>
    </section>
  );
}
