// Measure icon size and stroke weight against the reference: every app icon (real SVG from
// frontend/src/components/icons.tsx, dumped by dump_icons.mjs) is rasterised at candidate sizes and
// stroke widths and correlated with the reference crop (with the reference softness, sigma 0.62 px).
// A low best correlation means the drawing itself differs from the reference glyph.
//
//   node scripts/visual_qa/dump_icons.mjs icons.json
//   node scripts/visual_qa/fit_icons.cjs <reference.jpg> <items.json> <icons.json> <out.json>
//
// items.json: [{ "id": "rail", "icon": "IconHome", "box": [x0, y0, x1, y1] }, ...] (reference px).
// Items that share an id are fitted jointly (one size and stroke per role = one design token).
const { chromium } = require("playwright");
const fs = require("fs");

const [refPath, itemsPath, iconsPath, outPath] = process.argv.slice(2);
const items = JSON.parse(fs.readFileSync(itemsPath, "utf8"));
const icons = JSON.parse(fs.readFileSync(iconsPath, "utf8"));
const BLUR = Number(process.env.FIT_BLUR ?? "0.62");
const STROKES = [1.2, 1.35, 1.5, 1.65, 1.8, 1.95, 2.1, 2.3];

(async () => {
  const browser = await chromium.launch();
  const page = await browser.newPage();
  await page.setContent("<html><body></body></html>");
  const ref = "data:image/jpeg;base64," + fs.readFileSync(refPath).toString("base64");
  const results = await page.evaluate(async ({ ref, items, icons, BLUR, STROKES }) => {
    const img = new Image(); img.src = ref; await img.decode();
    const rc = document.createElement("canvas"); rc.width = img.width; rc.height = img.height;
    const rctx = rc.getContext("2d", { willReadFrequently: true }); rctx.drawImage(img, 0, 0);
    const lumaOf = (d, i) => d[i] * 0.299 + d[i + 1] * 0.587 + d[i + 2] * 0.114;
    const R = Math.ceil(BLUR * 3);
    const K = Array.from({ length: 2 * R + 1 }, (_, i) => Math.exp(-0.5 * ((i - R) / BLUR) ** 2));
    const ks = K.reduce((a, b) => a + b, 0); for (let i = 0; i < K.length; i++) K[i] /= ks;
    const soften = (m, W, H) => {
      const t = new Float32Array(W * H), o = new Float32Array(W * H);
      for (let y = 0; y < H; y++) for (let x = 0; x < W; x++) { let a = 0; for (let k = -R; k <= R; k++) a += K[k + R] * m[y * W + Math.min(W - 1, Math.max(0, x + k))]; t[y * W + x] = a; }
      for (let y = 0; y < H; y++) for (let x = 0; x < W; x++) { let a = 0; for (let k = -R; k <= R; k++) a += K[k + R] * t[Math.min(H - 1, Math.max(0, y + k)) * W + x]; o[y * W + x] = a; }
      return o;
    };
    const inkMap = (d, W, H, bg) => { const m = new Float32Array(W * H); for (let i = 0; i < W * H; i++) m[i] = Math.max(0, lumaOf(d, i * 4) - bg); return m; };
    const bbox = (ink, W, H, frac) => {
      let mx = 0; for (const v of ink) mx = Math.max(mx, v);
      let x0 = W, y0 = H, x1 = -1, y1 = -1;
      for (let y = 0; y < H; y++) for (let x = 0; x < W; x++) if (ink[y * W + x] > mx * frac) { x0 = Math.min(x0, x); x1 = Math.max(x1, x); y0 = Math.min(y0, y); y1 = Math.max(y1, y); }
      return { x0, y0, x1, y1, w: x1 - x0 + 1, h: y1 - y0 + 1, cx: (x0 + x1) / 2, cy: (y0 + y1) / 2 };
    };
    const corr = (a, b) => {
      let sa = 0, sb = 0; for (let i = 0; i < a.length; i++) { sa += a[i]; sb += b[i]; }
      const ma = sa / a.length, mb = sb / b.length; let n = 0, da = 0, db = 0;
      for (let i = 0; i < a.length; i++) { const x = a[i] - ma, y = b[i] - mb; n += x * y; da += x * x; db += y * y; }
      return da > 0 && db > 0 ? n / Math.sqrt(da * db) : 0;
    };
    const svgImg = {};
    const getImg = async (name, sw) => {
      const k = `${name}@${sw}`;
      if (!svgImg[k]) {
        const svg = icons[name].replace(/stroke="currentColor"/, 'stroke="#ffffff"').replace(/stroke-width="[\d.]+"/, `stroke-width="${sw}"`).replace(/currentColor/g, "#ffffff").replace("<svg ", '<svg xmlns="http://www.w3.org/2000/svg" ');
        const im = new Image(); im.src = "data:image/svg+xml;charset=utf-8," + encodeURIComponent(svg); await im.decode(); svgImg[k] = im;
      }
      return svgImg[k];
    };
    const cc = document.createElement("canvas"); const cctx = cc.getContext("2d", { willReadFrequently: true });
    const render = (im, size, W, H, x, y) => {
      cc.width = W; cc.height = H; cctx.fillStyle = "#000"; cctx.fillRect(0, 0, W, H);
      cctx.drawImage(im, x, y, size, size);
      return soften(inkMap(cctx.getImageData(0, 0, W, H).data, W, H, 0), W, H);
    };
    const prep = items.map((it) => {
      const [x0, y0, x1, y1] = it.box; const W = x1 - x0, H = y1 - y0;
      const d = rctx.getImageData(x0, y0, W, H).data;
      const border = [];
      for (let x = 0; x < W; x++) border.push(lumaOf(d, x * 4), lumaOf(d, ((H - 1) * W + x) * 4));
      for (let y = 0; y < H; y++) border.push(lumaOf(d, y * W * 4), lumaOf(d, (y * W + W - 1) * 4));
      border.sort((a, b) => a - b);
      const ink = inkMap(d, W, H, border[Math.floor(border.length / 2)]);
      return { it, W, H, ink, rb: bbox(ink, W, H, 0.4) };
    });
    const median = (a) => { const b = [...a].sort((x, y) => x - y); return b[Math.floor(b.length / 2)]; };
    const out = [];
    for (const role of [...new Set(items.map((i) => i.id))]) {
      const group = prep.filter((p) => p.it.id === role);
      // ink extent of each icon per px of icon size, at stroke 1.5
      const unit = [];
      for (const p of group) {
        const im = await getImg(p.it.icon, 1.5);
        const big = render(im, 240, 260, 260, 10, 10);
        const b = bbox(big, 260, 260, 0.4);
        unit.push((p.rb.w / b.w + p.rb.h / b.h) / 2 * 240);
      }
      const s0 = median(unit);
      let best = null;
      for (const sw of STROKES) {
        for (let s = s0 * 0.85; s <= s0 * 1.151; s += s0 * 0.02) {
          const fits = [];
          for (const p of group) {
            const im = await getImg(p.it.icon, sw);
            const probe = render(im, s, p.W + 40, p.H + 40, 20, 20);
            const pb = bbox(probe, p.W + 40, p.H + 40, 0.4);
            let bi = null;
            for (const fx of [-0.5, 0, 0.5]) for (const fy of [-0.5, 0, 0.5]) {
              const x = 20 + p.rb.cx - pb.cx + fx, y = 20 + p.rb.cy - pb.cy + fy;
              const c = corr(p.ink, render(im, s, p.W, p.H, x, y));
              if (!bi || c > bi.corr) bi = { corr: c, x, y };
            }
            fits.push(bi);
          }
          const score = fits.reduce((a, f) => a + f.corr, 0) / fits.length;
          if (!best || score > best.score) best = { score, sw, s, fits };
        }
      }
      out.push({
        role, size: +best.s.toFixed(2), strokeWidth: best.sw, renderedStrokePx: +(best.sw * best.s / 24).toFixed(2), corr: +best.score.toFixed(3),
        items: group.map((p, i) => ({ icon: p.it.icon, corr: +best.fits[i].corr.toFixed(3), centerX: +(p.it.box[0] + best.fits[i].x + best.s / 2).toFixed(1), centerY: +(p.it.box[1] + best.fits[i].y + best.s / 2).toFixed(1), refInk: [p.rb.w, p.rb.h] })),
      });
    }
    return out;
  }, { ref, items, icons, BLUR, STROKES });
  fs.writeFileSync(outPath, JSON.stringify(results, null, 1));
  for (const r of results) {
    console.log(`${r.role.padEnd(8)} size ${r.size}px stroke ${r.strokeWidth} (${r.renderedStrokePx}px)  mean corr ${r.corr}`);
    for (const i of r.items) console.log(`    ${i.icon.padEnd(16)} corr ${i.corr}  centre ${i.centerX},${i.centerY}  ref ink ${i.refInk}`);
  }
  await browser.close();
})().catch((e) => { console.error(e); process.exit(1); });
