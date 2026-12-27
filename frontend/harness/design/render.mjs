/**
 * Renders the delivered design and the running app to PNGs at the same viewport, so both sides
 * of a comparison can be looked at directly instead of being asked for.
 *
 * Run from `frontend/`:
 *   PLAYWRIGHT_BROWSERS_PATH=./.playwright-browsers node harness/design/render.mjs out-dir
 */
import { chromium } from "playwright";
import { mkdirSync } from "node:fs";
import { join } from "node:path";
import {
  loadConfig,
  fontMapBanner,
  assertIsolatedBuild,
  assertServingCurrentBuild,
  assertReferenceFonts,
  assertPeriodMoved,
  assertExpectedData,
} from "./config.mjs";

export async function openReference(browser, cfg) {
  const page = await browser.newPage({
    viewport: cfg.viewport,
    deviceScaleFactor: cfg.deviceScaleFactor,
  });
  await page.goto(cfg.refHtmlUrl, { waitUntil: "networkidle" });
  await page.addStyleTag({ content: cfg.refVarsCss });
  await page.addStyleTag({ content: cfg.refBodyCss });
  await page.waitForTimeout(700);
  await assertReferenceFonts(page);
  return page;
}

/**
 * Open the app at one CELL of the measurement matrix.
 *
 * `opts` is what turns a sample into coverage: a run pinned to one month at one width is a
 * single point, and reporting it as "the whole thing" is how a clean line came to mean more
 * than it could. `monthSteps` and `viewport` are per-call so a caller can sweep them, and the
 * caller is responsible for saying which cells it visited.
 */
export async function openApp(browser, cfg, opts = {}) {
  assertIsolatedBuild(cfg);
  await assertServingCurrentBuild(cfg);

  const monthSteps = opts.monthSteps ?? cfg.monthSteps;
  const viewport = opts.viewport ?? cfg.viewport;
  const ctx = await browser.newContext({
    storageState: cfg.storageState,
    viewport,
    deviceScaleFactor: cfg.deviceScaleFactor,
    // next-themes resolves `system` from the OS preference, so a run that only seeds its storage
    // key still repaints to whatever this box happens to prefer. Pin the emulated preference too.
    colorScheme: opts.theme === "dark" ? "dark" : "light",
  });
  // Locale twice on purpose: the cookie is what the server reads, the localStorage seed is what
  // the client reads before the first paint. Setting only one leaves a fresh account in English.
  await ctx.addInitScript((l) => localStorage.setItem("balance.locale", l), cfg.locale);
  await ctx.addCookies([{ name: "balance.locale", value: cfg.locale, url: cfg.appUrl }]);
  if (opts.theme) {
    // next-themes' own storage key. Seeding it before the first paint is what keeps the run off
    // the no-flash script's fallback — a theme applied after load would be measured mid-swap.
    await ctx.addInitScript((v) => localStorage.setItem("balance-theme", v), opts.theme);
  }

  const page = await ctx.newPage();
  await page.goto(cfg.appUrl, { waitUntil: "domcontentloaded" });
  await page.waitForTimeout(7000);

  // An error boundary renders BOTH text and buttons, so "no interactive elements" walks straight
  // past it — that is how a broken build reached the period stepper and failed there instead,
  // as a timeout. Check for the boundary by name as well as for the empty case.
  const body = await page.locator("body").innerText();
  const stuck = /^\s*Loading\b/.test(body) || (await page.locator("button").count()) === 0;
  const crashed = /something went wrong|er ging iets mis/i.test(body);
  if (stuck || crashed) {
    throw new Error(
      `The app is not usable — it shows "${body.slice(0, 60).replace(/\s+/g, " ")}". ` +
        (crashed
          ? "That is the error boundary, not a login screen: the page's own JS failed to load " +
            "or threw. Check the browser console for chunk requests returning 400."
          : "The server is serving a dist directory whose chunks are gone; restart it.") +
        " See README, trap 1.",
    );
  }

  // The period chip is the only aria-haspopup button whose label carries a year. Role-name
  // matching does not find it (its name is composed from icon + label + chevron) and bare
  // aria-haspopup also matches the user menu.
  const chip = page
    .locator('button[aria-haspopup="true"]')
    .filter({ hasText: /20\d\d/ })
    .first();

  // Without this the run dies on a bare TimeoutError from the first chip click, which says
  // nothing about the actual cause. The setup wizard and the login screen both render plenty of
  // buttons, so the "no interactive elements" check above walks straight past them.
  if ((await chip.count()) === 0 && opts.requirePeriodChip === false) {
    return page; // narrow shell: its own picker, no desktop chip — caller states the period
  }
  if ((await chip.count()) === 0) {
    const heading = ((await page.locator("h1, h2").first().textContent()) || "").trim();
    throw new Error(
      `No period chip on the page, so this is not the dashboard — probably the setup wizard or ` +
        `the login screen${heading ? ` (heading: "${heading.slice(0, 60)}")` : ""}. ` +
        `No valid session (${typeof cfg.storageState === "string" ? cfg.storageState : "sessionToken from local.config.json"}). See README, trap 4.`,
    );
  }

  for (let i = 0; i < monthSteps; i++) {
    const before = (await chip.textContent()) || "";
    await chip.click();
    await page.waitForSelector('button[aria-haspopup="true"][aria-expanded="true"]', {
      timeout: 5000,
    });
    /* THE RELATIVE STEPPER, NOT THE PRESET CHIP — measured 12 September 2026, and the difference
       is why `monthSteps: 2` could never have worked.

       This read `button[aria-label="Vorige maand"]`. Two things are wrong with that. The button
       carrying those words has carried them as TEXT rather than as an attribute since her period
       picker was rebuilt, so a CSS attribute selector matched nothing and every run died here on a
       bare TimeoutError — with `monthSteps: 2` in local.config.json, that is every run, which
       makes the route CLAUDE.md names for visual work unusable. And that button is a PRESET, not a
       step: "Vorige maand" means the month before today, so clicking it twice lands on the same
       month twice. Measured: september -> augustus -> augustus.

       `period.prevMonth` is the stepper — the chevron beside the month name — it is relative, it
       carries a real `aria-label`, and it moves the applied period. Measured over three rounds:
       september -> augustus -> juli -> juni. So the original instruction stands unchanged; it was
       pointed at the wrong control. Match the ATTRIBUTE, never the accessible name — see
       config.mjs, assertPeriodMoved.

       The count is asserted rather than trusted, because the failure that instruction exists to
       prevent is `.first()` quietly landing on a chart's own previous arrow. */
    const back = page.locator(
      'button[aria-label="Eén maand terug"], button[aria-label="One month back"]',
    );
    const candidates = await back.count();
    if (candidates !== 1) {
      // Name them. "Matched 2" sends the reader back to the browser to find out which two, and
      // the answer is usually one line of markup.
      const seen = [];
      for (let k = 0; k < candidates; k++) {
        const el = back.nth(k);
        seen.push(
          `[${k}] visible=${await el.isVisible()} class="${((await el.getAttribute("class")) || "").slice(0, 60)}"`,
        );
      }
      throw new Error(
        `The month stepper matched ${candidates} buttons, not 1. Picking one would risk a shot of ` +
          `the wrong month, which is the failure this harness exists to refuse — see README, ` +
          `trap 3, and config.mjs, assertPeriodMoved.\n  ${seen.join("\n  ")}`,
      );
    }
    await back.click();
    await page.keyboard.press("Escape");
    await page.waitForTimeout(2500);
    assertPeriodMoved(before, (await chip.textContent()) || "");
  }

  // The expected figure is per-CELL: one pinned value cannot vouch for three different months,
  // and asserting the July figure on a June page is how a sweep would report a false miss.
  const expect =
    opts.expectValue === null
      ? null
      : (opts.expectValue ?? (monthSteps === cfg.monthSteps ? cfg.expectValue : null));
  if (expect) assertExpectedData(await page.locator("body").innerText(), expect);
  return page;
}

if (import.meta.url === `file://${process.argv[1]}`) {
  const outDir = process.argv[2] ?? "harness-out";
  const height = Number(process.argv[3] ?? 560);
  mkdirSync(outDir, { recursive: true });
  const cfg = loadConfig();
  const banner = fontMapBanner(cfg);
  if (banner) console.log(`\n${banner}\n`);
  const browser = await chromium.launch();
  const clip = { x: 0, y: 0, width: cfg.viewport.width, height };

  const ref = await openReference(browser, cfg);
  await ref.screenshot({ path: join(outDir, "reference.png"), clip });

  const app = await openApp(browser, cfg);
  await app.screenshot({ path: join(outDir, "app.png"), clip });

  await browser.close();
  console.log(`wrote ${join(outDir, "reference.png")} and ${join(outDir, "app.png")}`);
}
