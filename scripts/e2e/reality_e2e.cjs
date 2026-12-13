// Browser end-to-end test of the modelling workspace (Reality Engine) against a REAL gateway
// (scripts/e2e/chat_stack.py). Geometry, analysis and kinematics come from the backend; the
// Core path is the deterministic rules parser (no model is consulted, and none is claimed).
//   node scripts/e2e/reality_e2e.cjs <url-file> [out-dir] [--video]
// Captures are taken at deviceScaleFactor 2 under headless Chromium (SwiftShader software
// WebGL): frame rates measured here say nothing about a GPU or the target Chromebook.
const fs = require("fs");
const path = require("path");
const { chromium } = require("playwright");

const args = process.argv.slice(2);
const [urlFile, out] = args.filter((a) => !a.startsWith("--"));
const video = args.includes("--video");
const url = fs.readFileSync(urlFile, "utf8").trim();
const token = new URL(url).hash.replace("#token=", "");
if (out) fs.mkdirSync(out, { recursive: true });

let failures = 0;
const check = (ok, what) => {
  console.log(`${ok ? "PASS" : "FAIL"} ${what}`);
  if (!ok) failures++;
};
const api = (page, p, init) =>
  page.evaluate(
    async ([p, t, init]) => {
      const r = await fetch(p, { ...init, headers: { Authorization: `Bearer ${t}`, "Content-Type": "application/json" } });
      return { status: r.status, body: await r.json() };
    },
    [p, token, init ?? {}],
  );
const shot = async (page, name) => out && page.screenshot({ path: path.join(out, `${name}.png`) });
const settle = (page, ms = 900) => page.waitForTimeout(ms);

async function stats(page) {
  return page.getByTestId("model-fps").evaluate((el) => ({
    fps: Number(el.dataset.fps),
    frameMs: Number(el.dataset.frameMs),
    triangles: Number(el.dataset.triangles),
    ratio: Number(el.dataset.ratio),
  }));
}

// mean of several 1 s stats windows while the assembly turns
async function measure(page, seconds = 5) {
  const rows = [];
  for (let i = 0; i < seconds; i++) {
    await page.waitForTimeout(1050);
    rows.push(await stats(page));
  }
  const mean = (k) => rows.reduce((s, r) => s + r[k], 0) / rows.length;
  return { fps: mean("fps"), frameMs: mean("frameMs"), triangles: rows[rows.length - 1].triangles, pixelRatio: rows[rows.length - 1].ratio };
}

// the default home is the idle Orb; the command bar lives on the dashboard behind it
async function openDashboard(page) {
  const open = page.getByRole("button", { name: /Open workspaces|فتح مساحات العمل/ });
  if (await open.count()) await open.first().click();
  await page.waitForFunction(() => document.querySelector(".vx-command input") && !document.querySelector(".vx-command input").disabled, null, { timeout: 20000 });
}

async function openWorkspace(page) {
  const bar = page.locator(".vx-command input");
  await bar.fill("open modeling");
  await bar.press("Enter");
  await page.getByTestId("modeling-workspace").waitFor();
}

(async () => {
  const browser = await chromium.launch();
  const ctx = await browser.newContext({
    viewport: { width: 1600, height: 900 },
    deviceScaleFactor: 2,
    ...(video && out ? { recordVideo: { dir: out, size: { width: 1600, height: 900 } } } : {}),
  });
  const page = await ctx.newPage();
  const errors = [];
  page.on("pageerror", (e) => errors.push(String(e)));
  page.on("console", (m) => m.type() === "error" && errors.push(m.text()));
  const scripts = [];
  page.on("request", (r) => r.resourceType() === "script" && scripts.push(r.url()));

  await page.goto(url);
  await settle(page, 3000);
  check(!scripts.some((s) => /ModelingWorkspace/.test(s)), "home loads without the 3D workspace chunk");
  await shot(page, "00-home-unchanged");
  await openDashboard(page);

  // 1. invoke the workspace from the command bar; the home stays underneath
  await openWorkspace(page);
  check(scripts.some((s) => /ModelingWorkspace/.test(s)), "workspace chunk loaded on demand");

  // 2. create the 24/36, m = 2 mm pair through the workspace form (Guardian-mediated tool)
  const ws = page.getByTestId("modeling-workspace");
  const t0 = Date.now();
  await ws.getByRole("button", { name: "Create", exact: true }).click();
  await ws.getByTestId("model-tree").waitFor({ timeout: 30000 });
  await page.waitForFunction(() => document.querySelector('[data-testid="model-fps"]')?.dataset.fps, null, { timeout: 20000 });
  const createMs = Date.now() - t0;
  console.log(`  create → first frame: ${createMs} ms`);
  const scenes = (await api(page, "/api/v1/reality/scenes")).body;
  const list = scenes.items ?? scenes;
  const scene = list[0];
  check(!!scene && scene.template === "gear_train" && scene.scene_version === 1, "scene stored by the backend (version 1)");
  const sid = scene.scene_id ?? scene.id;
  const relations = await ws.getByTestId("model-relations").innerText();
  console.log("  relations panel:", relations.replace(/\n+/g, " | ").slice(0, 400));
  check(/-?0\.6667|−0\.6667|2\/3|0\.667/.test(relations), "ratio −24/36 shown in the relationships panel");
  await settle(page, 1500);
  await shot(page, "01-workspace-default");
  const spin = await measure(page, 8);
  console.log(`  playing 2 gears: ${spin.fps.toFixed(1)} fps, ${spin.frameMs.toFixed(1)} ms CPU submit, ${spin.triangles} triangles, pixel ratio ${spin.pixelRatio}`);

  // 3. pause / reset: time is deterministic
  await ws.getByTestId("model-play").click();
  await page.waitForTimeout(300);
  const tA = await ws.getByTestId("model-time").innerText();
  await page.waitForTimeout(700);
  const tB = await ws.getByTestId("model-time").innerText();
  check(tA === tB, `paused time does not advance (${tA})`);
  await ws.getByTestId("model-reset").click();
  await settle(page, 400);
  check(/= 0\.00 s/.test(await ws.getByTestId("model-time").innerText()), "reset returns to t = 0");

  // 4. inspect a part: select the driven gear in the tree
  const rows = ws.locator(".vx-model-row");
  const names = await rows.allInnerTexts();
  console.log("  components:", names.join(", "));
  await rows.filter({ hasText: "Gear 2" }).click();
  await settle(page);
  const insp = await ws.getByTestId("model-inspector").innerText();
  check(insp.length > 40 && !/Select a part/i.test(insp), "inspector shows the selected part");
  await shot(page, "02-selected-part");

  // 5. hide / show
  const eye = ws.locator(".vx-model-eye").first();
  await eye.click();
  await settle(page);
  await shot(page, "03-hidden-part");
  await eye.click();

  // 6. exploded and section views
  await ws.getByTestId("model-explode").fill("1");
  await settle(page, 1200);
  await shot(page, "04-exploded");
  await ws.getByTestId("model-explode").fill("0");
  await ws.getByTestId("model-section").evaluate((e) => e.click());
  await settle(page, 1200);
  await shot(page, "05-section");
  await ws.getByTestId("model-section").evaluate((e) => e.click());

  // 7. change a material from the inspector (a set_material edit, new scene version)
  const before = (await api(page, `/api/v1/reality/scenes/${sid}`)).body;
  const matSel = ws.getByTestId("model-inspector").locator("select").first();
  if (await matSel.count()) {
    const opts = await matSel.locator("option").evaluateAll((os) => os.map((o) => o.value));
    const cur = await matSel.inputValue();
    const next = opts.find((o) => o !== cur && /bronze|brass|nylon|pom|acetal/i.test(o)) ?? opts.find((o) => o !== cur);
    await matSel.selectOption(next);
    await page.waitForFunction(
      ([v]) => document.querySelector(".vx-model-scene")?.textContent?.includes(String(v)),
      [(before.scene_version ?? before.version ?? 1) + 1],
      { timeout: 15000 },
    ).catch(() => {});
    const after = (await api(page, `/api/v1/reality/scenes/${sid}`)).body;
    check((after.scene_version ?? 0) > (before.scene_version ?? 0), `material change creates a new version (${before.scene_version} → ${after.scene_version}, ${cur} → ${next})`);
    await settle(page, 1200);
    await shot(page, "06-material-changed");
  } else check(false, "material selector present in the inspector");

  // 8. change a dimension: primary teeth 24 → 30 (dependent geometry regenerates)
  const z1 = ws.getByTestId("model-params").locator("input").first();
  await z1.fill("30");
  const te = Date.now();
  await ws.getByTestId("model-params").locator('button[type="submit"]').click();
  await page.waitForFunction(() => /30/.test(document.querySelector('[data-testid="model-relations"]')?.textContent ?? ""), null, { timeout: 30000 });
  console.log(`  edit z1 24 → 30 round trip: ${Date.now() - te} ms`);
  const rel2 = await ws.getByTestId("model-relations").innerText();
  check(/0\.8333|0\.833/.test(rel2), "ratio updated to −30/36 after the edit");
  await settle(page, 1200);
  await shot(page, "07-edited-z30");

  // 9. simulation: the one implemented solver, and honest labels for the rest
  await ws.getByRole("button", { name: "Run kinematics" }).click();
  await ws.getByTestId("model-sim-result").waitFor({ timeout: 20000 });
  await ws.getByTestId("model-sim-result").scrollIntoViewIfNeeded();
  const sim = await ws.getByTestId("model-sim").innerText();
  const res = await ws.getByTestId("model-sim-result").innerText();
  console.log("  solver result:", res.replace(/\n+/g, " | ").slice(0, 300));
  check(/kinematics/i.test(res) && res.includes("✓") && !res.includes("✗"), "kinematic solver result with passing ratio checks");
  check(/not implemented/i.test(sim), "unimplemented solvers labelled as not implemented");
  await shot(page, "08-simulation");

  // 10. Core: the directive sentence, a clarification, then the build (rules parser, no model)
  await page.keyboard.press("Escape");
  await ws.waitFor({ state: "detached", timeout: 5000 });
  const bar = page.getByRole("textbox", { name: "Ask V.E.C.T.O.R...." });
  await bar.fill("Create a mechanical assembly with two interlocking gears. Make the primary gear have 24 teeth and the secondary gear have 36 teeth.");
  await bar.press("Enter");
  const dialog = page.getByRole("dialog", { name: "Conversation" });
  await dialog.waitFor();
  await dialog.getByText(/module/i).first().waitFor({ timeout: 20000 });
  const ask = await dialog.locator('[data-role="notice"]').last().innerText().catch(() => "");
  console.log("  Core asked:", ask.replace(/\n+/g, " | ").slice(0, 300));
  check(/module/i.test(ask), "Core asks for the missing module instead of inventing it");
  await shot(page, "09-core-clarification");
  const composer = dialog.getByRole("textbox", { name: "Message V.E.C.T.O.R.…" });
  await composer.fill("2 mm");
  await composer.press("Enter");
  await page.getByTestId("modeling-workspace").waitFor({ timeout: 30000 });
  await page.waitForFunction(() => document.querySelector('[data-testid="model-fps"]')?.dataset.fps, null, { timeout: 20000 });
  check(true, "Core-built scene opens the workspace");
  const all = (await api(page, "/api/v1/reality/scenes")).body;
  check((all.items ?? all).length === 2, "second scene created through Core");
  await settle(page, 1500);
  await shot(page, "10-core-built-scene");

  // 11. Arabic, right to left
  await page.evaluate(() => localStorage.setItem("vector.lang", "ar"));
  await page.reload();
  await settle(page, 2500);
  await openDashboard(page);
  const barAr = page.locator(".vx-command input");
  await barAr.fill("افتح النمذجة");
  await barAr.press("Enter");
  const wsAr = page.getByTestId("modeling-workspace");
  await wsAr.waitFor();
  await wsAr.locator(".vx-model-recent button").first().click();
  await wsAr.getByTestId("model-tree").waitFor({ timeout: 20000 });
  check((await wsAr.getAttribute("dir")) === "rtl", "workspace is right-to-left in Arabic");
  await settle(page, 1500);
  await shot(page, "11-arabic");
  await page.evaluate(() => localStorage.setItem("vector.lang", "en"));

  const heap = await page.evaluate(() => performance.memory && Math.round(performance.memory.usedJSHeapSize / 1048576));
  console.log(`  JS heap after the run: ${heap} MB`);
  check(errors.length === 0, `no page errors (${errors.slice(0, 3).join(" / ")})`);
  if (out) fs.writeFileSync(path.join(out, "measurements.json"), JSON.stringify({ createMs, spin, heapMB: heap }, null, 2));
  await ctx.close();
  await browser.close();
  console.log(failures ? `${failures} FAILED` : "ALL PASSED");
  process.exit(failures ? 1 : 0);
})().catch(async (e) => {
  console.error(e);
  if (global.__page) await global.__page.screenshot({ path: "/tmp/reality-e2e-fail.png" }).catch(() => {});
  process.exit(1);
});
