#!/usr/bin/env node
/**
 * THE v5.0 ROUND, ON THE REVIEW INSTANCE — everything this round changed, in one pass.
 *
 * The four things the owner asked to see (the five rungs moving, Zen actually running, the menu on
 * every card, the orb at its three sizes), plus the two things that do not show up in computed
 * styles and were the reason for doing this on a real instance at all:
 *
 *   · does the card menu's reserved slot really hold still under a moving pointer
 *   · do Zen's four steps read as ONE movement, and if not, where is the seam
 *
 * The second is sampled rather than judged: frames across the transition, so the seam between the
 * card's collapse (starts at `--d`, runs 560) and the room's veil (starts at a fixed 200) can be
 * SEEN per column rather than reasoned about.
 *
 * KNOWN BUG, not yet fixed: the "card that already has a chevron" selector matches on
 * `button[aria-expanded]` anywhere in the card, which picks Terugkerend — whose chevrons are in
 * its FOOTER. The shot it produces is a correct menu on the wrong kind of card. The header-chevron
 * cards are Vermogen and Veilig om uit te geven, and both of those now carry NO menu (top band),
 * so the case to photograph is a masonry card with a header control: "Trends per categorie", whose
 * year stepper sits beside the mark.
 *
 * SAMPLING FLOOR — roughly 200ms, and it is honest rather than incidental. Playwright's `click()`
 * runs actionability checks before it dispatches, which costs ~140-200ms on this board, so the
 * clock cannot be started any closer to the transition than that. Every label below is the wall
 * clock from the click, printed beside the frame; a label of 60 will report ~200 actual and the
 * ACTUAL is the number to quote. Do not draw a conclusion about anything happening before ~200ms
 * from these frames — there is no frame there to draw it from.
 *
 * Run from `frontend/`:  node harness/design/v5-ronde.mjs [outDir]
 */
import { mkdirSync } from "node:fs";
import { chromium } from "playwright";
import { loadConfig } from "./config.mjs";
import { openApp } from "./render.mjs";

const OUT = process.argv[2] ?? "harness-out/v5";
const cfg = await loadConfig();
mkdirSync(OUT, { recursive: true });

/** Is the board currently in rest? Read from the root, the only writer of `data-rest`. */
const isResting = (page) => page.evaluate(() => document.documentElement.dataset.rest === "on");

const browser = await chromium.launch();
const shot = (page, name, opts = {}) =>
  page.screenshot({ path: `${OUT}/${name}.png`, ...opts }).then(() => console.log(`  → ${name}`));

for (const theme of ["light", "dark"]) {
  console.log(`[v5] ${theme}`);
  const page = await openApp(browser, { ...cfg, colorScheme: theme }, { theme });

  // 1 · the board at rest, with the orb in situ bottom-right where the ijkpunt puts it
  /* Long enough for the charts' entrance clip to finish — see the note in vorm-afdruk.mjs. */
  await page.waitForTimeout(1800);
  await shot(page, `board-${theme}`, { fullPage: false });

  // 2 · the orb in situ, cropped to the corner it lives in
  const orb = page.locator('[data-orb="meter"]').first();
  if (await orb.count()) {
    const box = await orb.boundingBox();
    if (box) {
      await shot(page, `orb-in-situ-${theme}`, {
        clip: {
          x: Math.max(0, box.x - 150),
          y: Math.max(0, box.y - 110),
          width: 260,
          height: 200,
        },
      });
    }
  }

  // 3 · THE RESERVED SLOT. Every card head is measured with the pointer away and then ON the card;
  //     a title whose left edge or width moves between the two is the twitch the slot exists to
  //     prevent, and it is invisible in a still.
  const cards = await page.locator("[data-kaart]").all();
  const shifts = [];
  for (const card of cards.slice(0, 15)) {
    const id = await card.getAttribute("data-kaart");
    const title = card.locator("h3, h2").first();
    if (!(await title.count())) continue;
    const before = await title.boundingBox();
    await card.hover({ position: { x: 40, y: 20 } }).catch(() => {});
    await page.waitForTimeout(260);
    const after = await title.boundingBox();
    const menu = card.locator("[data-card-menu]");
    shifts.push({
      id,
      menus: await menu.count(),
      dx: before && after ? +(after.x - before.x).toFixed(2) : null,
      dw: before && after ? +(after.width - before.width).toFixed(2) : null,
    });
    await page.mouse.move(2, 2);
    await page.waitForTimeout(120);
  }
  console.table(shifts);
  const menuTotal = await page.locator("[data-card-menu]").count();
  const orbs = await page.evaluate(() =>
    [...document.querySelectorAll("[data-orb]")].map((e) => ({
      role: e.dataset.orb,
      size: Math.round(e.getBoundingClientRect().width),
      state: e.dataset.state,
    })),
  );
  console.log(`  cards with a menu, page-wide: ${menuTotal}`);
  console.table(orbs);

  // 4 · the menu OPEN on a card that already has a chevron
  /* THE CARD MUST HAVE ITS CONTROL IN THE HEAD, not in its footer — this matched on any
     `aria-expanded` in the card and so picked Terugkerend, whose chevrons are in its FOOTER. The
     shot it produced was a correct menu on the wrong kind of card, which proves nothing about the
     `[control] [menu]` row.
     Since the top band gave up its menu, "Trends per categorie" is the only surviving instance of
     case 1 on the whole board: its year stepper sits in the head beside the mark. Named, because
     a structural selector for "a control in the head" would match the mark itself. */
  const withChevron = page.locator('[data-kaart="category_trend"]').first();
  if (await withChevron.count()) {
    const id = await withChevron.getAttribute("data-kaart");
    await withChevron.hover({ position: { x: 40, y: 20 } });
    await page.waitForTimeout(240);
    await withChevron.locator("[data-card-menu]").first().click();
    await page.waitForTimeout(420);
    const box = await withChevron.boundingBox();
    if (box) {
      await shot(page, `menu-open-${id}-${theme}`, {
        clip: { x: box.x - 8, y: box.y - 8, width: box.width + 16, height: 260 },
      });
    }
    await page.keyboard.press("Escape");
    await page.waitForTimeout(200);
  }

  // 5 · ZEN, SAMPLED THROUGH THE TRANSITION. The switch is pressed and frames are taken across the
  //     full run, so the seam between step 2 (per column, from --d) and step 4 (fixed 200) shows.
  const zen = page
    .locator(
      'button[aria-label*="Detail op het dashboard"], button[aria-label*="Detail on the dashboard"]',
    )
    .first();
  if (await zen.count()) {
    /* ONE RUN PER FRAME, AND THE LABEL IS THE WALL CLOCK.
       This was one click followed by a loop of waits, with `elapsed` advanced by the NOMINAL
       delay — while `shot()` (a 2800x2000 PNG encode plus a disk write) sat inside the loop and
       cost real time nobody counted. Every label after the first understated the truth by the sum
       of the preceding screenshots, and the measured consequence was that frames 200 through 900
       were identical in everything Zen touches: the transition had finished before the second
       sample. Only the 060 label was ever true, which made the whole strip unusable for the one
       question it existed to answer.
       So: return to rest, then take exactly ONE frame per run at a deadline measured from that
       run's own click. Slower, and the only way the numbers mean anything. */
    for (const t of [60, 140, 220, 320, 440, 600, 800]) {
      if (await isResting(page)) {
        await zen.click();
        await page.waitForTimeout(1000);
      }
      const t0 = Date.now();
      await zen.click();
      const wait = t - (Date.now() - t0);
      if (wait > 0) await page.waitForTimeout(wait);
      const real = Date.now() - t0;
      await shot(page, `zen-in-${String(t).padStart(3, "0")}ms-${theme}`, { fullPage: false });
      console.log(`    label ${t}ms · actual ${real}ms at capture`);
    }
    await page.waitForTimeout(900);
    await shot(page, `zen-settled-${theme}`);
    await zen.click();
    await page.waitForTimeout(1200);
    await shot(page, `zen-out-${theme}`);
  } else {
    console.log("  ! no Zen switch found");
  }

  await page.context().close();
}
await browser.close();
console.log(`[v5] done → ${OUT}`);
