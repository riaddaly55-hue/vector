/** Dev/QA harness for the studio renderer: `render-lab.html?src=<glb url>&look=studio&edges=0&dof=0`. */
import { StudioRenderer, type Look } from "../render3d/StudioRenderer";

const q = new URLSearchParams(location.search);
const host = document.getElementById("view")!;
const r = new StudioRenderer(host, {
  look: (q.get("look") as Look) || "studio",
  edges: q.get("edges") === "1",
  dof: q.get("dof") === "1",
  ao: q.get("ao") !== "0",
  bloom: q.get("bloom") !== "0",
  shadows: q.get("shadows") !== "0",
});
const state: { ready: boolean; parts: number; triangles: number; error: string | null } = { ready: false, parts: 0, triangles: 0, error: null };
(window as unknown as { __lab: unknown }).__lab = { r, state };
const src = q.get("src");
if (src) {
  fetch(src)
    .then((res) => res.arrayBuffer())
    .then((buf) => r.load(buf))
    .then((parts) => {
      state.parts = parts.length;
      state.triangles = parts.reduce((s, p) => s + p.triangles, 0);
      const ex = Number(q.get("explode") ?? 0);
      if (ex) r.setExplode(ex);
      state.ready = true;
    })
    .catch((e: unknown) => { state.error = String(e); });
}
