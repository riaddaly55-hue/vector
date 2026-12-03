// RTL layout check on the real production build (frontend/dist).
//
//   node scripts/visual_qa/rtl_check.cjs [outdir] [--size 1600x900]
//
// Captures the canonical dashboard in English and Arabic (canonical.cjs --boxes) and verifies the
// layout the architecture requires for Arabic: "full RTL mirroring with logical CSS properties
// (orb/visuals unaffected, panels mirrored)".
//   mirror    panels, rail, dock, dock dividers, link dot and the top-bar items start at the mirrored
//             position: right edge in Arabic = stage width - left edge in English (same top)
//   fixed     the Energy Core and the command bar keep their English position
//   gaps      the top-bar items do not touch (>= 8 px apart) in either language
//   overflow  no label, value, title or name overflows its own box in either language
// Writes <outdir>/rtl-report.json and the two captures; exits 1 when a check fails.
const { execFileSync } = require("child_process");
const fs = require("fs");
const os = require("os");
const path = require("path");

const args = process.argv.slice(2);
const outdir = args[0] && !args[0].startsWith("--") ? args[0] : fs.mkdtempSync(path.join(os.tmpdir(), "vx-rtl-"));
const sizeArg = args.indexOf("--size") >= 0 ? ["--size", args[args.indexOf("--size") + 1]] : [];
fs.mkdirSync(outdir, { recursive: true });

const capture = (lang) => {
  const boxes = path.join(outdir, `boxes-${lang}.json`);
  execFileSync("node", [path.join(__dirname, "canonical.cjs"), path.join(outdir, `dashboard-${lang}.png`), "--lang", lang, "--boxes", boxes, ...sizeArg], { stdio: ["ignore", "ignore", "inherit"] });
  return JSON.parse(fs.readFileSync(boxes, "utf8"));
};
const en = capture("en");
const ar = capture("ar");
// The 1600x900 stage is scaled and centred horizontally in the viewport, so mirroring about the
// viewport centre is mirroring about the stage centre.
const [W] = en.size;
const TOL = 0.6;
const failures = [];
const checks = { mirror: 0, fixed: 0, gaps: 0, overflow: 0 };

const MIRROR = [".vx-panel", ".vx-rail-item", ".vx-dock > button", ".vx-dock-sep", ".vx-link-dot", ".vx-logo-box", ".vx-top-meta", ".vx-top-icons", ".vx-top-sep", ".vx-clock"];
for (const sel of MIRROR) {
  const a = en.boxes[sel];
  const b = ar.boxes[sel];
  if (!a?.length || a.length !== b?.length) { failures.push({ check: "mirror", sel, error: `count en ${a?.length} ar ${b?.length}` }); continue; }
  a.forEach((e, i) => {
    checks.mirror++;
    const want = W - e.box[0];
    const got = b[i].box[2];
    if (Math.abs(got - want) > TOL || Math.abs(b[i].box[1] - e.box[1]) > TOL) failures.push({ check: "mirror", sel, i, en: e.box, ar: b[i].box, want_right: want });
  });
}

for (const sel of [".vx-core-box", ".vx-command"]) {
  checks.fixed++;
  const a = en.boxes[sel]?.[0]?.box;
  const b = ar.boxes[sel]?.[0]?.box;
  if (!a || !b || a.some((v, k) => Math.abs(v - b[k]) > TOL)) failures.push({ check: "fixed", sel, en: a, ar: b });
}

const TOP = [".vx-logo-box", ".vx-top-meta", ".vx-top-icons", ".vx-top-sep", ".vx-date", ".vx-clock"];
for (const doc of [en, ar]) {
  // Absolutely positioned, shrink-to-fit items: the element box is the text box.
  const items = TOP.flatMap((sel) => (doc.boxes[sel] ?? []).map((e, i) => ({ id: `${sel}@${i}`, x0: e.box[0], x1: e.box[2] }))).sort((p, q) => p.x0 - q.x0);
  for (let i = 1; i < items.length; i++) {
    checks.gaps++;
    const gap = items[i].x0 - items[i - 1].x1;
    if (gap < 8) failures.push({ check: "gaps", lang: doc.lang, left: items[i - 1].id, right: items[i].id, gap: Math.round(gap * 10) / 10 });
  }
}

const TEXT = [".vx-panel-head h2", ".vx-sys-label", ".vx-sys-val", ".vx-module-name", ".vx-module-state", ".vx-task-name", ".vx-command input"];
for (const doc of [en, ar]) {
  for (const sel of TEXT) {
    (doc.boxes[sel] ?? []).forEach((e, i) => {
      if (!e.text || e.text[2] <= e.text[0]) return;
      checks.overflow++;
      if (e.text[0] < e.box[0] - 0.5 || e.text[2] > e.box[2] + 0.5) failures.push({ check: "overflow", lang: doc.lang, sel, i, box: e.box, text: e.text });
    });
  }
}

const report = { outdir, size: en.size, checks, failures, ok: failures.length === 0 };
fs.writeFileSync(path.join(outdir, "rtl-report.json"), JSON.stringify(report, null, 1));
console.log(JSON.stringify({ outdir, size: en.size, checks, failures: failures.length, ok: report.ok }));
if (failures.length) {
  for (const f of failures) console.log(JSON.stringify(f));
  process.exit(1);
}
