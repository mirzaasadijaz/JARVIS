"use strict";

/**
 * Starts a real Chrome through whatsapp-web.js's own puppeteer, because package.json overrides two of
 * puppeteer's dependencies. No WhatsApp page is opened. Skipped where Chrome is not installed.
 */

const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const { createRequire } = require("node:module");

const puppeteer = createRequire(require.resolve("whatsapp-web.js"))("puppeteer");

function chrome() {
  try {
    return fs.existsSync(puppeteer.executablePath()) ? null : "Chrome is not installed";
  } catch {
    return "Chrome is not installed";
  }
}

test("real Chrome starts and runs the calls whatsapp-web.js relies on", { skip: chrome() || false }, async () => {
  const browser = await puppeteer.launch({ headless: true, args: ["--no-sandbox"] });
  try {
    const page = await browser.newPage();
    await page.exposeFunction("fromNode", (n) => n + 1);
    await page.evaluateOnNewDocument(() => (window.early = 5));
    await page.goto("data:text/html,<b>ok</b>");
    assert.deepEqual(await page.evaluate(async () => [await window.fromNode(1), window.early, document.body.innerText]), [2, 5, "ok"]);
  } finally {
    await browser.close();
  }
});
