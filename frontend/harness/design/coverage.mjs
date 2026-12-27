/**
 * The measurement MATRIX, and the coverage statement that goes with every result.
 *
 * `measure.mjs` compares one month, at one width, in one state, across the surfaces its probe
 * can find — and that is a sample. Reporting a sample's result as a statement about the whole
 * dashboard is the same shape as the trace sweep that ran one round over the current month and
 * was therefore blind to everything that only breaks historically: the number looked like
 * coverage because nothing printed what it had not looked at.
 *
 * So this module does two things, and the second matters more than the first:
 *
 *   1. it sweeps periods x viewports x states rather than one cell;
 *   2. it prints WHAT WAS MEASURED and WHAT WAS NOT, every run, next to the findings.
 *
 * A result without that header is not usable. "Two differences across six surfaces in July at
 * 1300px, states not covered" is a sentence someone can act on. "It matches" is not.
 *
 * Run from `frontend/`:
 *   PLAYWRIGHT_BROWSERS_PATH=./.playwright-browsers node harness/design/coverage.mjs
 */
import { chromium } from "playwright";
import { loadConfig, fontMapBanner } from "./config.mjs";
import { openReference, openApp } from "./render.mjs";
import { PROBE, diff } from "./measure.mjs";

/**
 * The periods that behave differently, not three arbitrary months.
 *
 * - `current` is the live case, and the only one where the net-worth trace exists at all.
 * - `historical` is a past month WITH data: the figures are real but the trace is null by
 *   design, so the card's right-hand column takes its fallback.
 * - `pre-history` is a month before the first snapshot, where the net-worth legs drop out AND
 *   the headline becomes a stand-in labelled with another date.
 *
 * Those are three different renderings of the same card. Measuring only the first is what let
 * an empty right-hand column ship.
 */
export const PERIODS = [
  { name: "current", monthSteps: 0 },
  { name: "historical", monthSteps: 1 },
  { name: "pre-history", monthSteps: 18 },
];

/**
 * Desktop is the delivered canvas (1300px content inside a 1400px window). The phone width is
 * the one the shell is built for. NOTE what the phone can and cannot be checked against: v3.5
 * delivers a type-scale SPECIMEN at 390px (three rows naming nadruk/rij/meta), not a phone
 * dashboard, so there is no reference layout to diff a phone screen against. What is checkable
 * is whether the shell uses her three sizes for those three roles.
 */
export const VIEWPORTS = [
  { name: "desktop-1400", width: 1400, height: 1000 },
  { name: "phone-390", width: 390, height: 844 },
];

/** Interaction states the resting screenshot cannot show. */
export const STATES = ["rest", "hover", "focus", "modal-open"];

/**
 * Everything this harness does NOT look at, stated rather than left to be assumed.
 * Kept next to the code that produces the result, so it cannot drift from what is true.
 */
export const NOT_MEASURED = [
  // The most important limitation, first: the probe finds surfaces by their uppercase
  // micro-label, so a card WITHOUT one is invisible to it. Six surfaces is not the dashboard —
  // it is the subset that happens to carry a label the probe recognises.
  "cards with NO uppercase micro-label — the probe cannot see them, so 6 surfaces is a subset " +
    "of ~15 cards, not the dashboard",
  "icon GLYPHS — the probe reads type, colour and box, never which icon was drawn",
  "spacing BETWEEN cards, and the masonry column assignment",
  "scroll position and anything below the probe's y-cap",
  "animation and transition timing",
  // Owner decision 2026-07-27: the phone shell is OUT OF SCOPE until a phone translation is
  // delivered. v3.5 gives a type-scale specimen at 390px (three rows naming nadruk/rij/meta),
  // which is enough to check the scale and nothing else. Inventing the rest would make the
  // shell our design rather than hers, so the cells are visited and left undiffed on purpose.
  "the phone SHELL — UNMEASURED by decision. v3.5 delivers a type-scale specimen at 390px, " +
    "not a phone dashboard, so there is no reference layout to diff against. The three sizes " +
    "(15 nadruk / 13 row / 12 meta) are checked; the layout is not, and is not being changed",
  "print / PDF output, which runs a different font pipeline (see design-system.md)",
  "dark theme — every reference page in the handoff is rendered light",
  "empty states, which need a dataset with no rows rather than a different month",
  "disabled and selected states, which need a control in that state on the pinned screen",
];

/** One cell's result. `error` means the cell could not be visited at all — never a silent skip. */
async function measureCell(browser, cfg, { period, viewport, state }) {
  const cell = { period: period.name, viewport: viewport.name, state, findings: [], surfaces: 0 };
  try {
    const narrow = viewport.width < 640;
    const app = await openApp(browser, cfg, {
      // The phone shell has its own period control, so the desktop chip is not there to step.
      // Its cells are period-INDEPENDENT and the coverage line says so rather than pretending.
      monthSteps: narrow ? 0 : period.monthSteps,
      requirePeriodChip: narrow ? false : undefined,
      viewport: { width: viewport.width, height: viewport.height },
    });
    if (state === "hover" || state === "focus") {
      const target = app.locator("button").first();
      if ((await target.count()) > 0) {
        if (state === "hover") await target.hover();
        else await target.focus();
        await app.waitForTimeout(250);
      }
    }
    if (state === "modal-open") {
      // The scrim is a state no resting shot can show, and the handoff gives it its own rule
      // (a panel dims the page, a popover does not). Open the period picker, which is the one
      // overlay reachable from every period without mutating anything.
      const chip = app
        .locator('button[aria-haspopup="true"]')
        .filter({ hasText: /20\d\d/ })
        .first();
      if ((await chip.count()) > 0) {
        await chip.click();
        await app.waitForTimeout(400);
      }
    }
    const rows = await app.evaluate(PROBE, viewport.height * 0.7);
    cell.surfaces = rows.length;
    cell.rows = rows;
    await app.context().close();
  } catch (err) {
    cell.error = err.message.split("\n")[0].slice(0, 160);
  }
  return cell;
}

if (import.meta.url === `file://${process.argv[1]}`) {
  const cfg = loadConfig();
  const browser = await chromium.launch();

  const ref = await openReference(browser, cfg);
  const refRows = await ref.evaluate(PROBE, cfg.viewport.height * 0.7);

  const cells = [];
  for (const period of PERIODS) {
    for (const viewport of VIEWPORTS) {
      for (const state of STATES) {
        // States only vary the desktop cell: the phone has no reference layout to diff, so
        // sweeping its states would multiply runs without adding a comparison.
        if (viewport.name !== "desktop-1400" && state !== "rest") continue;
        cells.push(await measureCell(browser, cfg, { period, viewport, state }));
      }
    }
  }
  await browser.close();

  const banner = fontMapBanner(cfg);
  console.log("\n══ COVERAGE ══");
  if (banner) console.log(banner);
  console.log(
    `reference: ${refRows.length} surface(s) · periods: ${PERIODS.map((p) => p.name).join(", ")}` +
      ` · viewports: ${VIEWPORTS.map((v) => v.name).join(", ")} · states: ${STATES.join(", ")}`,
  );
  console.log(`cells visited: ${cells.length}`);

  console.log("\n══ RESULT PER CELL ══");
  let compared = 0;
  for (const cell of cells) {
    const id = `${cell.period}/${cell.viewport}/${cell.state}`;
    if (cell.error) {
      console.log(`  ${id.padEnd(38)} NOT VISITED — ${cell.error}`);
      continue;
    }
    // Only the desktop resting cell has a like-for-like reference to diff against.
    const comparable = cell.viewport === "desktop-1400" && cell.state === "rest";
    if (!comparable) {
      console.log(
        `  ${id.padEnd(38)} ${String(cell.surfaces).padStart(2)} surface(s), no reference to diff`,
      );
      continue;
    }
    // Data-dependent properties (a value's text and its sign-driven colour) only mean anything
    // on the month the mock was drawn from; elsewhere they compare two datasets.
    const isRefMonth = cell.period === cfg.referencePeriod;
    const findings = diff(refRows, cell.rows, { includeData: isRefMonth });
    compared++;
    console.log(
      `  ${id.padEnd(38)} ${String(cell.surfaces).padStart(2)} surface(s), ` +
        `${findings.length} difference(s)` +
        (isRefMonth ? " [structure + data]" : " [structure only — other month's data]"),
    );
    for (const f of findings) {
      console.log(
        `      ${f.where.padEnd(32)} ${f.what.padEnd(7)} ref=${String(f.ref).padEnd(22)} app=${f.app}`,
      );
    }
  }

  console.log("\n══ NOT MEASURED ══");
  for (const item of NOT_MEASURED) console.log(`  · ${item}`);
  console.log(
    `\n${compared} of ${cells.length} cell(s) had a reference to compare against. Everything ` +
      `else was VISITED but not diffed — a visit proves the screen renders, not that it matches.`,
  );
}
