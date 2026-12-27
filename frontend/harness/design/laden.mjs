/**
 * THE EXPAND PASS — every surface on her board that only exists after a click, against ours.
 *
 * WHY THIS FILE EXISTS, and it is the largest gap this programme has had. `audit.mjs` compares her
 * board with ours in the RESTING state: it opens both documents, moves the pointer to 0,0, blurs
 * whatever has focus, and measures. Her ijkpunt carries FIFTEEN surfaces that open — each bound to
 * its own state variable (`vermogen`, `veilig`, `welzijn`, `geld`, `uit`, `tkLade`, `vast`, `shop`,
 * `zorg`, …) — and not one of them had ever been rendered, let alone compared. Every number this
 * harness has reported is about the board before you touch it.
 *
 * The owner found it by clicking one open. Her Vermogen drawer holds fourteen text runs: the
 * twelve-month endpoints, a three-row split of grown / paid-in / possessions, and one sentence
 * naming the difference between them. Ours holds six. The drawer EXISTS on our side — what is
 * missing is what it says, and no gate could see that because no gate ever opened it.
 *
 * WHAT IT DOES. Opens both boards, finds every `[aria-expanded]`, clicks each one on its own,
 * reads the surface it controls, closes it again, and reports the two sides in words rather than
 * in properties. Pairing is by CARD, not by label: an expander belongs to the card it sits in,
 * her card names and ours already pair in `audit.mjs`, and within a card the order is stable.
 * Labels are a bad key — hers are Dutch sentences ("Toon ontwikkeling over twaalf maanden") and
 * ours are what a screen reader needs, and they do not have to agree.
 *
 * WHAT IT DOES NOT COVER, printed on every run because that is the lesson this file is named
 * after:
 *  - it opens ONE surface at a time. A drawer opened while another is open is a different state,
 *    and her rule that only one may be open board-wide is not checked here.
 *  - it reads TEXT, not geometry. Two drawers holding the same words at different sizes come out
 *    equal. Use `component.mjs` for the pixels once the words agree.
 *  - `[aria-expanded]` is the key on both sides, so a surface that opens WITHOUT announcing itself
 *    is invisible to this file exactly as it is to a screen reader. That is a finding, not a gap:
 *    it is reported as such.
 *  - hover, keyboard focus, scroll position, a second page, a filled form and an error after
 *    submit are all still unmeasured by everything. See `docs/rules/design-system.md`.
 *
 * Run from `frontend/`:
 *   PLAYWRIGHT_BROWSERS_PATH=./.playwright-browsers node harness/design/laden.mjs
 */
import { chromium } from "playwright";
import { writeFileSync } from "node:fs";

import { loadConfig } from "./config.mjs";
import { openApp } from "./render.mjs";
import { PAGE_CARDS } from "./surfaces.mjs";

const cfg = loadConfig();

/**
 * Open one expander, read what it controls, close it again.
 *
 * The surface is `aria-controls` where the author gave one, and otherwise the first box below the
 * trigger that is big enough to be a drawer. That fallback is stated rather than silent: a trigger
 * with no `aria-controls` is already half-broken for a screen reader, and guessing its target is
 * the best this can do.
 */
const READ_ONE = (i) => `
(() => {
  const els = [...document.querySelectorAll("[aria-expanded]")];
  const btn = els[${i}];
  if (!btn) return null;
  const label = ((btn.getAttribute("aria-label") || "") || (btn.innerText || ""))
    .replace(/\\s+/g, " ").trim().slice(0, 60);
  const bb = btn.getBoundingClientRect();
  const declared = !!btn.getAttribute("aria-controls");

  /* WHAT APPEARED, found by difference rather than by guessing where to look.
     The first version walked up from the trigger and took the first big box below it. That works
     for a drawer that falls out of its own card and finds NOTHING for a surface rendered in a
     portal — which is how our period popover and our copilot panel both came back empty, and an
     empty reading is indistinguishable from "we do not have it". So: photograph every visible box
     before the click, and afterwards take the largest one that was not visible before. */
  const seen = new Set();
  for (const e of document.querySelectorAll("body *")) {
    const cs = getComputedStyle(e);
    if (cs.display === "none" || cs.visibility === "hidden") continue;
    const r = e.getBoundingClientRect();
    if (r.width > 0 && r.height > 0) seen.add(e);
  }
  btn.click();
  return new Promise((res) => setTimeout(() => {
    const id = btn.getAttribute("aria-controls");
    let host = id ? document.getElementById(id) : null;
    if (!host) {
      let best = null;
      for (const e of document.querySelectorAll("body *")) {
        if (seen.has(e)) continue;
        const cs = getComputedStyle(e);
        if (cs.display === "none" || cs.visibility === "hidden") continue;
        const r = e.getBoundingClientRect();
        if (r.width < 120 || r.height < 30) continue;
        if (e.contains(btn)) continue;
        if (best && best.contains(e)) continue;
        if (!best || r.width * r.height > best.getBoundingClientRect().width * best.getBoundingClientRect().height) best = e;
      }
      host = best;
    }
    const runs = [];
    if (host) {
      const walk = (e) => { for (const n of e.childNodes) {
        if (n.nodeType === 3) { const v = n.nodeValue.replace(/\\s+/g, " ").trim(); if (v) runs.push(v); }
        else if (n.nodeType === 1 && getComputedStyle(n).display !== "none") walk(n);
      } };
      walk(host);
    }
    const box = host ? host.getBoundingClientRect() : null;
    btn.click();
    setTimeout(() => res({
      label, declared, portal: !!(host && !host.closest("[aria-expanded]") && !declared),
      at: Math.round(bb.x) + "," + Math.round(bb.y),
      rx: Math.round(bb.x), ry: Math.round(bb.y),
      h: box ? Math.round(box.height) : 0,
      w: box ? Math.round(box.width) : 0,
      runs,
    }), 150);
  }, 600));
})()`;

const COUNT = `[...document.querySelectorAll("[aria-expanded]")].length`;

/** Which card an expander sits in, so the two sides can be paired by surface and not by wording. */
const CARD_OF = (cards) => `
(() => {
  const cards = ${JSON.stringify(cards)};
  return [...document.querySelectorAll("[aria-expanded]")].map((e) => {
    /* A trigger that FLOATS over the board belongs to no card. Our copilot orb is fixed to the
       bottom-right corner and happens to hover over the wide transactions card, which handed it
       that card's name and then paired it with her Geldstroom drawer. */
    let fixed = false;
    for (let n = e; n && n !== document.body; n = n.parentElement) {
      if (getComputedStyle(n).position === "fixed") { fixed = true; break; }
    }
    if (fixed) return null;
    const r = e.getBoundingClientRect();
    /* The SMALLEST card that contains it, not the first. A wide zone card overlaps the columns
       beside it, so first-match gave the search field and the period control to Transacties. */
    const hits = cards.filter((c) => r.x >= c.x - 2 && r.y >= c.y - 2 && r.x <= c.right + 2 && r.y <= c.bottom + 2);
    hits.sort((a, b) => (a.right - a.x) * (a.bottom - a.y) - (b.right - b.x) * (b.bottom - b.y));
    return hits.length ? hits[0].title : null;
  });
})()`;

async function sweep(page, label) {
  const cards = await page.evaluate(PAGE_CARDS);
  const owners = await page.evaluate(
    CARD_OF(
      cards.map((c) => ({
        title: c.title,
        x: c.x,
        y: c.y,
        right: c.right,
        bottom: c.bottom,
      })),
    ),
  );
  const n = await page.evaluate(COUNT);
  const out = [];
  for (let i = 0; i < n; i++) {
    const r = await page.evaluate(READ_ONE(i));
    if (r) out.push({ ...r, card: owners[i] ?? "(buiten een kaart)" });
  }
  console.log(`${label}: ${out.length} vlakken die opengaan`);
  /* The BOARD's own left edge, not the leftmost trigger — hers is a fixed 1300px board at x=0 and
     ours a centred column at x=50, and a trigger-derived origin lets one stray button (our
     skip-link at 0,0) shift the whole comparison. Same correction `audit.mjs` needed. */
  out.origin = cards.length ? Math.min(...cards.map((c) => c.x)) : 0;
  return out;
}

const browser = await chromium.launch();

const ref = await browser.newPage({ viewport: cfg.viewport });
await ref.goto(cfg.refHtmlUrl, { waitUntil: "networkidle" });
await ref.waitForTimeout(1200);
const hers = await sweep(ref, "haar bord");

const app = await openApp(browser, cfg, { theme: "light", monthSteps: cfg.monthSteps });
const ours = await sweep(app, "ons bord ");

await browser.close();

/**
 * Pair by card, then by order within the card.
 *
 * Not by label. Hers read like sentences a designer writes ("Toon ontwikkeling over twaalf
 * maanden") and ours like what a screen reader needs ("Vermogen"), and there is no reason those
 * should agree — insisting on it would report every pair as missing.
 */
const byCard = (list) => {
  const m = new Map();
  for (const e of list) {
    if (!m.has(e.card)) m.set(e.card, []);
    m.get(e.card).push(e);
  }
  return m;
};
const H = byCard(hers);
const O = byCard(ours);

/* Within a card, nearest position wins — the header holds four unrelated expanders and taking
   them in DOM order paired her period chip with our user menu and her notifications bell with our
   avatar. Both sides are measured from their own board origin (hers left-aligned at 0, ours a
   centred 1300px column), which is the same 50px correction `audit.mjs` needed. */
const hOx = hers.origin ?? 0;
const oOx = ours.origin ?? 0;
/* A pair must EARN it. Forcing the nearest survivor produced the mistake this whole round is
   about: her Geldstroom drawer against our copilot history, her Uitgavenpatroon drawer against our
   Geldstroom one. Two honest lines beat one wrong pair, so beyond 120 combined pixels the two
   sides are reported apart. */
/* THE CARD IS THE KEY, and position only breaks ties inside it. The first attempt scored on x AND
   y and reported twelve of her fifteen as missing — including Vermogen, which I had already read
   open on both sides. Of course it did: the two boards order their masonry differently, so the
   same card sits at a different height and a y term makes every pair look far apart. A card that
   holds one expander on each side IS the pair; only a card holding several needs a tie-break, and
   then x alone (origin-corrected) is the honest one. */
const MAX_D = 200;
/* Our transactions table gives every row a category picker and a ⋯ menu — twelve expanders she
   does not have, because her table is a grid of divs and carries neither. They are set aside so
   they cannot steal a partner, and counted so they are not silently dropped. */
const isRowMenu = (e) => /Categorie wijzigen|Meer opties/i.test(e.label);
const rowMenus = ours.filter(isRowMenu).length;

const rows = [];
for (const [card, hs] of H) {
  const pool = (O.get(card) ?? []).filter((e) => !isRowMenu(e));
  for (const h of hs) {
    let best = null;
    let bestD = Infinity;
    for (const o of pool) {
      const d = hs.length === 1 && pool.length === 1 ? 0 : Math.abs(h.rx - hOx - (o.rx - oOx));
      if (d < bestD) {
        bestD = d;
        best = o;
      }
    }
    if (best && bestD <= MAX_D) pool.splice(pool.indexOf(best), 1);
    else best = null;
    rows.push({ card, her: h, our: best });
  }
  for (const o of pool) rows.push({ card, her: null, our: o });
}
for (const [card, os] of O)
  if (!H.has(card)) for (const o of os) if (!isRowMenu(o)) rows.push({ card, her: null, our: o });

console.log("");
console.log("=".repeat(96));
console.log("WAT ER OPENGAAT — haar inhoud naast de onze, in woorden");
console.log("=".repeat(96));

const say = (e) =>
  !e
    ? "        — bestaat niet —"
    : `        ${e.h}px · ${e.runs.length} tekstruns\n        ${e.runs.join(" · ").slice(0, 320) || "(leeg — de knop opent niets dat deze pas kan lezen)"}`;

let missing = 0;
let thinner = 0;
let undeclared = 0;
for (const r of rows) {
  const name = r.her?.label || r.our?.label || "?";
  console.log(`\n── ${r.card} · ${name}`);
  console.log("  ZIJ:");
  console.log(say(r.her));
  console.log("  WIJ:");
  console.log(say(r.our));
  if (r.her && !r.our) missing += 1;
  else if (r.her && r.our && r.our.runs.length < r.her.runs.length) thinner += 1;
  if (r.our && !r.our.declared) undeclared += 1;
}

console.log("");
console.log("=".repeat(96));
console.log(
  `${rows.length} regels · ${missing} die zij heeft en wij niet · ${thinner} waar de onze minder zegt dan de hare` +
    `\n${rowMenus} van onze uitklappers zijn de per-rij menus van de transactietabel, die zij niet heeft — apart gezet, niet vergeleken`,
);
if (undeclared)
  console.log(
    `${undeclared} van onze knoppen dragen GEEN aria-controls — een schermlezer hoort dat er iets\n` +
      "opengaat maar krijgt niet te horen wát. Deze pas raadt het doel; een schermlezer kan dat niet.",
  );
console.log("");
console.log(
  "WAT DEZE PAS NIET DEKT — omdat een poort die zijn eigen bereik niet noemt zelf blind wordt:",
);
console.log("  · één vlak tegelijk. Twee open laden zijn een derde toestand, en haar regel dat er");
console.log("    er maar één tegelijk open mag staan wordt hier niet getoetst.");
console.log("  · WOORDEN, geen pixels. Twee laden met dezelfde tekst op andere maten komen hier");
console.log("    gelijk uit. Voor de maten is component.mjs er, zodra de woorden kloppen.");
console.log("  · alleen wat zich met `aria-expanded` aankondigt. Een vlak dat zonder dat opengaat");
console.log("    is hier onzichtbaar — precies zoals voor een schermlezer.");
console.log("  · de PARING is per kaart, en waar de twee borden andere kaarten op andere plekken");
console.log(
  "    hebben blijft er kruiswerk over — je ziet dat aan een ZIJ en een WIJ die duidelijk",
);
console.log(
  "    niet over hetzelfde gaan. Die worden bewust NIET rechtgetrokken: twee losse regels",
);
console.log("    zijn eerlijker dan een verzonnen paar.");
console.log(
  "  · hover, toetsenbordfocus, scrollstand, een tweede pagina, een ingevuld formulier en",
);
console.log(
  "    een fout na verzenden blijven door ALLES ongemeten. Zie docs/rules/design-system.md.",
);

writeFileSync("harness-out/laden.json", JSON.stringify({ hers, ours, rows }, null, 1));
