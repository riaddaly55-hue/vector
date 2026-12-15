// Browser end-to-end run of the Integrated Preview against a REAL gateway
// (scripts/e2e/chat_stack.py --mode mock --data-dir DIR --url-file FILE).
//
//   node scripts/e2e/preview_e2e.cjs <url-file> [out-dir]
//
// Every Try panel exercised here calls the real gateway: the tool service, Guardian, the geometry/CAD,
// simulation-domain, dataset-discovery and smart-home (built-in simulator) engines, and SQLite. Nothing is
// mocked in the browser. Screenshots go to out-dir (never commit them).
const fs = require("fs");
const path = require("path");
const { chromium } = require("playwright");

const [urlFile, out] = process.argv.slice(2);
const url = fs.readFileSync(urlFile, "utf8").trim();
if (out) fs.mkdirSync(out, { recursive: true });

let failures = 0;
const check = (ok, what) => {
  console.log(`${ok ? "PASS" : "FAIL"} ${what}`);
  if (!ok) failures++;
};
const shot = async (page, name) => out && page.screenshot({ path: path.join(out, `${name}.png`) });

async function command(page, text) {
  const bar = page.locator(".vx-command input");
  await bar.fill(text);
  await bar.press("Enter");
}

/** Run one Try panel and return the text of its result (or error) block. */
async function run(page, card, id) {
  const c = page.getByTestId(`pv-card-${card}`);
  await c.scrollIntoViewIfNeeded();
  const button = c.getByTestId(`${id}-run`);
  await button.click();
  // panels are siblings inside a card: the panel's own result is the first one after its button
  const res = button.locator('xpath=following::*[@data-testid="pv-result" or @data-testid="pv-error"]');
  await res.first().waitFor({ timeout: 30000 });
  await page.waitForFunction(
    (sel) => !document.querySelector(sel)?.querySelector("button[disabled]"),
    `[data-testid="pv-card-${card}"]`,
    { timeout: 30000 },
  );
  return (await res.first().textContent()) ?? "";
}

(async () => {
  const browser = await chromium.launch();
  const ctx = await browser.newContext({ viewport: { width: 1600, height: 1000 } });
  const page = await ctx.newPage();
  const camera = [];
  await page.exposeFunction("__vxCam", (k) => camera.push(k));
  await page.addInitScript(() => {
    const md = navigator.mediaDevices;
    if (md && md.getUserMedia) {
      const orig = md.getUserMedia.bind(md);
      md.getUserMedia = (c) => {
        window.__vxCam(JSON.stringify(c));
        return orig(c);
      };
    }
  });
  const errors = [];
  page.on("pageerror", (e) => errors.push(String(e)));

  await page.goto(url);
  const open = page.getByRole("button", { name: /Open workspaces|فتح مساحات العمل/ });
  if (await open.count()) await open.first().click();
  await page.waitForFunction(() => document.querySelector(".vx-command input") && !document.querySelector(".vx-command input").disabled, null, { timeout: 20000 });

  await command(page, "open preview");
  await page.getByTestId("preview").waitFor({ timeout: 15000 });
  check(true, "the preview opens from the command bar");
  const cards = await page.locator('[data-testid^="pv-card-"]').count();
  check(cards === 22, `22 domain cards are listed (got ${cards})`);
  check((await page.locator('[data-testid^="pv-future-"]').count()) === 0, "no 'not available in this build' probes remain");
  await page.waitForTimeout(1500);
  await shot(page, "01-preview-top");

  const plate = await run(page, "cadmesh", "pv-plate");
  check(/valid/i.test(plate) && /74302\.8|7\.4302/.test(plate), `CAD plate: valid mesh, volume 74302.84 mm³ (${plate.slice(0, 160).replace(/\s+/g, " ")})`);
  await shot(page, "02-cad-plate");

  const data = await run(page, "datasets", "pv-dataset");
  check(/survived|surviv/i.test(data) && /\bx\b/.test(data) && /\by\b/.test(data), `dataset: the planted y–x relation survives (${data.slice(0, 160).replace(/\s+/g, " ")})`);
  await shot(page, "03-dataset");

  const beam = await run(page, "simdomains", "pv-beam");
  check(/agrees/i.test(beam), `structural: cantilever deflection agrees with −PL³/3EI (${beam.slice(0, 140).replace(/\s+/g, " ")})`);
  const wall = await run(page, "simdomains", "pv-wall");
  check(/agrees/i.test(wall), `thermal: plane wall agrees with 350 K (${wall.slice(0, 140).replace(/\s+/g, " ")})`);
  await shot(page, "04-sim-domains");

  const devices = await run(page, "smarthome", "pv-home-list");
  check(/living_room\.light/.test(devices), "smart home: simulator devices listed");
  const light = await run(page, "smarthome", "pv-home-light");
  check(/verified|awaiting/i.test(light), `smart home: light command went through Guardian (${light.slice(0, 160).replace(/\s+/g, " ")})`);
  await shot(page, "05-smart-home");

  const status = await page.getByTestId("pv-status-spatial").textContent();
  check(/7/.test(status ?? "") , `spatial status from /spatial/capabilities (${(status ?? "").slice(0, 120).replace(/\s+/g, " ")})`);

  // Core picks the CAD engine by itself from the command bar.
  await page.keyboard.press("Escape");
  await page.getByTestId("preview").waitFor({ state: "detached", timeout: 10000 });
  await command(page, "make a 120x80x8 mm plate with 4 holes of 10 mm at 25 mm pitch");
  await page.waitForFunction(() => /74302\.8439/.test(document.body.innerText), null, { timeout: 30000 });
  check(true, "Core selected the CAD engine from plain language and replied with volume 74302.8439 mm³");
  await shot(page, "06-core-plate");

  // ...and the smart-home engine: the device is resolved from words against home.list.
  await command(page, "turn on the hallway light");
  await page.waitForFunction(() => /Hallway light: on = True/.test(document.body.innerText), null, { timeout: 30000 });
  check(/SIMULATED/.test(await page.locator("body").innerText()), "Core resolved 'the hallway light' and the simulator confirmed it on (labelled SIMULATED)");
  await shot(page, "07-core-home");

  check(camera.length === 0, "getUserMedia was never called");
  check(errors.length === 0, `no page errors (${errors.join(" | ")})`);
  await browser.close();
  console.log(failures ? `${failures} FAILED` : "ALL PASSED");
  process.exit(failures ? 1 : 0);
})().catch((e) => {
  console.error(e);
  process.exit(1);
});
