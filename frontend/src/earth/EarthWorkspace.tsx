/**
 * The Earth twin workspace (standing track, docs/earth-twin.md): a 3D globe with terrain relief, USGS
 * earthquakes with a time scrubber, the curated NOAA GHCN-Daily stations and the energy-balance model.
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
  type LayersResponse,
  type Provenance,
  type QuakeData,
  type StationData,
  type TerrainData,
  type ToolAnswer,
} from "./api";
import { decodeGrid, quakesAt, sampleGrid, type TerrainGrid } from "./grid";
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
          <strong>{c.passed === null ? t("earth.info") : c.passed ? t("earth.passed") : t("earth.failed")}</strong> {c.name}:{" "}
          {JSON.stringify(c.value)} (ref {JSON.stringify(c.reference)}
          {c.tolerance ? `, ${c.tolerance}` : ""})
        </li>
      ))}
    </ul>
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

  const events = useMemo(() => quakes?.data.events ?? [], [quakes]);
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

  const picked = pick?.kind === "quake" ? events.find((e) => e.id === pick.id) : undefined;
  const pickedStation = pick?.kind === "station" ? info?.stations.find((s) => s.id === pick.id) : undefined;
  const loadStation = (id: string, y: number) =>
    task("station", async () => setStation(unwrap(await earthApi.station(id, y, "TMAX"), t)));
  const runEnergy = () => task("energy", async () => setEnergy(unwrap(await earthApi.energy({ co2_ratio: co2, years: 50 }), t)));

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
                {quakes.data.count} · M{quakes.data.max_magnitude ?? "–"} · {quakes.data.skipped} skipped
              </p>
              <Prov p={quakes.provenance} />
            </>
          )}
        </div>

        <div className="vx-earth-layer">
          <label>
            <input type="checkbox" checked={show.stations} onChange={(e) => setShow((s) => ({ ...s, stations: e.target.checked }))} />{" "}
            {t("earth.layer.stations")} ({info?.stations.length ?? 0})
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
                  {terrain.data.height} grid, {t("earth.kind.reference")})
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
