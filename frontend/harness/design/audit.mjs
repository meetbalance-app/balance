/**
 * The run: measure every surface on both documents, in both themes, and print one line per
 * difference with a verdict — ordered by what a reader notices first.
 *
 * The report states its own SCOPE first, and the scope is now the honest one. An earlier version
 * of this file compared seven named parts per card: measured, that reached 85 of 1631 painted
 * elements (5.2%), so "no open findings" described the probe rather than the screen. Transacties
 * has 429 elements and four of them were compared. It now pairs EVERY element inside every paired
 * card and compares twenty properties on each, plus both pseudo-elements, plus the space above
 * it, plus its icon's drawing.
 *
 * THE TYPEFACE, and why the machinery for it is still here with nothing in it. Her prototype and
 * the app both render Instrument Sans since ADR-0018, so there is nothing to substitute and
 * `refFontMap` is empty. It was not always: the app rendered Hanken Grotesk, a different face
 * moves every text box, and every width and height this run reports carried that noise — the same
 * mock measured 143px or 145px on the hero card by typeface alone. So the reference is still read
 * TWICE, its declared families first and its geometry second, because that is what lets `ff`
 * compare OUR computed family against HER DECLARED one. That comparison is the only thing that
 * can catch a wrong typeface in the app, and it matters MORE now that the two agree: a regression
 * has nothing loud left to hide behind.
 *
 * Usage, from `frontend/`:
 *   npm run design:audit [out.json]
 */
import { chromium } from "playwright";
import { writeFileSync } from "node:fs";
import { loadConfig } from "./config.mjs";
import { openApp } from "./render.mjs";
import { PAGE_PROBE, probeAndCards } from "./probe.mjs";
import { PAGE_CARDS, rowsInside, rowsAboveCards } from "./surfaces.mjs";
import {
  pairElements,
  medianOffset as rawMedianOffset,
  ELEMENT_KEYS,
  PSEUDO_KEYS,
} from "./pair.mjs";
import { visibilityScore, visibilityBand, paints } from "./visibility.mjs";
import { judge, silentRules, RULE_COUNT } from "./verdicts.mjs";

const cfg = loadConfig();

/**
 * Her token → our face, applied to the reference so geometry compares in one typeface.
 *
 * EMPTY IS THE ANSWER NOW, and the `??` that used to fill it in was the trap. Both documents
 * render Instrument Sans since ADR-0018, so there is nothing to remap — but a default hidden in a
 * `??` meant that deleting the config entry did NOT stop the remap: it fell back to the literal
 * and kept forcing her reference into Hanken. Every width the audit reported would then have been
 * a typeface artefact wearing a design difference's clothes, on a probe whose entire job is to
 * tell those apart. A remap now has to be asked for by name.
 */
const FONT_REMAP = cfg.refFontMap ?? {};

/**
 * The reference carries both themes itself; flipping its root attribute is the whole switch.
 * Returns the page plus the DECLARED font family per element, captured before the remap.
 */
async function openRef(browser, theme) {
  const page = await browser.newPage({ viewport: cfg.viewport });
  await page.goto(cfg.refHtmlUrl, { waitUntil: "networkidle" });
  await page.waitForTimeout(900);
  await page.evaluate(
    (t) => {
      for (const el of document.querySelectorAll("[data-th]")) el.setAttribute("data-th", t);
    },
    theme === "dark" ? "donker" : "licht",
  );
  await page.waitForTimeout(400);

  /* BEFORE the remap: what she asked for, read with THE PROBE ITSELF rather than with a
     look-alike walker. A second walk written by hand drifts out of step the moment either one
     changes its mind about what counts as painted, and an off-by-one here does not fail — it
     reports the neighbouring element's typeface, which is how a mis-read produced twenty-one
     serif/sans swaps that were not there. Joined on the probe's own index, and the join is
     asserted rather than assumed. */
  const declaredRows = await page.evaluate(PAGE_PROBE);

  /* The remap goes on her own font TOKENS rather than on every element: a blanket
     `font-family: … !important` would also overwrite the serif the two documents share, and then
     every figure on the board would be measured in the wrong face to fix the wrong problem. */
  const sans = Object.values(FONT_REMAP)[0];
  if (sans) {
    await page.addStyleTag({
      content: `[data-th] { --f-sans: "${sans}", ui-sans-serif, sans-serif !important; }`,
    });
    await page.waitForTimeout(400);
  }
  return { page, declaredRows };
}

const TOL = { w: 6, h: 4, fs: 0.6, lh: 1.2, ls: 0.05, pad: 0.6, radius: 0.6, gapStyle: 0.6 };

function differs(key, a, b) {
  if (a == null && b == null) return false;
  if (a == null || b == null) return true;
  const na = parseFloat(a);
  const nb = parseFloat(b);
  if (!Number.isNaN(na) && !Number.isNaN(nb) && /^[\d.\-]+(px|em|%)?$/.test(String(a))) {
    return Math.abs(na - nb) > (TOL[key] ?? 0.5);
  }
  return String(a).trim() !== String(b).trim();
}

/** Cards are paired by TITLE, the one label both documents agree on. */
function pair(refCards, appCards) {
  const norm = (s) => (s ?? "").toLowerCase().replace(/[^a-z0-9]/g, "");
  const pairs = [];
  const used = new Set();
  for (const rc of refCards) {
    const i = appCards.findIndex((ac, k) => !used.has(k) && norm(ac.title) === norm(rc.title));
    if (i >= 0) {
      used.add(i);
      pairs.push({ title: rc.title, ref: rc, app: appCards[i] });
    } else {
      pairs.push({ title: rc.title, ref: rc, app: null });
    }
  }
  appCards.forEach((ac, k) => {
    if (!used.has(k)) pairs.push({ title: ac.title, ref: null, app: ac });
  });
  return pairs;
}

/** A short, readable name for an element, so a finding can be found by eye on the page. */
function nameOf(row) {
  if (row.text) return `"${row.text.slice(0, 26)}"`;
  if (row.icon) return `icoon ${row.icon.w}x${row.icon.h}`;
  const box = `${Math.round(row.w)}x${Math.round(row.h)}`;
  if (row.bg) return `vlak ${box}`;
  if (row.borderTop || row.borderBottom || row.borderLeft || row.borderRight) return `lijn ${box}`;
  return `doos ${box}`;
}

const browser = await chromium.launch();
const report = { scope: {}, notes: [], findings: [] };

for (const theme of ["light", "dark"]) {
  const { page: ref, declaredRows } = await openRef(browser, theme);
  /* Her mock is a month IN PROGRESS with a full set of figures, and an instance sitting on the
     first of the month has none — so some cards compare in their edge states rather than as
     drawn. Measured, that is worth about twenty of the loudest findings, not the third it looked
     like: 172 against 152. `AUDIT_MONTH_STEPS` overrides the configured period for a run that
     wants to check that itself; the default stays whatever the box is configured for, expected
     value assertion and all. */
  const monthSteps = process.env.AUDIT_MONTH_STEPS
    ? Number(process.env.AUDIT_MONTH_STEPS)
    : cfg.monthSteps;
  const app = await openApp(browser, cfg, { theme, monthSteps });

  // RESTING state on both sides. Playwright leaves the pointer where it clicked, and the card it
  // lands on then reports its hover border and hover shadow as resting values.
  for (const pg of [ref, app]) {
    await pg.mouse.move(0, 0);
    await pg.evaluate(() => document.activeElement?.blur?.());
    await pg.waitForTimeout(250);
  }

  const refRead = await probeAndCards(ref, PAGE_CARDS);
  const appRead = await probeAndCards(app, PAGE_CARDS);
  const refRows = refRead.rows;
  const refCards = refRead.cards;
  const appRows = appRead.rows;
  const appCards = appRead.cards;
  /* The join, asserted. If the remap changed how many elements paint, the indices no longer line
     up and the typeface comparison is worthless — better to say so than to report the wrong
     neighbour's font on a thousand rows. */
  const fontJoinHolds = declaredRows.length === refRows.length;
  for (const row of refRows) row.declaredFf = fontJoinHolds ? declaredRows[row.i]?.ff : null;
  if (!fontJoinHolds)
    report.notes.push(
      `TYPEFACE NOT COMPARED in ${theme}: the reference painted ${declaredRows.length} elements ` +
        `before the font remap and ${refRows.length} after, so the declared families cannot be ` +
        `joined to the measured rows by index.`,
    );
  const pageHeight = await app.evaluate(() => document.body.scrollHeight);

  let pairedElements = 0;
  let unpaintedRef = 0;
  let unpaintedApp = 0;
  /** The ground everything inside the card in hand is measured against. */
  let cardGround = null;
  /**
   * @param refRow the element on HER side, when there is one. Recorded so a mis-pairing is
   *   visible in the report instead of hiding inside it: "her serif figure was compared with our
   *   subtitle" is obvious the moment both names are on the line, and invisible while only one
   *   is. Three rounds of phantom typeface findings came out of printing one side.
   */
  const emit = (surface, row, part, key, refVal, appVal, refRow) => {
    const box = { w: row?.w ?? 0, h: row?.h ?? 0, y: row?.y ?? 0 };
    const f = { theme, surface, part, key, ref: refVal, app: appVal };
    if (row?.rx !== undefined) f.at = `${Math.round(row.rx)},${Math.round(row.ry)}`;
    if (refRow) {
      f.refAt = `${Math.round(refRow.rx)},${Math.round(refRow.ry)}`;
      f.refIs = nameOf(refRow);
    }
    /* WHAT MAKES IT VISIBLE, handed to the verdict engine rather than guessed from a name.
       An element whose only paint is a pseudo-element is a box that draws nothing of its own —
       our income cells carry their divider as a `::before` where hers are real sibling elements,
       so ours "paints" and hers does not, and the two never pair. The pseudo comparison then never
       runs, because that only happens for a PAIRED element. The judgement is already written down
       (design-system.md: same 1px rule, same inset, same token, drawn on the cell so it cannot be
       left behind when a cell is hidden); the engine just could not see which findings it applied
       to. */
    const ownPaint =
      row?.text ||
      row?.icon ||
      row?.bg ||
      row?.bgImage ||
      row?.shadow ||
      row?.borderTop ||
      row?.borderBottom ||
      row?.borderLeft ||
      row?.borderRight;
    if (!ownPaint && (row?.before || row?.after)) f.paintIsPseudo = true;
    f.score = Math.round(visibilityScore(f, box, pageHeight, paints(row, cardGround)) * 10) / 10;
    f.band = visibilityBand(f.score);
    Object.assign(f, judge(f, { title: surface, theme }));
    report.findings.push(f);
  };

  for (const p of pair(refCards, appCards)) {
    if (!p.ref) {
      emit(p.title, p.app, "kaart", "exists", null, "aanwezig");
      continue;
    }
    if (!p.app) {
      emit(p.title, p.ref, "kaart", "exists", "aanwezig", null);
      continue;
    }
    cardGround = p.app.bg;
    for (const key of ["pad", "gap", "radius", "bg", "border", "shadow"]) {
      if (differs(key, p.ref[key], p.app[key]))
        emit(p.title, p.app, "kaart", key, p.ref[key], p.app[key]);
    }

    const rel = (rows, card) =>
      rowsInside(rows, card).map((r) => ({ ...r, rx: r.x - card.x, ry: r.y - card.y }));
    const refInside = rel(refRows, p.ref);
    const appInside = rel(appRows, p.app);
    const { pairs, refOnly, appOnly } = pairElements(refInside, appInside);
    pairedElements += pairs.length;
    /* A card whose contents sit further apart than one line is not a card with a small drift, and
       saying so once is worth more than the mis-pairings it would otherwise cause downstream. */
    const offset = rawMedianOffset(refInside, appInside);
    if (Math.abs(offset) > 6)
      emit(p.title, p.app, "kaart", "inhoud verschoven", "0px", `${Math.round(offset)}px`);

    for (const [a, b] of pairs) {
      for (const key of ELEMENT_KEYS) {
        /* Leading is a property of the element that HOLDS the text, and after the pairing
           learned to match a wrapper against the box it wraps, one side of such a pair often has
           no text at all. Comparing then reports "hers declares nothing, ours 15.75px" — 396
           times — which is a statement about where the text node sits in the DOM, not about the
           line. Both sides must carry text for the comparison to mean anything. */
        if (key === "lh" && (!a.text || !b.text)) continue;
        // Her DECLARED family against ours. The remap makes the computed one identical by
        // construction, so comparing that would assert nothing at all.
        if (key === "ff") {
          if (a.declaredFf && differs("ff", a.declaredFf, b.ff))
            emit(p.title, b, nameOf(b), "ff", a.declaredFf, b.ff, a);
          continue;
        }
        if (differs(key, a[key], b[key])) emit(p.title, b, nameOf(b), key, a[key], b[key], a);
      }
      // The space above it — where a card's rhythm actually lives.
      if (a.gap && b.gap && differs("h", a.gap.top, b.gap.top))
        emit(p.title, b, nameOf(b), "gap-above", a.gap.top, b.gap.top, a);
      // Both pseudo-elements, a whole drawing technique this probe used to be blind to.
      for (const which of ["before", "after"]) {
        const pa = a[which];
        const pb = b[which];
        if (!pa && !pb) continue;
        if (!pa || !pb) {
          emit(
            p.title,
            b,
            `${nameOf(b)} ::${which}`,
            "exists",
            pa ? "aanwezig" : null,
            pb ? "aanwezig" : null,
            a,
          );
          continue;
        }
        for (const key of PSEUDO_KEYS) {
          if (differs(key, pa[key], pb[key]))
            emit(p.title, b, `${nameOf(b)} ::${which}`, key, pa[key], pb[key], a);
        }
      }
      if (a.icon || b.icon) {
        const ai = a.icon ?? {};
        const bi = b.icon ?? {};
        for (const key of ["viewBox", "strokeWidth", "strokeLinecap"]) {
          if (differs(key, ai[key], bi[key]))
            emit(p.title, b, `${nameOf(b)} icoon`, key, ai[key], bi[key], a);
        }
        if ((ai.shapes ?? []).join("|") !== (bi.shapes ?? []).join("|"))
          emit(
            p.title,
            b,
            `${nameOf(b)} icoon`,
            "drawing",
            (ai.shapes ?? []).join(" "),
            (bi.shapes ?? []).join(" "),
            a,
          );
      }
    }
    /**
     * AN UNPAIRED BOX THAT PAINTS NOTHING IS NOT A DIFFERENCE.
     *
     * React nests one or two levels deeper than her hand-written prototype — a flex wrapper
     * around a flex wrapper — and those extra boxes have no counterpart because they draw
     * nothing at all: no ground of their own, no border, no text, no pseudo-element. Reporting
     * them as "the app paints an element she does not" is false on its face; nothing is painted.
     *
     * They are COUNTED, not hidden: the scope line carries how many were dropped on each side,
     * so the pairing rate stays honest about what it is a rate of.
     */
    for (const r of refOnly) {
      if (!paints(r, cardGround)) {
        unpaintedRef += 1;
        continue;
      }
      emit(p.title, r, nameOf(r), "exists", "aanwezig", null);
    }
    for (const r of appOnly) {
      if (!paints(r, cardGround)) {
        unpaintedApp += 1;
        continue;
      }
      emit(p.title, r, nameOf(r), "exists", null, "aanwezig");
    }
  }

  /**
   * WHAT IS NOT IN ANY CARD, counted before it is compared.
   *
   * The header strip below is one answer to that; it is not the whole one. The orb sits bottom
   * right, the board has its own padding, the page has a ground, and a toast layer exists when
   * something has just happened. Counting the leftovers here means the report can say how much of
   * the screen its own denominator covers, instead of implying that "inside the cards" is the
   * screen.
   */
  const outsideCards = { ref: 0, app: 0 };
  {
    const inAnyCard = (rows, cards) =>
      rows.filter((r) => cards.some((c) => rowsInside([r], c).length));
    for (const [side, rows, cards] of [
      ["ref", refRows, refCards],
      ["app", appRows, appCards],
    ]) {
      const painting = rows.filter((r) => paints(r, null));
      const inside = inAnyCard(painting, cards).length;
      outsideCards[side] = painting.length - inside;
    }
  }

  /**
   * THE HEADER STRIP, which this run used to skip entirely.
   *
   * Measured the same way a card is: pair the elements structurally, compare the same twenty
   * properties. It is emitted as one surface called "Kopbalk" so the report can say how much of
   * its own number comes from outside the cards — and so a clean card set can no longer be read
   * as a clean screen.
   */
  {
    /* THE BOARD'S OWN LEFT EDGE, subtracted per side before anything is paired.
       Cards already get this — `rel()` maps every element to its card's origin — and the header
       did not, so it paired in RAW PAGE COORDINATES. That is only a shared origin if both
       documents put their board at the same page x, and they do not: her ijkpunt is a fixed
       1300px board left-aligned at x=0 in a 1400px viewport, ours is a centred `max-w-[1300px]
       mx-auto` column, so (1400-1300)/2 = 50 sits in every one of our x's.

       Measured before the change: same-width elements exactly 50px apart on both sides
       (`doos 1236x29` at 82,72 against 32,68; `icoon 14x14` at 82,79 against 32,76 — 82 = 50 + 26
       of padding + 6, and 32 = 0 + 26 + 6). Identical layout, fifty pixels of page origin. With
       50 baked into every cost the header's pairs scattered from dx -108 to +89: of 131 findings
       per theme only 31 sat on a correctly paired element. The period chip's two text runs had
       swapped, "nl" was paired with "A", and "Auto" with "NL".

       The residual dy of 4 is REAL and stays — her board's `padding-top:22px` against our
       header's `sm:pt-[18px]` — and it only ever reached the report as a mis-paired `pad`. */
    const originOf = (cards) => (cards.length ? Math.min(...cards.map((c) => c.x)) : 0);
    const refOx = originOf(refCards);
    const appOx = originOf(appCards);
    const refTop = rowsAboveCards(refRows, refCards).map((r) => ({
      ...r,
      rx: r.x - refOx,
      ry: r.y,
    }));
    const appTop = rowsAboveCards(appRows, appCards).map((r) => ({
      ...r,
      rx: r.x - appOx,
      ry: r.y,
    }));
    cardGround = null;
    const { pairs, refOnly, appOnly } = pairElements(refTop, appTop);
    pairedElements += pairs.length;
    for (const [a, b] of pairs) {
      for (const key of ELEMENT_KEYS) {
        if (key === "lh" && !a.text && !b.text) continue;
        if (key === "ff") {
          if (a.declaredFf && differs("ff", a.declaredFf, b.ff))
            emit("Kopbalk", b, nameOf(b), "ff", a.declaredFf, b.ff, a);
          continue;
        }
        if (differs(key, a[key], b[key])) emit("Kopbalk", b, nameOf(b), key, a[key], b[key], a);
      }
    }
    for (const r of refOnly) {
      if (!paints(r, null)) {
        unpaintedRef += 1;
        continue;
      }
      emit("Kopbalk", r, nameOf(r), "exists", "aanwezig", null);
    }
    for (const r of appOnly) {
      if (!paints(r, null)) {
        unpaintedApp += 1;
        continue;
      }
      emit("Kopbalk", r, nameOf(r), "exists", null, "aanwezig");
    }
  }

  report.scope[theme] = {
    refElements: refRows.length,
    appElements: appRows.length,
    refCards: refCards.length,
    appCards: appCards.length,
    pairedElements,
    /* How many PAINTING elements sit in no card at all — the part of the screen this run's
       denominator does not cover. The header strip below is compared now; the orb, the board's
       own padding and the page ground are not. Printed so a clean card set is never read as a
       clean screen. */
    refOutsideCards: outsideCards.ref,
    appOutsideCards: outsideCards.app,
    /* Dropped from the unpaired report because they paint nothing — counted here so the pairing
       rate stays a rate of something real. */
    unpaintedRef,
    unpaintedApp,
    yCap: "none — the whole document, both sides",
  };
}

await browser.close();

report.findings.sort((a, b) => b.score - a.score);

report.notes.push(
  `Reference remapped to ${Object.values(FONT_REMAP).join(", ")} for geometry; its DECLARED ` +
    `families are compared against the app's computed ones, so a wrong typeface still shows.`,
  "A pseudo-element has no measurable box: its content, size, inset, ground, border and radius " +
    "are compared, its painted position is not.",
  "Outside a card — the header, the period picker, the insights bar, the board's own padding, " +
    "the page ground, the ORB and the toast layer — nothing is compared. That is the next gap.",
  `One viewport (${cfg.viewport.width}px) and the resting state. Hover, focus, empty, error and ` +
    "rest mode are measured by states.mjs; the phone shell is measured by neither.",
);

const byVerdict = {};
for (const f of report.findings) byVerdict[f.verdict] = (byVerdict[f.verdict] ?? 0) + 1;
report.verdicts = byVerdict;
report.open = report.findings.filter((f) => f.verdict === "OPEN");

const out = process.argv[2] ?? "harness-out/audit.json";
writeFileSync(out, JSON.stringify(report, null, 1));

/**
 * WHEN THIS WAS MEASURED, and when the two sides were made — because this audit is TIME-SENSITIVE
 * and nothing said so.
 *
 * The ijkpunt is a still: her board stands on one day and never moves. Our app knows what day it
 * is. So a card whose state depends on the clock drifts away from her drawing while nobody
 * touches either — and the loudest band read 82 one day and 97 the next with no code between
 * them. Fifteen of those were Valutarisico dimming its euro figure because the oldest exchange
 * rate in the fixture had passed twenty-four hours. Nobody caused it and nobody could see it.
 *
 * Printing the three dates is the smallest thing that stops a number from this report being read
 * as a fixed measure. Pinning the clock was considered and rejected: every candidate date makes
 * some part of the fixture look fresher than it is, and choosing one would be choosing which
 * distortion to keep.
 */
const CLOCK = {
  gemeten: new Date().toISOString().slice(0, 16).replace("T", " "),
  ijkpunt: "haar bord staat stil — VANDAAG = 25 juli 2026 in haar eigen fixture",
};
console.log(`gemeten op: ${CLOCK.gemeten}`);
console.log(`ijkpunt:    ${CLOCK.ijkpunt}`);
console.log(
  "            een kaart waarvan de stand van de klok afhangt drijft weg van een stilstaand\n" +
    "            bord zonder dat iemand iets aanraakt — zie de klokgevoelige telling hieronder",
);
console.log(`scope: ${JSON.stringify(report.scope)}`);
/**
 * The pairing rate, spelled out rather than left to be computed from the scope line.
 *
 * It is a rate of PAINTING elements, and that distinction is the whole point: React nests deeper
 * than her prototype, so hundreds of our boxes are wrappers that draw nothing. Counting those as
 * "unpaired" made the denominator meaningless and the rate look worse than the comparison is.
 * Counting them as paired would be the opposite lie. They are dropped and declared.
 */
/**
 * THE ONE SURFACE THIS PROBE CANNOT REACH ELEMENT BY ELEMENT, said out loud on every run.
 *
 * Transacties is a real <table> here and a CSS grid of <div>s in her prototype — a recorded
 * deliberate deviation, because a table of rows and columns should be a table for a screen reader
 * and for keyboard navigation. The consequence for this comparison is absolute: a <tr> with seven
 * <td>s and a grid row with seven <div>s draw one picture out of differently nested boxes, so the
 * cells have no counterpart at any nesting level. No cost function fixes that.
 *
 * The card is compared, and the rows are compared. THE CELLS ARE NOT. Printing it here means a
 * green run can never be read as "the transaction cells match".
 */
console.log(
  "\ngrens: Transacties wordt vergeleken op KAARTNIVEAU en op zijn RIJEN, niet op zijn cellen —\n" +
    "  onze <table> tegen haar grid van <div>s is een vastgelegde afwijking, en cellen die anders\n" +
    "  genesteld zijn kunnen per constructie niet paren. Een schone run zegt hier niets over.",
);

for (const theme of ["light", "dark"]) {
  const sc = report.scope[theme];
  if (!sc) continue;
  const appPaint = sc.appElements - sc.unpaintedApp;
  const refPaint = sc.refElements - sc.unpaintedRef;
  console.log(
    `${theme}: gepaard ${sc.pairedElements} van ${appPaint} tekenende elementen van ons ` +
      `(${Math.round((sc.pairedElements / appPaint) * 100)}%) en van ${refPaint} van haar ` +
      `(${Math.round((sc.pairedElements / refPaint) * 100)}%) · ` +
      `${sc.unpaintedApp} van ons en ${sc.unpaintedRef} van haar tekenen niets en tellen niet mee`,
  );
}
console.log(`${report.findings.length} verschillen -> ${out}`);
/* THE NUMBER, AND WHAT IS STANDING BEHIND IT. A count of open findings with sleeping judgements
   behind it is a different number from a clean measurement, and the owner should not have to
   remember which one he is reading. It is printed on the same line as the count it qualifies. */
const asleep = silentRules().length;
console.log(
  `verdicts: ${JSON.stringify(byVerdict)}` +
    (asleep
      ? ` — LET OP: ${asleep} van ${RULE_COUNT} oordeelsregels vuurden niet, dus een deel van wat ` +
        `hieronder OPEN heet droeg eerder een oordeel`
      : ` — alle ${RULE_COUNT} oordeelsregels vuurden`),
);
/* WHICH JUDGEMENTS COULD NOT FIRE. A rule may be silent because the thing it judges is not on the
   board today — but silence has to be visible. Sixteen of these were dead for weeks: written
   against a probe that emitted seven named parts per card, still keyed on those names after the
   audit moved to element-wise pairing. Their findings were reported as unexplained, and the OPEN
   count going up read as honest measurement. */
const silent = silentRules();
if (silent.length) {
  console.log(
    `\n${silent.length} van ${RULE_COUNT} oordeelsregels vuurden NIET in deze run. Een regel mag ` +
      `stil zijn — het geoordeelde geval hoeft vandaag niet op het bord te staan — maar een regel ` +
      `die NOOIT meer kan vuren is een oordeel dat stilletjes is losgeraakt:`,
  );
  for (const r of silent)
    console.log(`  · regel ${String(r.rule).padStart(2)}  ${r.verdict.padEnd(7)} ${r.why}…`);
}

/**
 * Surfaces whose state is decided by the clock, with what decides it.
 *
 * A finding on one of these may be a real difference OR the app correctly reporting something
 * her still cannot show. The audit cannot tell them apart — but it can stop folding them silently
 * into one number, which is what made "82" read as a constant for three rounds.
 */
const CLOCK_SENSITIVE = {
  Valutarisico:
    "dims its euro figure and adds a stale-rate block once the OLDEST rate passes 24h " +
    "(STALE_AFTER_HOURS). The fixture's oldest is ISK, and it ages every day nobody re-syncs.",
};
for (const theme of ["light", "dark"]) {
  const loud = report.findings.filter(
    (f) => f.verdict === "OPEN" && f.band === "SPRINGT ERUIT" && f.theme === theme,
  );
  const clock = loud.filter((f) => CLOCK_SENSITIVE[f.surface]);
  console.log(
    `${theme}: ${loud.length} in de luidste band, waarvan ${clock.length} op een klokgevoelig ` +
      `oppervlak (${loud.length - clock.length} zonder)` +
      /* The band is the number the owner drives to zero, so it carries the caveat too. Nineteen
         sleeping rules means part of this count once carried a verdict — data, a deliberate
         deviation, a recorded limit — and is being counted again as an open difference. */
      (asleep ? ` · ${asleep} slapende oordelen` : ""),
  );
}
for (const [surface, why] of Object.entries(CLOCK_SENSITIVE)) {
  console.log(`  ${surface}: ${why}`);
}
console.log("");
console.log("OPEN, op zichtbaarheid — wat een lezer als eerste opvalt bovenaan:");
let band = null;
for (const f of report.open.slice(0, 50)) {
  if (f.band !== band) {
    band = f.band;
    console.log(`\n  ── ${band} ──`);
  }
  console.log(
    `  ${String(f.score).padStart(6)}  ${f.theme.padEnd(5)} ${f.surface.slice(0, 18).padEnd(20)} ` +
      `${f.key.padEnd(11)} ${String(f.ref).slice(0, 24).padEnd(26)} -> ${String(f.app).slice(0, 24).padEnd(26)}`,
  );
  console.log(
    `          zij: ${String(f.refIs ?? "—")
      .slice(0, 30)
      .padEnd(32)} @${String(f.refAt ?? "").padEnd(10)}` +
      `wij: ${f.part.slice(0, 30).padEnd(32)} @${f.at ?? ""}`,
  );
}
if (report.open.length > 50) console.log(`\n  … en ${report.open.length - 50} meer, in ${out}`);
