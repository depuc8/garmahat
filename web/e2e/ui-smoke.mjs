// UI smoke: drive the deployed simulator page in headless Chromium.
// Signs in as the staff test-bot (password passed in by the wrapper, never printed),
// sends a text from the "UI smoke" phone and waits for the acknowledgement bubble.
// Fails if any bubble renders as "Unsupported message". Screenshots go to $SHOT_DIR.
import { readFileSync, writeFileSync } from "node:fs";
import { chromium } from "@playwright/test";

const url = process.env.DASHBOARD_URL;
const password = process.env.TEST_BOT_PASSWORD;
const shots = process.env.SHOT_DIR ?? ".";
if (!url || !password) throw new Error("DASHBOARD_URL and TEST_BOT_PASSWORD are required");

// Intake groups a reporter's messages for 10 minutes: only a run after that gets a new acknowledgement.
const stamp = `${shots}/ui-smoke.last`;
let last = 0;
try { last = Number(readFileSync(stamp, "utf8")) || 0; } catch { /* first run */ }
const expectAck = Date.now() - last > 10.5 * 60 * 1000;

const browser = await chromium.launch();
const page = await browser.newPage({ viewport: { width: 1366, height: 900 } });
const consoleErrors = [];
page.on("console", (m) => { if (m.type() === "error") consoleErrors.push(m.text().slice(0, 200)); });
let ok = false;
try {
  await page.goto(`${url}/sim?test=1`);
  await page.getByLabel("Username").fill("test-bot");
  await page.getByLabel("Password").fill(password);
  await page.getByRole("button", { name: "Sign in" }).click();
  const phone = page.getByRole("region", { name: "Simulated phone: UI smoke" });
  await phone.waitFor({ timeout: 20000 });
  const chat = phone.getByRole("log");
  const before = await chat.getByText("Thank you.").count();
  const marker = `ui smoke ${Date.now()}`;
  await phone.getByRole("textbox", { name: "Message", exact: true }).fill(`new report: ${marker}`);
  await phone.getByRole("button", { name: "Send", exact: true }).click();
  // Intake groups a reporter's messages for 10 min after the latest one, so record every send.
  writeFileSync(stamp, String(Date.now()));
  await chat.getByText(marker).waitFor({ timeout: 10000 });
  if (expectAck) await page.waitForFunction(
    ([sel, n]) => [...document.querySelectorAll(sel)].filter((e) => e.textContent?.includes("Thank you.")).length > n,
    ['[aria-label="Chat with UI smoke"] p', before], { timeout: 15000 });
  const unsupported = await page.getByText("Unsupported message").count();
  const failed = await page.getByText("Not sent").count();
  console.log(`ack bubble: ${expectAck ? "yes" : "not expected (grouped within 10 min)"} · unsupported bubbles: ${unsupported} · not-sent bubbles in view: ${failed}`);
  // Voice note through the real upload path (presigned PUT, then simSend). Same reporter case, so no new ack.
  const audioBefore = await chat.locator(".gm-audio").count();
  await phone.locator('input[type=file][accept="audio/*"]').setInputFiles(new URL("../../tools/fixtures/voice/VN-02.ogg", import.meta.url).pathname);
  const audioOk = await page.waitForFunction(
    ([sel, n]) => document.querySelectorAll(sel).length > n,
    ['[aria-label="Chat with UI smoke"] .gm-audio', audioBefore], { timeout: 15000 }).then(() => true, () => false);
  const uploadErr = (await phone.innerText()).match(/malformed|Upload failed|\(\d{3}\)/i)?.[0] ?? "none";
  console.log(`voice upload: audio bubble ${audioOk} · upload error ${uploadErr}`);
  // Every sent bubble must be confirmed by simSend: no "Sending…" left after 10 s.
  const settled = await page.waitForFunction(
    (sel) => ![...document.querySelectorAll(sel)].some((e) => e.textContent?.includes("Sending")),
    '[aria-label="Chat with UI smoke"] .gm-meta', { timeout: 10000 }).then(() => true, () => false);
  console.log(`sent bubbles confirmed: ${settled}`);
  await page.screenshot({ path: `${shots}/ui-smoke.png`, fullPage: true });
  // Dashboard: live data, signed in as a coordinator; no auth errors, no sample-data chip.
  await page.goto(`${url}/`);
  // Live subscriptions keep the network busy, so wait for content rather than network idle.
  await page.getByText(/GM-\d{4}|Not Authorized/).first().waitFor({ timeout: 20000 }).catch(() => {});
  await page.waitForTimeout(3000);
  const body = (await page.locator("body").innerText()).replace(/\s+/g, " ");
  const notAuth = (body.match(/Not Authorized/gi) ?? []).length;
  const sample = (body.match(/Sample data/gi) ?? []).length;
  const shortRefs = (body.match(/GM-\d{4}/g) ?? []).length;
  await page.screenshot({ path: `${shots}/ui-dashboard.png`, fullPage: true });
  // Header menu, opened, for a visual check of its contents.
  const menu = page.locator(".gm-menu > summary").first();
  if (await menu.count()) {
    await menu.click();
    await page.waitForTimeout(400);
    await page.screenshot({ path: `${shots}/ui-menu.png`, clip: { x: 0, y: 0, width: 700, height: 320 } });
    await menu.click();
  }
  const errAlerts = await page.locator(".gm-error[role=alert]").count();
  // Globe view: zoom the operations map out and capture the night globe.
  const canvas = page.locator(".maplibregl-canvas").first();
  if (await canvas.count()) {
    const box = await canvas.boundingBox();
    if (box) {
      await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2);
      for (let i = 0; i < Number(process.env.GLOBE_WHEELS ?? 24); i++) { await page.mouse.wheel(0, 500); await page.waitForTimeout(60); }
      await page.waitForTimeout(5000);
      await page.screenshot({ path: `${shots}/ui-globe.png`, fullPage: true });
    }
  }
  await page.reload();
  await page.getByText(/GM-\d{4}|Not Authorized/).first().waitFor({ timeout: 20000 }).catch(() => {});
  console.log(`dashboard: case refs ${shortRefs} · "Not Authorized" ${notAuth} · "Sample data" ${sample} · error alerts ${errAlerts}`);
  // Case detail (offers panel + trace panel), when a case is listed.
  const caseLink = page.locator("a", { hasText: /GM-\d{4}/ }).first();
  if (await caseLink.count()) {
    await caseLink.click();
    await page.getByText(/Offers|Timeline/).first().waitFor({ timeout: 15000 }).catch(() => {});
    await page.waitForTimeout(2000);
    const detail = (await page.locator("body").innerText()).replace(/\s+/g, " ");
    await page.screenshot({ path: `${shots}/ui-case.png`, fullPage: true });
    console.log(`case detail: race caption ${/Race: /.test(detail)} · trace panel ${/Case trace/.test(detail)} · "Not Authorized" ${(detail.match(/Not Authorized/gi) ?? []).length}`);
    console.log(`case detail: "Assign manually" heading ${await page.getByRole("heading", { name: "Assign manually", exact: true }).count().then(Boolean).catch(() => false)}`);
    await page.goto(`${url}/`);
    await page.getByText(/GM-\d{4}/).first().waitFor({ timeout: 20000 }).catch(() => {});
  }
  ok = settled && audioOk && uploadErr === "none" && unsupported === 0 && notAuth === 0 && errAlerts === 0 && sample === 0 && shortRefs > 0;
  // Volunteer link: issue one for Priya through the dashboard UI, open it in a fresh context (never printed).
  await page.getByRole("button", { name: "Issue link for Priya" }).click();
  const dialog = page.getByRole("dialog", { name: /Sign-in link for Priya/ });
  await dialog.waitFor({ timeout: 15000 });
  const link = (await dialog.locator("output").innerText()).trim();
  const fresh = await browser.newContext({ viewport: { width: 390, height: 800 } });
  const vp = await fresh.newPage();
  await vp.goto(link);
  await vp.getByText("Priya").first().waitFor({ timeout: 20000 }).catch(() => {});
  await vp.waitForTimeout(1500);
  const vbody = (await vp.locator("body").innerText()).replace(/\s+/g, " ");
  const vNotAuth = (vbody.match(/Not Authorized/gi) ?? []).length;
  const showsName = /Priya/.test(vbody);
  const tokenGone = !vp.url().includes("t=");
  await vp.screenshot({ path: `${shots}/ui-volunteer.png`, fullPage: true });
  await fresh.close();
  console.log(`volunteer view: name shown ${showsName} · "Not Authorized" ${vNotAuth} · token removed from address bar ${tokenGone}`);
  ok = ok && showsName && vNotAuth === 0 && tokenGone;
  // Public report form at /r/: renders (map first), no mock banner, no error alert. It does not submit.
  const rctx = await browser.newContext({ viewport: { width: 390, height: 844 } });
  const rp = await rctx.newPage();
  const rErrors = [];
  rp.on("console", (m) => { if (m.type() === "error") rErrors.push(m.text().slice(0, 120)); });
  await rp.goto(`${url}/r/`);
  await rp.locator("canvas.maplibregl-canvas").first().waitFor({ timeout: 20000 }).catch(() => {});
  await rp.waitForTimeout(2500);
  const rbody = (await rp.locator("body").innerText()).replace(/\s+/g, " ");
  const rMap = await rp.locator("canvas.maplibregl-canvas").count();
  const rMock = /sample|mock/i.test(rbody);
  await rp.screenshot({ path: `${shots}/ui-report.png`, fullPage: true });
  await rctx.close();
  console.log(`report form: map ${rMap > 0} · mock wording ${rMock} · console errors ${rErrors.length}${rErrors.length ? " (" + rErrors.slice(0, 2).join(" | ") + ")" : ""}`);
  ok = ok && rMap > 0 && !rMock;
} catch (e) {
  await page.screenshot({ path: `${shots}/ui-smoke.png`, fullPage: true });
  console.log(`FAIL: ${e instanceof Error ? e.message.split("\n").slice(0, process.env.SMOKE_DEBUG ? 14 : 1).join("\n") : e}`);
  ok = false; // an exception in any step is a failure, whatever passed before it
} finally {
  if (consoleErrors.length) console.log(`console errors: ${consoleErrors.slice(0, 5).join(" | ")}`);
  await browser.close();
}
console.log(ok ? "UI PASS" : "UI FAIL");
process.exit(ok ? 0 : 1);
