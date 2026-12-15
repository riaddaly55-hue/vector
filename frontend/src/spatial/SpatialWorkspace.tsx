/**
 * Spatial workspace (WP-SPATIAL): calibrate the camera from checkerboard views, measure on the board's plane,
 * and place AR anchors that are drawn back onto a captured still.
 *
 * Privacy: this component never starts the camera. "Capture view" is enabled only while the camera the user
 * started in the Perception workspace (behind its consent dialog) is live, and copies one still frame into a
 * canvas in this page. Corner detection runs on that still in the browser; only corner and clicked pixel
 * coordinates are sent to the gateway. No face or identity processing exists here.
 *
 * When automatic detection fails (blur, glare, a partly visible board) the user can click the inner corners
 * by hand, row by row starting top-left, which feeds the same calibration.
 */
import { useEffect, useRef, useState, useSyncExternalStore } from "react";
import { useI18n } from "../i18n/I18n";
import { camera } from "../perception/camera";
import { findChessboard, toGray, type Pt } from "./corners";
import { spatialApi, toXY, type Board, type CalibrationData, type CameraParams, type MeasureData, type ProjectedAnchor, type XY } from "./api";
import "./spatial.css";

type Mode = "corners" | "manual" | "measure" | "anchor";

interface Still { canvas: HTMLCanvasElement; corners: Pt[] | null; reason: string }

export interface SpatialWorkspaceProps { onClose?: () => void }

export default function SpatialWorkspace({ onClose }: SpatialWorkspaceProps) {
  const { t } = useI18n();
  const cam = useSyncExternalStore(camera.subscribe, camera.getSnapshot);
  const [board, setBoard] = useState<Board>({ cols: 9, rows: 6, square_m: 0.025 });
  const [still, setStill] = useState<Still | null>(null);
  const [mode, setMode] = useState<Mode>("corners");
  const [clicks, setClicks] = useState<Pt[]>([]);
  const [views, setViews] = useState<XY[][]>([]);
  const [size, setSize] = useState<{ w: number; h: number } | null>(null);
  const [calib, setCalib] = useState<CalibrationData | null>(null);
  const [measured, setMeasured] = useState<MeasureData | null>(null);
  const [projected, setProjected] = useState<ProjectedAnchor[]>([]);
  const [anchorName, setAnchorName] = useState("anchor");
  const [frame, setFrame] = useState("target:board");
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<string | null>(null);
  const view = useRef<HTMLCanvasElement | null>(null);

  const expected = board.cols * board.rows;
  const boardCorners = still?.corners ?? (mode === "manual" && clicks.length === expected ? clicks : null);
  const cameraParams: CameraParams | null = calib ? { ...calib.camera, calibrated: true } : null;

  // ---- capture --------------------------------------------------------------------------------------------
  const capture = () => {
    const v = camera.video;
    if (!v || !camera.state.capturing || !v.videoWidth) {
      setMessage(t("sc.need_camera"));
      return;
    }
    const c = document.createElement("canvas");
    c.width = v.videoWidth;
    c.height = v.videoHeight;
    const ctx = c.getContext("2d", { willReadFrequently: true });
    if (!ctx) return;
    ctx.drawImage(v, 0, 0);
    const img = ctx.getImageData(0, 0, c.width, c.height);
    const r = findChessboard(toGray(img), board.cols, board.rows);
    setStill({ canvas: c, corners: r.corners, reason: r.reason });
    setClicks([]);
    setProjected([]);
    setMeasured(null);
    setMode(r.corners ? "corners" : "manual");
    setMessage(r.corners ? t("sc.found").replace("{n}", String(expected)) : t("sc.not_found").replace("{reason}", r.reason).replace("{n}", String(expected)));
  };

  // ---- drawing ----------------------------------------------------------------------------------------------
  useEffect(() => {
    const c = view.current;
    if (!c || !still) return;
    c.width = still.canvas.width;
    c.height = still.canvas.height;
    const g = c.getContext("2d");
    if (!g) return;
    const css = getComputedStyle(c);
    const tok = (name: string, fallback: string) => css.getPropertyValue(name).trim() || fallback;
    const corner = tok("--vx-accent", "#f5a623");
    const first = tok("--vx-danger", "#ff5a3c");
    const measure = tok("--vx-accent-bright", "#ffd08a");
    const anchor = tok("--vx-gold-100", "#fff1d6");
    g.drawImage(still.canvas, 0, 0);
    const dot = (p: Pt, color: string, r = 4) => {
      g.beginPath();
      g.arc(p.x + 0.5, p.y + 0.5, r, 0, 2 * Math.PI);
      g.strokeStyle = color;
      g.lineWidth = 2;
      g.stroke();
    };
    const pts = still.corners ?? clicks;
    pts.forEach((p, i) => dot(p, i === 0 ? first : corner));
    if (pts.length > 1) {
      g.beginPath();
      pts.forEach((p, i) => (i ? g.lineTo(p.x + 0.5, p.y + 0.5) : g.moveTo(p.x + 0.5, p.y + 0.5)));
      g.strokeStyle = corner;
      g.globalAlpha = 0.5;
      g.lineWidth = 1;
      g.stroke();
      g.globalAlpha = 1;
    }
    if (mode === "measure") clicks.forEach((p) => dot(p, measure, 6));
    for (const a of projected) {
      if (!a.drawable || !a.pixel) continue;
      if (a.kind === "plane" && a.corners?.every(Boolean)) {
        g.beginPath();
        a.corners.forEach((q, i) => (i ? g.lineTo(q![0] + 0.5, q![1] + 0.5) : g.moveTo(q![0] + 0.5, q![1] + 0.5)));
        g.closePath();
        g.strokeStyle = anchor;
        g.stroke();
      }
      dot({ x: a.pixel[0], y: a.pixel[1] }, anchor, 7);
      g.fillStyle = anchor;
      g.font = "14px sans-serif";
      g.fillText(a.name, a.pixel[0] + 10, a.pixel[1] - 8);
    }
  }, [still, clicks, mode, projected]);

  const pixelOf = (e: React.MouseEvent<HTMLCanvasElement>): Pt => {
    const c = e.currentTarget;
    const r = c.getBoundingClientRect();
    // the canvas is scaled to fit; convert to image pixel coordinates (pixel centres at integers)
    return { x: ((e.clientX - r.left) * c.width) / r.width - 0.5, y: ((e.clientY - r.top) * c.height) / r.height - 0.5 };
  };

  const run = async <T,>(f: () => Promise<{ execution: { status: string; error: unknown }; output: { data: T; text: string } | null }>): Promise<T | null> => {
    setBusy(true);
    setMessage(null);
    try {
      const r = await f();
      if (!r.output) {
        setMessage(`${t("sc.not_run")} ${r.execution.status}${r.execution.error ? ` (${JSON.stringify(r.execution.error)})` : ""}`);
        return null;
      }
      setMessage(r.output.text);
      return r.output.data;
    } catch (err) {
      setMessage(err instanceof Error ? err.message : String(err));
      return null;
    } finally {
      setBusy(false);
    }
  };

  const onClick = async (e: React.MouseEvent<HTMLCanvasElement>) => {
    if (!still) return;
    const p = pixelOf(e);
    if (mode === "manual") {
      if (clicks.length < expected) setClicks([...clicks, p]);
      return;
    }
    if (!cameraParams || !boardCorners) return;
    if (mode === "measure") {
      const next = clicks.length >= 2 ? [p] : [...clicks, p];
      setClicks(next);
      if (next.length === 2) {
        const d = await run(() => spatialApi.measure(cameraParams, board, toXY(boardCorners), toXY(next), Math.max(0.3, calib?.rms_px ?? 0.5)));
        if (d) setMeasured(d);
      }
    } else if (mode === "anchor") {
      const pose = await run(() => spatialApi.pose(cameraParams, board, toXY(boardCorners)));
      if (!pose) return;
      const made = await run(() => spatialApi.createAnchor({ name: anchorName, frame, pixel: [p.x, p.y], camera: cameraParams, pose: { rvec: pose.pose.rvec, tvec: pose.pose.tvec } }));
      if (made) await showAnchors();
    }
  };

  const keepView = () => {
    if (!still || !boardCorners) return;
    setViews([...views, toXY(boardCorners)]);
    setSize({ w: still.canvas.width, h: still.canvas.height });
    setMessage(t("sc.kept").replace("{n}", String(views.length + 1)));
  };

  const calibrate = async () => {
    if (!size) return;
    const d = await run(() => spatialApi.calibrate(board, size.w, size.h, views));
    if (d) setCalib(d);
  };

  const showAnchors = async () => {
    if (!cameraParams || !boardCorners) return;
    const d = await run(() => spatialApi.project(cameraParams, frame, board, toXY(boardCorners)));
    if (d) setProjected(d.anchors);
  };

  const num = (v: string, min: number) => Math.max(min, Number(v) || min);

  return (
    <section className="vx-spatial" aria-label={t("sc.title")} data-testid="spatial-calibration">
      <header className="vx-spatial-head">
        <h3>{t("sc.title")}</h3>
        <span className="vx-spatial-cam" data-capturing={cam.capturing}>{cam.capturing ? t("sc.cam_on") : t("sc.cam_off")}</span>
        {onClose && <button type="button" onClick={onClose}>{t("sc.close")}</button>}
      </header>
      <div className="vx-spatial-body">
        <div className="vx-spatial-view">
          {still ? (
            <canvas ref={view} onClick={(e) => void onClick(e)} aria-label={t("sc.still")} />
          ) : (
            <p className="vx-spatial-empty">{t("sc.empty")}</p>
          )}
        </div>
        <div className="vx-spatial-side">
          <fieldset>
            <legend>{t("sc.board")}</legend>
            <label>{t("sc.cols")} <input type="number" min={2} max={40} value={board.cols} onChange={(e) => setBoard({ ...board, cols: num(e.target.value, 2) })} /></label>
            <label>{t("sc.rows")} <input type="number" min={2} max={40} value={board.rows} onChange={(e) => setBoard({ ...board, rows: num(e.target.value, 2) })} /></label>
            <label>{t("sc.square")} <input type="number" step="0.001" min={0.001} value={board.square_m} onChange={(e) => setBoard({ ...board, square_m: num(e.target.value, 0.001) })} /></label>
          </fieldset>
          <div className="vx-spatial-actions">
            <button type="button" disabled={!cam.capturing || busy} onClick={capture}>{t("sc.capture")}</button>
            <button type="button" disabled={!still} onClick={() => { setMode("manual"); setClicks([]); setStill(still && { ...still, corners: null }); }}>{t("sc.manual")}</button>
            {mode === "manual" && <button type="button" disabled={!clicks.length} onClick={() => setClicks(clicks.slice(0, -1))}>{t("sc.undo")} ({clicks.length}/{expected})</button>}
            <button type="button" disabled={!boardCorners} onClick={keepView}>{t("sc.keep")}</button>
            <button type="button" disabled={views.length < 3 || busy} onClick={() => void calibrate()}>{t("sc.calibrate")} ({views.length})</button>
            {views.length > 0 && <button type="button" onClick={() => { setViews([]); setSize(null); }}>{t("sc.clear")}</button>}
          </div>
          {calib && (
            <dl className="vx-spatial-result">
              <dt>fx, fy</dt><dd>{calib.camera.fx.toFixed(1)} ± {calib.sigma.fx.toFixed(1)}, {calib.camera.fy.toFixed(1)} ± {calib.sigma.fy.toFixed(1)} px</dd>
              <dt>cx, cy</dt><dd>{calib.camera.cx.toFixed(1)}, {calib.camera.cy.toFixed(1)} px</dd>
              <dt>k1, k2</dt><dd>{calib.camera.k1.toFixed(4)}, {calib.camera.k2.toFixed(4)}</dd>
              <dt>{t("sc.rms")}</dt><dd>{calib.rms_px.toFixed(3)} px ({calib.views})</dd>
            </dl>
          )}
          <div className="vx-spatial-actions">
            <button type="button" disabled={!calib || !boardCorners} onClick={() => { setMode("measure"); setClicks([]); }}>{t("sc.measure")}</button>
            <label>{t("sc.anchor")} <input value={anchorName} maxLength={80} onChange={(e) => setAnchorName(e.target.value)} /></label>
            <label>{t("sc.frame")} <input value={frame} maxLength={72} onChange={(e) => setFrame(e.target.value)} /></label>
            <button type="button" disabled={!calib || !boardCorners} onClick={() => setMode("anchor")}>{t("sc.place")}</button>
            <button type="button" disabled={!calib || !boardCorners || busy} onClick={() => void showAnchors()}>{t("sc.show")}</button>
          </div>
          {measured?.distance_m != null && (
            <p className="vx-spatial-measure">
              {(measured.distance_m * 100).toFixed(2)} cm ± {((measured.distance_sigma_m ?? 0) * 100).toFixed(2)} cm (1σ, {measured.level})
            </p>
          )}
          {message && <p role="status" className="vx-spatial-msg">{message}</p>}
          <p className="vx-spatial-note">{t("sc.note")}</p>
        </div>
      </div>
    </section>
  );
}
