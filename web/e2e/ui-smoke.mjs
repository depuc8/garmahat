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
  await page.goto(`${url}/sim`);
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
  await chat.getByText(marker).waitFor({ timeout: 10000 });
  if (expectAck) await page.waitForFunction(
    ([sel, n]) => [...document.querySelectorAll(sel)].filter((e) => e.textContent?.includes("Thank you.")).length > n,
    ['[aria-label="Chat with UI smoke"] p', before], { timeout: 15000 });
  const unsupported = await page.getByText("Unsupported message").count();
  const failed = await page.getByText("Not sent").count();
  if (expectAck) writeFileSync(stamp, String(Date.now()));
  console.log(`ack bubble: ${expectAck ? "yes" : "not expected (grouped within 10 min)"} · unsupported bubbles: ${unsupported} · not-sent bubbles in view: ${failed}`);
  ok = unsupported === 0;
} catch (e) {
  console.log(`FAIL: ${e instanceof Error ? e.message.split("\n")[0] : e}`);
} finally {
  await page.screenshot({ path: `${shots}/ui-smoke.png`, fullPage: true });
  if (consoleErrors.length) console.log(`console errors: ${consoleErrors.slice(0, 5).join(" | ")}`);
  await browser.close();
}
console.log(ok ? "UI PASS" : "UI FAIL");
process.exit(ok ? 0 : 1);
