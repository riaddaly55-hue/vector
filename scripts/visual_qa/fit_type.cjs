// Measure the typography of reference text: font size, weight and letter spacing (Inter), plus
// ink colour and position, by rendering candidates in Chromium and correlating them with the
// reference pixels. Results feed the design tokens in frontend/src/theme/tokens.css.
//
//   node scripts/visual_qa/fit_type.cjs <reference.jpg> <items.json> <out.json>
//
// items.json: [{ "id": "dock", "text": "RESEARCH", "box": [x0, y0, x1, y1] }, ...] in reference px.
// For each item the reference ink (luma above the local background) and its ink box are measured.
// Items that share an id are fitted jointly: one weight / size / tracking per role, which becomes
// one design token (the reference itself is not perfectly consistent, so a per-string fit would
// just reproduce its noise). For every weight and a range of sizes around the measured ink height,
// tracking is solved from the ink widths, refined locally, and each candidate is correlated with the
// reference over sub-pixel offsets. The best candidate is reported with its mean correlation
// (1 = identical ink shape) and the per-item ink box, colour and baseline.
const { chromium } = require("playwright");
const fs = require("fs");
const path = require("path");

const [refPath, itemsPath, outPath] = process.argv.slice(2);
const items = JSON.parse(fs.readFileSync(itemsPath, "utf8"));
const fontDir = path.resolve(__dirname, "../../frontend/node_modules/@fontsource/inter/files");
const font = (w) => "data:font/woff2;base64," + fs.readFileSync(path.join(fontDir, `inter-latin-${w}-normal.woff2`)).toString("base64");
const WEIGHTS = [300, 400, 500, 600, 700];
// The reference JPEG is softer than a browser rendering; candidates are blurred by this sigma
// (px) before correlation so softness is not mistaken for heavier weight. Fitted globally.
const BLUR = Number(process.env.FIT_BLUR ?? "0.7");

async function fit(page, ref) {
  return page.evaluate(async ({ ref, items, fonts, WEIGHTS, BLUR }) => {
    for (const w of WEIGHTS) {
      const f = new FontFace("InterFit", `url(${fonts[w]})`, { weight: String(w) });
      document.fonts.add(await f.load());
    }
    const img = new Image();
    img.src = ref;
    await img.decode();
    const rc = document.createElement("canvas");
    rc.width = img.width; rc.height = img.height;
    const rctx = rc.getContext("2d", { willReadFrequently: true });
    rctx.drawImage(img, 0, 0);
    const lumaOf = (d, i) => d[i] * 0.299 + d[i + 1] * 0.587 + d[i + 2] * 0.114;
    const inkMap = (data, w, h, bg) => {
      const m = new Float32Array(w * h);
      for (let i = 0; i < w * h; i++) m[i] = Math.max(0, lumaOf(data, i * 4) - bg);
      return m;
    };
    const bbox = (ink, w, h, frac) => {
      let mx = 0;
      for (const v of ink) mx = Math.max(mx, v);
      const t = mx * frac;
      let x0 = w, y0 = h, x1 = -1, y1 = -1;
      for (let y = 0; y < h; y++) for (let x = 0; x < w; x++) if (ink[y * w + x] > t) { x0 = Math.min(x0, x); x1 = Math.max(x1, x); y0 = Math.min(y0, y); y1 = Math.max(y1, y); }
      return { x0, y0, x1, y1, w: x1 - x0 + 1, h: y1 - y0 + 1, max: mx };
    };
    // separable Gaussian (canvas filter blur is quantised to whole pixels, so it is done here)
    const R = Math.ceil(BLUR * 3);
    const K = Array.from({ length: 2 * R + 1 }, (_, i) => Math.exp(-0.5 * ((i - R) / (BLUR || 1)) ** 2));
    const ks = K.reduce((a, b) => a + b, 0);
    for (let i = 0; i < K.length; i++) K[i] /= ks;
    const soften = (m, W, H) => {
      if (BLUR <= 0) return m;
      const t = new Float32Array(W * H), o = new Float32Array(W * H);
      for (let y = 0; y < H; y++) for (let x = 0; x < W; x++) {
        let a = 0;
        for (let k = -R; k <= R; k++) a += K[k + R] * m[y * W + Math.min(W - 1, Math.max(0, x + k))];
        t[y * W + x] = a;
      }
      for (let y = 0; y < H; y++) for (let x = 0; x < W; x++) {
        let a = 0;
        for (let k = -R; k <= R; k++) a += K[k + R] * t[Math.min(H - 1, Math.max(0, y + k)) * W + x];
        o[y * W + x] = a;
      }
      return o;
    };
    const cc = document.createElement("canvas");
    const cctx = cc.getContext("2d", { willReadFrequently: true });
    const render = (text, weight, size, ls, W, H, ox, oy) => {
      cc.width = W; cc.height = H;
      cctx.fillStyle = "#000"; cctx.fillRect(0, 0, W, H);
      cctx.fillStyle = "#fff";
      cctx.font = `${weight} ${size}px InterFit`;
      cctx.letterSpacing = `${ls}px`;
      cctx.textBaseline = "alphabetic";
      cctx.fillText(text, ox, oy);
      return soften(inkMap(cctx.getImageData(0, 0, W, H).data, W, H, 0), W, H);
    };
    const corr = (a, b) => {
      let sa = 0, sb = 0;
      for (let i = 0; i < a.length; i++) { sa += a[i]; sb += b[i]; }
      const ma = sa / a.length, mb = sb / b.length;
      let n = 0, da = 0, db = 0;
      for (let i = 0; i < a.length; i++) { const x = a[i] - ma, y = b[i] - mb; n += x * y; da += x * x; db += y * y; }
      return da > 0 && db > 0 ? n / Math.sqrt(da * db) : 0;
    };
    const median = (a) => { const b = [...a].sort((x, y) => x - y); return b[Math.floor(b.length / 2)]; };

    const prep = items.map((it) => {
      const [x0, y0, x1, y1] = it.box;
      const W = x1 - x0, H = y1 - y0;
      const d = rctx.getImageData(x0, y0, W, H).data;
      const border = [];
      for (let x = 0; x < W; x++) border.push(lumaOf(d, x * 4), lumaOf(d, ((H - 1) * W + x) * 4));
      for (let y = 0; y < H; y++) border.push(lumaOf(d, y * W * 4), lumaOf(d, (y * W + W - 1) * 4));
      border.sort((a, b) => a - b);
      const bg = border[Math.floor(border.length / 2)];
      const ink = inkMap(d, W, H, bg);
      const rb = bbox(ink, W, H, 0.45);
      const px = [];
      for (let i = 0; i < W * H; i++) if (ink[i] > rb.max * 0.6) px.push([d[i * 4], d[i * 4 + 1], d[i * 4 + 2], ink[i]]);
      px.sort((a, b) => b[3] - a[3]);
      const top = px.slice(0, Math.max(1, Math.floor(px.length / 4)));
      const col = [0, 1, 2].map((k) => Math.round(top.reduce((s, p) => s + p[k], 0) / top.length));
      return { it, W, H, ink, rb, col, bg, n: [...it.text].length };
    });

    const fitItem = (p, weight, size, lsPx) => {
      const wide = render(p.it.text, weight, size, lsPx, p.W * 2, p.H, 4, p.H * 0.8);
      const wb = bbox(wide, p.W * 2, p.H, 0.45);
      let best = null;
      for (const fx of [-0.5, 0, 0.5]) for (const fy of [-0.5, 0, 0.5]) {
        // align the candidate's ink centre with the reference ink centre
        const ox = 4 + (p.rb.x0 + p.rb.x1) / 2 - (wb.x0 + wb.x1) / 2 + fx;
        const oy = p.H * 0.8 + (p.rb.y0 + p.rb.y1) / 2 - (wb.y0 + wb.y1) / 2 + fy;
        const c = corr(p.ink, render(p.it.text, weight, size, lsPx, p.W, p.H, ox, oy));
        if (!best || c > best.corr) best = { corr: c, ox, oy };
      }
      return best;
    };

    const out = [];
    for (const role of [...new Set(items.map((i) => i.id))]) {
      const group = prep.filter((p) => p.it.id === role);
      let best = null;
      for (const weight of WEIGHTS) {
        const s0 = median(group.map((p) => {
          const pw = Math.max(400, p.it.text.length * 90);
          return (p.rb.h / bbox(render(p.it.text, weight, 100, 0, pw, 160, 10, 120), pw, 160, 0.45).h) * 100;
        }));
        for (let s = s0 * 0.88; s <= s0 * 1.12; s += s0 * 0.01) {
          const lsEm0 = median(group.map((p) => {
            const wb = bbox(render(p.it.text, weight, s, 0, p.W * 2, p.H, 4, p.H * 0.8), p.W * 2, p.H, 0.45);
            return p.n > 1 ? (p.rb.w - wb.w) / (p.n - 1) / s : 0;
          }));
          for (let dl = -0.015; dl <= 0.0151; dl += 0.005) {
            const lsEm = lsEm0 + dl;
            const fits = group.map((p) => fitItem(p, weight, s, lsEm * s));
            const score = fits.reduce((a, f) => a + f.corr, 0) / fits.length;
            if (!best || score > best.score) best = { score, weight, size: s, lsEm, fits };
          }
        }
      }
      out.push({
        role, weight: best.weight, size: +best.size.toFixed(2), letterSpacingEm: +best.lsEm.toFixed(4), corr: +best.score.toFixed(3),
        items: group.map((p, i) => ({
          text: p.it.text, corr: +best.fits[i].corr.toFixed(3),
          inkBox: [p.it.box[0] + p.rb.x0, p.it.box[1] + p.rb.y0, p.it.box[0] + p.rb.x1, p.it.box[1] + p.rb.y1],
          baselineY: +(p.it.box[1] + best.fits[i].oy).toFixed(1), leftX: +(p.it.box[0] + best.fits[i].ox).toFixed(1),
          color: `rgb(${p.col.join(",")})`, background: Math.round(p.bg),
        })),
      });
    }
    return out;
  }, { ref, items, fonts: Object.fromEntries(WEIGHTS.map((w) => [w, font(w)])), WEIGHTS, BLUR });
}

(async () => {
  const browser = await chromium.launch({ args: ["--font-render-hinting=none"] });
  const page = await browser.newPage();
  await page.setContent("<html><body></body></html>");
  const ext = path.extname(refPath).toLowerCase() === ".png" ? "png" : "jpeg";
  const results = await fit(page, `data:image/${ext};base64,` + fs.readFileSync(refPath).toString("base64"));
  fs.writeFileSync(outPath, JSON.stringify({ blur: BLUR, roles: results }, null, 1));
  console.log(`blur ${BLUR}  overall mean corr ${(results.reduce((a, r) => a + r.corr * r.items.length, 0) / results.reduce((a, r) => a + r.items.length, 0)).toFixed(4)}`);
  for (const r of results) {
    console.log(`${r.role.padEnd(14)} w${r.weight} ${String(r.size).padStart(6)}px ls ${String(r.letterSpacingEm).padStart(7)}em  mean corr ${r.corr}`);
    for (const i of r.items) console.log(`    ${i.text.padEnd(20)} corr ${i.corr}  ${i.color}  ink ${i.inkBox}  left ${i.leftX} baseline ${i.baselineY}`);
  }
  await browser.close();
})().catch((e) => { console.error(e); process.exit(1); });
