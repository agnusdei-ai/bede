// Real-browser check of the public site's accessibility work: the site's own
// accessibility menu, reflow at 320px and 200% zoom, keyboard order, and an
// axe-core scan with the menu open. Run by hand, like scripts/g1_browser_check.py;
// it needs a browser and two packages this repository does not install:
//
//   python3 -m http.server --directory site 8801 &   # or any static server
//   npm i --no-save playwright@1.56.0 axe-core@4.10.3
//   SITE=http://127.0.0.1:8801 node scripts/site-accessibility-check.mjs
//
// CHROME=/path/to/chrome uses an installed Chrome instead of Playwright's.
// Exits non-zero on any failure and prints one line per check.
import { createRequire } from "node:module";
import { readFileSync } from "node:fs";

const require = createRequire(import.meta.url);
const { chromium } = require(process.env.PLAYWRIGHT || "playwright");
const AXE = readFileSync(require.resolve(process.env.AXE || "axe-core/axe.min.js"), "utf8");
const SITE = process.env.SITE || "http://127.0.0.1:8801";
const PAGES = ["/", "/faq/", "/inquire/", "/privacy/", "/accessibility/"];
const TAGS = ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa", "best-practice"];

const failures = [];
const check = (ok, what) => {
  console.log(`${ok ? "PASS" : "FAIL"}  ${what}`);
  if (!ok) failures.push(what);
};

async function axe(page, extraRules = []) {
  await page.evaluate(AXE);
  return page.evaluate(async (args) => {
    const r = await window.axe.run(document, { runOnly: { type: "tag", values: args.tags } });
    let enhanced = [];
    if (args.extraRules.length) {
      const e = await window.axe.run(document, { runOnly: { type: "rule", values: args.extraRules } });
      enhanced = e.violations;
    }
    return [...r.violations, ...enhanced].map((v) => `${v.id} x${v.nodes.length}: ${v.nodes[0].target.join(" ")}`);
  }, { tags: TAGS, extraRules });
}

const noSideScroll = (page) =>
  page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth + 1);

const browser = await chromium.launch(process.env.CHROME ? { executablePath: process.env.CHROME } : {});
try {
  for (const path of PAGES) {
    // 320 CSS px is WCAG 1.4.10's reflow width; 640x400 is a 1280x800 screen at 200% zoom.
    for (const vp of [{ width: 320, height: 640 }, { width: 640, height: 400 }]) {
      const ctx = await browser.newContext({ viewport: vp, reducedMotion: "no-preference" });
      const page = await ctx.newPage();
      const cspErrors = [];
      page.on("console", (m) => { if (/Content Security Policy|Refused to/.test(m.text())) cspErrors.push(m.text()); });
      await page.goto(SITE + path, { waitUntil: "load" });
      await page.waitForTimeout(1500); // let the half-second reveal animations finish
      const tag = `${path} @${vp.width}x${vp.height}`;
      check(cspErrors.length === 0, `${tag}: no Content-Security-Policy refusals`);
      check(await noSideScroll(page), `${tag}: no sideways scrolling`);

      const trigger = page.locator("button.a11y-trigger");
      check((await trigger.count()) === 1, `${tag}: the Accessibility button exists`);
      const box = await trigger.boundingBox();
      check(box && box.width >= 44 && box.height >= 44, `${tag}: button is at least 44x44 (${box && `${Math.round(box.width)}x${Math.round(box.height)}`})`);
      const overlaps = await page.evaluate(() => {
        const t = document.querySelector("button.a11y-trigger").getBoundingClientRect();
        const hit = [];
        for (const el of document.querySelectorAll("header a, header img, header span, main *")) {
          const r = el.getBoundingClientRect();
          if (!r.width || !r.height) continue;
          if (r.left < t.right && r.right > t.left && r.top < t.bottom && r.bottom > t.top) hit.push(el.tagName);
        }
        return hit;
      });
      check(overlaps.length === 0, `${tag}: button covers no header or page content`);

      await page.keyboard.press("Tab");
      const first = await page.evaluate(() => document.activeElement.className);
      await page.keyboard.press("Tab");
      const second = await page.evaluate(() => document.activeElement.className);
      check(/skip-link/.test(first) && /a11y-trigger/.test(second), `${tag}: Tab order is skip link, then Accessibility`);

      await page.keyboard.press("Enter");
      check(await page.evaluate(() => document.activeElement.id === "a11y-panel"), `${tag}: opening moves focus into the dialog`);
      let escaped = false;
      for (let i = 0; i < 25; i++) {
        await page.keyboard.press("Tab");
        if (await page.evaluate(() => document.activeElement !== document.body && !document.activeElement.closest(".a11y-overlay"))) escaped = true;
      }
      check(!escaped, `${tag}: Tab never reaches the page behind the dialog`);
      const fits = await page.evaluate(() => {
        const p = document.querySelector(".a11y-panel").getBoundingClientRect();
        return p.left >= 0 && p.right <= window.innerWidth + 1;
      });
      check(fits, `${tag}: the dialog fits the screen width`);
      const open = await axe(page);
      check(open.length === 0, `${tag}: axe finds nothing with the menu open ${open.join("; ")}`);

      // Largest text, then: still no sideways scroll, dialog still scrolls to its end.
      const larger = page.locator("button[aria-label='Larger text']");
      while ((await larger.getAttribute("aria-disabled")) !== "true") await larger.click();
      check(await page.evaluate(() => document.documentElement.style.fontSize === "200%"), `${tag}: text size reaches 200%`);
      await page.locator(".a11y-reset").scrollIntoViewIfNeeded();
      check(await page.locator(".a11y-reset").isVisible(), `${tag}: at 200% text the dialog scrolls to Reset`);
      for (const name of ["links", "spacing", "lines", "contrast", "calm"]) await page.click(`[data-a11y='${name}']`);
      const classes = await page.evaluate(() => document.documentElement.className);
      check(["a11y-links", "a11y-spacing", "a11y-lines", "a11y-contrast", "a11y-calm"].every((c) => classes.includes(c)), `${tag}: every choice applies its class`);
      await page.keyboard.press("Escape");
      check(await page.evaluate(() => document.activeElement.classList.contains("a11y-trigger")), `${tag}: Escape closes and returns focus to the button`);
      check(await noSideScroll(page), `${tag}: no sideways scrolling with every choice on at 200% text`);
      const aaa = await axe(page, ["color-contrast-enhanced"]);
      check(aaa.length === 0, `${tag}: higher contrast passes axe including the AAA contrast rule ${aaa.join("; ")}`);

      await page.reload({ waitUntil: "load" });
      const kept = await page.evaluate(() => [document.documentElement.className, document.documentElement.style.fontSize]);
      check(kept[0].includes("a11y-contrast") && kept[1] === "200%", `${tag}: choices survive a reload`);
      await page.click("button.a11y-trigger");
      await page.click(".a11y-reset");
      await page.keyboard.press("Escape");
      check(await page.evaluate(() => !document.documentElement.className.includes("a11y-") && localStorage.getItem("bede-site-a11y") === null), `${tag}: Reset clears every choice and the stored key`);
      if (vp.width === 320) await page.screenshot({ path: `${process.env.SHOTS || "/tmp"}/a11y${path.replace(/\//g, "_")}320.png` });
      await ctx.close();
    }
  }
  // A device that asks for less motion: the menu shows Reduce motion as on
  // and does not offer to turn it off.
  const ctx = await browser.newContext({ viewport: { width: 390, height: 800 }, reducedMotion: "reduce" });
  const page = await ctx.newPage();
  await page.goto(SITE + "/", { waitUntil: "load" });
  await page.click("button.a11y-trigger");
  const calm = page.locator("[data-a11y='calm']");
  check((await calm.getAttribute("aria-pressed")) === "true" && (await calm.getAttribute("aria-disabled")) === "true",
    "device reduced-motion setting shows Reduce motion as on");
  await ctx.close();
} finally {
  await browser.close();
}
console.log(failures.length ? `\n${failures.length} FAILED` : "\nall passed");
process.exit(failures.length ? 1 : 0);
