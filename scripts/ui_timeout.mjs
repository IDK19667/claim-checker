#!/usr/bin/env node
/**
 * A hung model call ends, in a real browser, with the server's own message on
 * the page, not the page's generic "taking longer than it should". Also: the
 * page's reader takes the stream's quiet-time "working" event without drawing
 * anything for it. Against scripts/ui_timeout_server.py (no model, no network).
 *
 *   node scripts/ui_timeout.mjs [baseUrl]
 */
import { chromium } from "playwright";

const base = process.argv[2]?.startsWith("http") ? process.argv[2] : "http://127.0.0.1:5711";
const browser = await chromium.launch({});
let failed = 0;
const check = (label, ok, extra = "") => { console.log(`${ok ? "PASS" : "FAIL"} ${label} ${ok ? "" : extra}`); if (!ok) failed++; };
try {
  const ctx = await browser.newContext({ viewport: { width: 390, height: 844 }, serviceWorkers: "block" });
  const page = await ctx.newPage();
  const errors = [];
  page.on("pageerror", (e) => errors.push(String(e)));
  await page.goto(base + "/");
  await page.fill("#claim-input", "Vinegar lowers blood sugar");
  await page.click("#submit-btn");
  await page.waitForFunction(() => /couldn.t check this right now/i.test(document.body.innerText), null, { timeout: 30000 });
  const text = await page.evaluate(() => document.body.innerText);
  check("the page shows the server's message for a hung model call", /We couldn.t check this right now/.test(text));
  check("  and not the page's own 'taking longer' text", !/taking longer than it should/.test(text));
  check("  and no verdict was drawn", !/Likely true|Likely false|It.s complicated|Not enough evidence|\bFalse\b/.test(text.split("Not medical advice")[0] || ""));
  // The stream itself (the page's own reader cancels it at the error): quiet time is filled with
  // "working" events, and the server's error ends it.
  const stages = await page.evaluate(async () => {
    const r = await fetch("/api/check/stream", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ claim: "Vinegar lowers blood sugar" }) });
    return (await r.text()).split("\n").filter((l) => l.startsWith("data: ")).map((l) => JSON.parse(l.slice(6)).stage);
  });
  check("  the stream carries 'working' events while it waits, then ends on the error", stages.includes("working") && stages[stages.length - 1] === "error", stages.join(","));
  check("  no script error on the page", errors.length === 0, errors.join(" | "));
} finally {
  await browser.close();
}
process.exit(failed ? 1 : 0);
