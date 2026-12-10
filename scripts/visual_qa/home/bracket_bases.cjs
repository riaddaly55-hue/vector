// Render the accent bracket's basis images in Chromium, from the production build (frontend/dist).
//
//   node scripts/visual_qa/home/bracket_bases.cjs <out.json>
//
// The bracket (frontend/src/components/home/bracketModel.ts) is three additive layers whose gradient stops
// sit on 22 knots along the line. Its pixels are linear in the stop colours: strokes and blur only spread a
// colour, gradients interpolate linearly, the blur runs in sRGB values (color-interpolation-filters) and the
// layers add (plus-lighter). So the browser's own rendering of "one knot white, everything else black" is the
// exact basis for that knot, and bracket_browser_fit.py can solve all colours by least squares against the
// reference. This replaces the Python rasteriser of bracket_fit.py, whose lines came out wider and dimmer
// than Chromium draws them.
//
// Output: {width, height, layers, knots, black, bases: {glow: [...], soft: [...], core: [...]}} where every
// basis is a base64 8-bit greyscale image of the top-left 348x92 viewport px at the reference viewport
// 1671x941 (device scale 1), the area bracket_fit.py fits.
const { chromium } = require("playwright");
const fs = require("fs");
const http = require("http");
const path = require("path");

const out = process.argv[2];
if (!out) throw new Error("usage: node bracket_bases.cjs <out.json>");
const root = path.resolve(__dirname, "../../..");
const dist = path.join(root, "frontend", "dist");
const W = 348;
const H = 92;
const MIME = { ".html": "text/html", ".js": "text/javascript", ".css": "text/css", ".woff2": "font/woff2", ".woff": "font/woff", ".webp": "image/webp" };
const server = http.createServer((req, res) => {
  const u = new URL(req.url, "http://x");
  let f = path.join(dist, decodeURIComponent(u.pathname));
  if (!f.startsWith(dist) || !fs.existsSync(f) || fs.statSync(f).isDirectory()) f = path.join(dist, "index.html");
  res.writeHead(200, { "Content-Type": MIME[path.extname(f)] ?? "application/octet-stream" });
  fs.createReadStream(f).pipe(res);
});

(async () => {
  await new Promise((r) => server.listen(0, "127.0.0.1", r));
  const base = `http://127.0.0.1:${server.address().port}`;
  const browser = await chromium.launch({ args: ["--use-gl=angle", "--use-angle=swiftshader", "--enable-unsafe-swiftshader", "--font-render-hinting=none"] });
  const ctx = await browser.newContext({ viewport: { width: 1671, height: 941 }, deviceScaleFactor: 1, timezoneId: "UTC", locale: "en-US", colorScheme: "dark" });
  const page = await ctx.newPage();
  await page.goto(`${base}/#token=qa-fixture-token-000000000000000000000000`);
  await page.waitForSelector(".vx-home .vx-bracket");
  // text off; the Orb's art starts right of x = 390, outside the area
  await page.addStyleTag({ content: ".vx-home-time,.vx-home-date{display:none!important}" });
  const layout = await page.evaluate(() =>
    ["glow", "soft", "core"].map((id) => ({
      id,
      d: document.querySelectorAll(`#vx-br-${id}-d stop`).length,
      h: document.querySelectorAll(`#vx-br-${id}-h stop`).length,
    })),
  );
  const shot = async () => {
    const png = await page.screenshot({ clip: { x: 0, y: 0, width: W, height: H } });
    // decode the PNG in the page (no image library in Node), keep the red channel (stops are white)
    return page.evaluate(async (b64) => {
      const img = new Image();
      img.src = `data:image/png;base64,${b64}`;
      await img.decode();
      const c = document.createElement("canvas");
      c.width = img.width;
      c.height = img.height;
      const g = c.getContext("2d", { colorSpace: "srgb" });
      g.drawImage(img, 0, 0);
      const px = g.getImageData(0, 0, c.width, c.height).data;
      let s = "";
      for (let i = 0; i < px.length; i += 4) s += String.fromCharCode(px[i]);
      return btoa(s);
    }, png.toString("base64"));
  };
  const setKnot = (layer, knot) =>
    page.evaluate(({ layer, knot }) => {
      for (const stop of document.querySelectorAll(".vx-bracket stop")) stop.setAttribute("stop-color", "#000000");
      if (layer === null) return;
      const d = document.querySelectorAll(`#vx-br-${layer}-d stop`);
      const h = document.querySelectorAll(`#vx-br-${layer}-h stop`);
      const nd = d.length - 1; // the diagonal's last stop and the horizontal's first are the corner knot
      if (knot <= nd) d[knot].setAttribute("stop-color", "#ffffff");
      if (knot >= nd) h[knot - nd].setAttribute("stop-color", "#ffffff");
    }, { layer, knot });

  await setKnot(null, 0);
  const black = await shot();
  const bases = {};
  for (const l of layout) {
    const knots = l.d + l.h - 1;
    bases[l.id] = [];
    for (let k = 0; k < knots; k++) {
      await setKnot(l.id, k);
      bases[l.id].push(await shot());
    }
  }
  fs.writeFileSync(out, JSON.stringify({ width: W, height: H, layers: layout, black, bases }));
  console.log(JSON.stringify({ out, layers: layout.map((l) => `${l.id}: ${l.d + l.h - 1} knots`) }));
  await browser.close();
  server.close();
})().catch((e) => {
  console.error(e);
  process.exit(1);
});
