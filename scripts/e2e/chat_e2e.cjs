// Browser end-to-end test of the HUD conversation against a REAL gateway (scripts/e2e/chat_stack.py).
//   node scripts/e2e/chat_e2e.cjs <url-file> <mode: mock|none> [screenshot-dir]
// With mode=mock the model is a mock server streaming canned test text: this proves the
// integration (socket, lifecycle, streaming, persistence, reload), not model intelligence.
const fs = require("fs");
const { chromium } = require("playwright");

const [urlFile, mode = "mock", shots] = process.argv.slice(2);
const url = fs.readFileSync(urlFile, "utf8").trim();
const token = new URL(url).hash.replace("#token=", "");
const AR = "هذه إجابة تجريبية ثابتة من خادم الاختبار.";
const EN = "This is a canned mock response from the test server.";

let failures = 0;
const check = (ok, what) => {
  console.log(`${ok ? "PASS" : "FAIL"} ${what}`);
  if (!ok) failures++;
};

// Records every DOM change in the page (lifecycle labels, answer length, Energy Core label),
// so the test sees exactly what the user saw, without depending on polling speed.
async function startRecording(page) {
  await page.evaluate(() => {
    const seen = { stages: [], lengths: [], core: [] };
    const add = (arr, v) => arr[arr.length - 1] !== v && arr.push(v);
    const look = () => {
      document.querySelectorAll(".vx-chat-stages li").forEach((li) => seen.stages.includes(li.textContent) || seen.stages.push(li.textContent));
      const a = document.querySelector('[data-testid="live-answer"] p');
      if (a) add(seen.lengths, a.textContent.length);
      add(seen.core, document.querySelector('[data-testid="core-state-label"]')?.textContent ?? "");
    };
    window.__rec = seen;
    window.__obs?.disconnect();
    window.__obs = new MutationObserver(look);
    window.__obs.observe(document.body, { subtree: true, childList: true, characterData: true });
    look();
  });
}
const recorded = (page) => page.evaluate(() => window.__rec);

(async () => {
  const browser = await chromium.launch();
  const page = await browser.newPage({ viewport: { width: 1600, height: 900 }, deviceScaleFactor: 1 });
  global.__page = page;
  const sockets = [];
  page.on("websocket", (ws) => sockets.push(ws.url()));
  await page.goto(url);
  const bar = page.getByRole("textbox", { name: "Ask V.E.C.T.O.R...." });
  await bar.waitFor();
  await page.waitForFunction(() => !document.querySelector(".vx-command input").disabled, null, { timeout: 15000 });
  check(!page.url().includes(token), "token scrubbed from the address bar");
  const dialog = page.getByRole("dialog", { name: "Conversation" });

  if (mode === "none") {
    await bar.fill("What is DNS?");
    await bar.press("Enter");
    await dialog.waitFor();
    await dialog.getByText("No AI model is configured, so no answer was generated.").waitFor({ timeout: 15000 });
    check((await dialog.getByText(/Model answer/).count()) === 0, "no model answer is shown when no provider exists");
    check((await page.getByTestId("core-state-label").textContent()) === "Attention required", "Energy Core shows alert");
    check((await dialog.getByText("V.E.C.T.O.R. notice — not a model answer").count()) >= 1, "notice labelled as not a model answer");
    if (shots) await page.screenshot({ path: `${shots}/chat-no-provider.png` });
    // a reasoning-type request: rule stages only, and an honest limitation (no model consulted)
    const composer = dialog.getByRole("textbox", { name: "Message V.E.C.T.O.R.…" });
    await composer.fill("Should we use SQLite or PostgreSQL? Memory at most 4 GB.");
    await composer.press("Enter");
    await dialog.getByText(/Stages 6-11 were not performed/).waitFor({ timeout: 15000 });
    const notice = await dialog.locator('[data-role="notice"]').last().innerText();
    check(notice.includes("Structured analysis") && notice.includes("Assess option: SQLite"), "reasoning request shows the rule structure");
    check(!notice.includes("Candidate approaches") && (await dialog.getByText(/Model answer|model output checked/).count()) === 0, "no analysis is invented without a model");
    // an explicit plan request: a rules-template plan is stored for review; nothing is executed
    await composer.fill("Make a plan to build a CSV export endpoint in Python with unit tests.");
    await composer.press("Enter");
    await dialog.getByText(/No AI model was available, so no model analysed the request or refined this plan/).waitFor({ timeout: 15000 });
    const planNotice = await dialog.locator('[data-role="notice"]').last().innerText();
    check(planNotice.includes("Proposed plan") && planNotice.includes("Nothing has been executed"), "plan request shows a proposed plan that was not executed");
    check((await dialog.getByText(/Proposed plan · model output validated/).count()) === 0, "a rules-only plan is not labelled as model output");
    const plans = await page.evaluate(async (t) => (await (await fetch("/api/v1/plans", { headers: { Authorization: `Bearer ${t}` } })).json()).items, token);
    check(plans.length === 1 && plans[0].status === "reviewable", "the plan is stored and reviewable over the API");
  } else {
    // 1. Arabic message from the command bar, real lifecycle, incremental stream
    await bar.fill("مرحبا، ما هو نظام أسماء النطاقات؟");
    await startRecording(page);
    await bar.press("Enter");
    await dialog.waitFor();
    await dialog.getByText(AR, { exact: true }).waitFor({ timeout: 30000 });
    await page.waitForFunction(() => !document.querySelector("[data-live]"), null, { timeout: 15000 });
    const seen = await recorded(page);
    console.log("  stages:", seen.stages.join(" › "));
    console.log("  answer lengths over time:", seen.lengths.join(","));
    console.log("  core states:", seen.core.join(" → "));
    for (const st of ["Waiting for the core", "Understanding", "Loading context", "Selecting a model", "Generating response", "Verifying", "Completed"]) check(seen.stages.includes(st), `lifecycle shows "${st}"`);
    const partial = seen.lengths.filter((n) => n < AR.length);
    check(partial.length >= 2, `answer rendered incrementally (${partial.length} partial renders before the full text)`);
    const order = [seen.core.indexOf("Thinking…"), seen.core.indexOf("Speaking…"), seen.core.lastIndexOf("Ready and waiting")];
    check(order.every((i) => i >= 0) && order[0] < order[1] && order[1] < order[2], "Energy Core: thinking → responding → idle, in order");
    await page.waitForFunction(() => document.querySelector('[data-testid="core-state-label"]').textContent === "Ready and waiting");
    check(true, "Energy Core back to idle after completion");
    check((await dialog.getByText(/Integrity checks passed/).count()) === 1, "verification shown");
    check((await dialog.getByText(/Model answer · ollama\/mock-tiny/).count()) === 1, "answer attributed to the model that produced it");
    if (shots) await page.screenshot({ path: `${shots}/chat-arabic.png` });

    // 2. continue the conversation in English, then cancel a slow generation
    const composer = dialog.getByRole("textbox", { name: "Message V.E.C.T.O.R.…" });
    await composer.fill("SLOW please explain DNS in English");
    await composer.press("Enter");
    await dialog.getByTestId("live-answer").waitFor({ timeout: 15000 });
    await composer.fill("a second message while busy");
    check(await dialog.getByRole("button", { name: "Send" }).isDisabled(), "send disabled while a response is in progress");
    await composer.press("Enter"); // must not submit
    // force: the button does not move (measured), but software-rendered WebGL frames in headless
    // Chromium take up to ~500 ms, which defeats Playwright's animation-frame stability check.
    await dialog.getByRole("button", { name: "Cancel generation" }).click({ force: true });
    await dialog.getByText("Cancelled — partial").waitFor({ timeout: 15000 });
    check(true, "cancelled generation stored as partial");
    await composer.fill("");

    // 3. a stream that dies after partial output
    await composer.fill("DROP explain DNS");
    await composer.press("Enter");
    await dialog.getByText(/^Incomplete response/).first().waitFor({ timeout: 20000 });
    check(true, "incomplete stream reported to the user");
    await dialog.getByText("Incomplete", { exact: true }).waitFor({ timeout: 10000 });
    check(true, "stored partial answer tagged Incomplete");

    // 4. reload: saved conversation restored from the database
    await page.reload();
    await page.waitForFunction(() => !document.querySelector(".vx-command input").disabled, null, { timeout: 15000 });
    await page.getByRole("textbox", { name: "Ask V.E.C.T.O.R...." }).press("Enter"); // empty bar opens the conversation
    await dialog.waitFor();
    await dialog.getByText(AR, { exact: true }).waitFor({ timeout: 10000 });
    const userMsgs = await dialog.locator('[data-role="user"]').count();
    check(userMsgs === 3, `all user messages restored after reload (${userMsgs})`);
    check((await dialog.getByText("a second message while busy").count()) === 0, "the busy second submission was never sent");

    // 5. a second conversation, then switch back
    const before = await dialog.locator(".vx-chat-side li button").count();
    await dialog.getByRole("button", { name: "New conversation" }).click();
    const composer2 = dialog.getByRole("textbox", { name: "Message V.E.C.T.O.R.…" });
    await composer2.fill("What is TCP?");
    await composer2.press("Enter");
    await dialog.getByText(EN, { exact: true }).waitFor({ timeout: 20000 });
    const convs = dialog.locator(".vx-chat-side li button");
    await page.waitForFunction((n) => document.querySelectorAll(".vx-chat-side li button").length === n + 1, before);
    check(true, "the new conversation is listed next to the earlier one");
    await convs.filter({ hasText: "مرحبا" }).first().click();
    await dialog.getByText(AR, { exact: true }).waitFor();
    check(true, "switched back to the first conversation");
    if (shots) await page.screenshot({ path: `${shots}/chat-history.png` });
  }
  const chat = sockets.filter((s) => s.includes("/api/v1/chat"));
  check(chat.length >= 1 && chat.every((s) => !s.includes(token) && !s.includes("token")), "token never in WebSocket URLs");
  await browser.close();
  console.log(failures ? `${failures} FAILED` : "ALL PASSED");
  process.exit(failures ? 1 : 0);
})().catch(async (err) => {
  console.error(err);
  if (global.__page) console.error("DIALOG TEXT:\n" + (await global.__page.locator(".vx-drawer").innerText().catch(() => "?")));
  process.exit(1);
});
