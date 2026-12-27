#!/usr/bin/env node
/**
 * R23's type ladder, on the desktop (#510).
 *
 * The ladder is `11.5 · 13 · 17 · 19 · 23 · 30 · 34 · 40`, and R28 adds two micro-label rungs that a
 * desktop surface may legitimately use: 9px in a drawer or popover (`.label-group`) and 10.5px in
 * a card head (`.label-micro`).
 *
 * ONE GATE KNEW THE LADDER AND IT READ ONE DIRECTORY. `check-phone-scale.mjs` is scoped to
 * `src/components/mobile`, so every desktop surface was on attentiveness alone — instance thirteen
 * of that. A page title shipped at 34px and `npm run design:check` ran 25/25 green, because 34 is
 * not on the ladder and nothing outside the phone was looking. The violation before it (a 32 that
 * became 30) was found by a person reading, not by anything measuring.
 *
 * MEASURED WHEN THIS WAS WRITTEN: 766 explicit `text-[Npx]` sites outside the phone shell, 672 on
 * the ladder, 94 off it in 16 distinct values. They are not a sprint to clear — they are the tree
 * as it stands — so they are carried in DEFERRED below and printed on every run. The list only
 * shrinks: an entry that no longer matches is a failure too, so a repair deletes its line rather
 * than leaving a stale exemption behind.
 *
 * TWO THINGS A NAIVE VERSION OF THIS GATE GETS WRONG, both paid for already:
 *
 *  · 9px and 10.5px are NOT violations here. The phone gate can treat 9 as foreign because it says
 *    so in its own header — 9 is the desktop floor and has no place on the phone. A desktop gate
 *    that copied that rule would report R28's own drawer labels as defects.
 *
 *  · A DEFERRED LIST MUST NOT BE KEYED ON A LINE NUMBER. `check-micro-label.mjs` keys its allowlist
 *    on `file:line`, and that broke twice in one week: adding 42 lines above a deferred site made
 *    the gate report it as a stale entry AND a fresh violation in the same run. The key here is the
 *    file, the value, and the class string the value sits in — none of which an edit elsewhere in
 *    the file can move. `check-type-ladder.test.mjs` inserts 42 lines above a site and requires the
 *    same answer.
 *
 * WHAT IT DOES NOT SEE, so a green run is not read as more than it is: a size arriving through a
 * shared class (the cascade is not visible to a scan), `fontSize="N"` on an SVG node (the phone
 * gate reads those; nothing on the desktop draws type that way today), and a size composed at
 * runtime from a variable. The sweep is over `.tsx`, where type is written as a class — and since
 * 13 September over `.ts` too, where the mailed route's stylesheet writes it as `font-size: Npx`
 * in a template literal: eleven sizes there had no gate (TOETS M6c, status readers rang1 row 81),
 * and that file is measured against the builder's ladder because it prints the same paper.
 *
 * Runs standalone: cd frontend && node scripts/check-type-ladder.mjs
 */
import { readdirSync, readFileSync, statSync } from "node:fs";
import { dirname, join, relative } from "node:path";
import { fileURLToPath } from "node:url";

const HERE = dirname(fileURLToPath(import.meta.url));
const ROOT = join(HERE, "..");
const SRC = join(ROOT, "src");
const PHONE = join("src", "components", "mobile");

/**
 * THE LADDER IS TEN RUNGS since 2026-09-09, and the two that arrived are one pair with one task.
 *
 * `34` is the page title and `19` is the one sentence under it — `PageHead`, on Help, Reports and
 * Budgets. The designer settled that on 4 September in `ANTWOORD-kop-40-of-34.md` and the ladder
 * was never updated for it, so for five days a page title was a recorded deviation rather than a
 * size. Her words: "dat is een gebrek in de ladder, niet vier plus twee afwijkingen in jullie code".
 *
 * WHY NOT THE THRIFTY WAY — eight rungs, the page title on 30 and its subhead on 17. Because 30 is
 * what every card ANSWER already uses: put a page title there and the word that tells the reader
 * nothing they did not know speaks in the same voice as the figure the screen is about.
 *
 * THE TEST FOR AN ELEVENTH, and it is hers: a rung is added for a TASK that fits nowhere, never to
 * separate two things that land on the same size — that is what weight is for. `12.5` against `13`
 * was the second kind and was refused; `34` with `19` is the first.
 *
 * `9` and `10.5` are R28's micro-label rungs and are not R23's; 10.5 serves both.
 *
 * `23` GAINED A TASK ON 10 SEPTEMBER 2026 AND KEPT ITS SIZE, which is the sport-test working the
 * way she wrote it. The task line on her `--fs-kpi: 23px` read "de vier peilingen en modaaltitels"
 * and now reads "de vier peilingen, modaal- en artikeltitels". A help ARTICLE title had no rung:
 * it is a heading under a page head that is already spent, which is precisely what a modal title
 * is — *"je was op Help, je opende een artikel, de paginakop bleef staan. Zelfde verhouding,
 * zelfde maat."* A rung is added for a task that fits nowhere; this one fitted.
 */
export const LADDER = new Set([9, 10.5, 11.5, 13, 17, 19, 23, 30, 34, 40]);

/**
 * WHERE AN OFF-LADDER SIZE GOES — `tokens.css`'s rounding table, which is rank 1 and has been
 * there from the start.
 *
 * THE GATE DID NOT READ IT, and that is what made this list look like ninety-two open decisions.
 * It could find a deviation and not resolve one, so every site was recorded as work owed when
 * eighty-two of them had an answer sitting three lines above the sizes they came from. The two
 * rows for `15.5` and `14.5` are the designer's own addition of 9 September, so that every value
 * this tree carries is in the table by its number rather than by a general "round to the nearest".
 */
export const ROUNDING = new Map([
  [12.5, 13],
  [13.5, 13],
  [14, 13],
  [14.5, 13],
  [11, 11.5],
  [12, 11.5],
  [10, 10.5],
  [15, 17],
  [15.5, 17],
  [16, 17],
  [18, 17],
  [20, 19],
  [21, 19],
  [22, 19],
  [26, 23],
  [36, 34],
]);

/** Where a value goes. Anything under 10 goes to 9; the rest is the table, by number. */
export const roundTo = (px) => (px < 10 ? 9 : (ROUNDING.get(px) ?? null));

/**
 * A SIGN IS NOT TYPE, and the test is the designer's: is the string in `messages/`?
 *
 * A type ladder is about read words. An arrow, a chevron, a tick, the wordmark: those are glyphs
 * from the typeface, and their size sets the drawing of a mark rather than the legibility of a
 * sentence. They sit in `font-size` because that is how a glyph is sized, not because they are
 * type. A sign is not translatable — that is exactly what separates it from a word.
 *
 * WHAT IT COSTS TO GET THIS WRONG, measured: without it the rounding table moves the WORDMARK from
 * 16px to 17px, on the one element the design system has held outside the ladder since 3 September.
 *
 * Statically this reads two things — `font-logo`, which is the wordmark's own face, and an element
 * whose whole body is a literal with no letter or digit in it. It cannot see a glyph arriving
 * through a variable, and it is not meant to: an unreadable case stays a deviation.
 */
function isSign(context) {
  if (/font-logo/.test(context)) return "wordmark";
  const body = context.match(/>\s*([^<>{}\n]{1,4})\s*</);
  if (!body || !body[1].trim()) return null;
  const glyph = body[1].trim();
  // A CURRENCY SYMBOL IS NOT A SIGN, and that is the designer's own correction of the same day.
  // The first cut of this rule read "a glyph is form"; she narrowed it within the hour: a sign
  // that stands ALONE is form, a sign that belongs to a word or a number shares that thing's
  // size. Her six examples — arrow, chevron, two step buttons, tick, wordmark — are each the
  // whole message. A `€` never is: it is read WITH the amount beside it. So it is type, and
  // `CURRENCY` below holds it to something stricter than the ladder.
  if (CURRENCY.test(glyph)) return null;
  if (!/[\p{L}\p{N}]/u.test(glyph.replace(/&\w+;/g, "x"))) return `glyph ${glyph}`;
  return null;
}

/** The symbols an amount is read with. Not a list of every currency — a list of what this app draws. */
const CURRENCY = /^(?:[€$£¥₿]|&(?:euro|dollar|pound|yen);)$/;

/**
 * A CURRENCY SYMBOL MAY NOT CARRY A FONT-SIZE, whatever the value — 13px included.
 *
 * This is stricter than the ladder on purpose and it is the designer's, 9 September: the symbol
 * belongs to the amount beside it and must INHERIT that amount's size. Give it one of its own and
 * the two can drift apart at the next edit — and that, not a half pixel, is the defect. Rounding
 * such a site to a rung would have "fixed" it into exactly the state she is forbidding.
 *
 * Quieter is allowed (a muted colour); smaller is not.
 */
export function currencySizesIn(source, file) {
  const out = [];
  const lines = source.split("\n");
  lines.forEach((line, index) => {
    for (const match of line.matchAll(SIZE)) {
      const window = lines.slice(index, index + 3).join(" ");
      const body = window.match(/>\s*([^<>{}\n]{1,4})\s*</);
      if (!body || !CURRENCY.test(body[1].trim())) continue;
      out.push({ file, line: index + 1, px: Number(match[1]), glyph: body[1].trim() });
    }
  });
  return out;
}

/**
 * THE REGISTERED EXTENSION, and the reason belongs here rather than in a commit message.
 *
 * The report builder is being rebuilt to the designer's delivery of 30 August 2026, and her type
 * ladder is not ours. Hers has TWELVE rungs — `9 · 10.5 · 11.5 · 12.5 · 13 · 14.5 · 17 · 19 · 23 ·
 * 27 · 30 · 47` (`TOETS-bouwer.md` M6c) — where R23 has eight. Five of hers are foreign to us:
 * **12.5 · 14.5 · 19 · 27 · 47**, and they are not drift: her `afwijkingen.json` A15 registers the
 * twelve as a deliberate departure, and her chrome, her sheet and her inspector are all measured on
 * them. Building her screen against R23 would mean rounding every control on it to a neighbouring
 * rung, which answers a question she has already answered.
 *
 * SCOPED TO THE BUILDER SURFACE, and that is the whole of the licence. Everywhere else the eight
 * rungs stand exactly as they did — a 12.5 on a dashboard card is still a defect, and this file is
 * the only place that says otherwise for exactly one directory.
 *
 * WHAT THE EXTENSION DOES NOT COVER, deliberately: `10 · 11 · 12 · 13.5 · 14 · 15 · 18 · 20 · 22 ·
 * 29`. Those are the sizes her own M6c forbids outright, and the builder files that still carry
 * them are carried in DEFERRED below, where they read as work owed rather than as permission.
 *
 * THE 40 QUESTION IS ANSWERED, 9 September 2026. This file recorded that her A15 and her M6c
 * disagreed about whether 40 is one of her twelve, and kept 40 a rung until she said. She said:
 * "daar staat geen 40 — die is vervangen door 47 op het voorblad". So the builder ladder is spelled
 * out here rather than derived from ours: it REPLACES a rung as well as adding some, which
 * `[...LADDER, …]` cannot express. A builder surface has no `--fs-hero`, because a dashboard
 * answer does not exist on paper.
 *
 * AND IT SHRANK on the same day. With 19 a general rung, her own extension is three sizes plus the
 * replacement — 12.5 · 14.5 · 27, and 47 for 40. The four 19s outside this directory were never
 * drift: they are page subheads, and they are now simply correct.
 */
export const BUILDER_SURFACE = "src/components/reports/builder";
export const BUILDER_LADDER = new Set([9, 10.5, 11.5, 12.5, 13, 14.5, 17, 19, 23, 27, 30, 47]);

/** The mailed route's stylesheet: paper, so the builder's ladder (A15), like the canvas. */
export const PAPER_STYLESHEET = "src/lib/report-pdf-finish.ts";

/**
 * INSIGHTS HAS FOUR SIZES OF ITS OWN, registered like the builder's and scoped the same way.
 *
 * Her brief of 25 September 2026 (`PROMPT-bouwer-insights.md`) names them and gives none a rung:
 * the masthead sentence at 52 (§4), a finding's figure at 46 (§5), the masthead's three figures
 * at 32 (§4) and the net-worth figure at 34 (§9). Explicit sizes are hers to set, so rounding them
 * to a neighbouring rung would answer a question she has answered; everything else on the page
 * goes through `ROUNDING` like anywhere else, and the four go back to her as a reading. Unlike the
 * builder's this is a superset: nothing of the ten is replaced.
 *
 * 34 IS A RUNG ALREADY. What the net-worth figure needs is the page-title rule's leave, below, in
 * the one file that draws it.
 */
export const INSIGHTS_SURFACE = "src/components/insights";
export const INSIGHTS_LADDER = new Set([...LADDER, 32, 46, 52]);
export const INSIGHTS_NET_WORTH_FILE = `${INSIGHTS_SURFACE}/net-worth.tsx`;

/**
 * THE QUESTIONS PILL'S CARD HAS ONE: today's share at 52, her A2 of 5 October 2026 ("Groot: 69%,
 * Newsreader 52 px"). Registered like Insights' sizes and scoped tighter, to the one file that
 * draws it, so a 52 anywhere else in the dashboard is still refused.
 */
export const QUESTIONS_PILL_FILE = "src/components/dashboard/questions-pill.tsx";
const QUESTIONS_PILL_LADDER = new Set([...LADDER, 52]);

/** Which ladder a file is measured against. Two directories and one file answer differently. */
function ladderFor(file) {
  if (file.startsWith(BUILDER_SURFACE) || file === PAPER_STYLESHEET) return BUILDER_LADDER;
  if (file === QUESTIONS_PILL_FILE) return QUESTIONS_PILL_LADDER;
  return file.startsWith(`${INSIGHTS_SURFACE}/`) ? INSIGHTS_LADDER : LADDER;
}

const SIZE = /text-\[(\d+(?:\.\d+)?)px\]/g;
/** CSS in a template literal (`.ts`): `font-size: 19px` or `font-size: 8pt`, read in px. */
const CSS_SIZE = /font-size:\s*(\d+(?:\.\d+)?)(px|pt)/g;
/** M6c's one registered exception: the cover's wordmark is a mark, not a rung (16px Lora 600). */
const WORDMARK = /\.rpt-cover\s+\.bm-word/;

/** Sizes written as CSS in a `.ts` file, on the same ratchet as the class strings. */
function cssSitesIn(source, file) {
  const out = [];
  source.split("\n").forEach((line, index) => {
    for (const match of line.matchAll(CSS_SIZE)) {
      const raw = Number(match[1]);
      const px = match[2] === "pt" ? Math.round((raw * 96) / 72 / 0.01) * 0.01 : raw;
      if (ladderFor(file).has(px)) continue;
      if (px === 16 && WORDMARK.test(line)) continue;
      const cls = line.trim().slice(0, CLASS_KEY_LENGTH);
      out.push({ file, px, cls, line: index + 1, key: `${file}|${px}|${cls}` });
    }
  });
  return out;
}

/** The quoted string the match sits inside — the class string, not the line. */
function enclosingString(line, at) {
  for (const quote of ['"', "'", "`"]) {
    const marks = [];
    for (let i = 0; i < line.length; i++) if (line[i] === quote) marks.push(i);
    for (let i = 0; i + 1 < marks.length; i += 2) {
      if (marks[i] < at && at < marks[i + 1]) return line.slice(marks[i] + 1, marks[i + 1]);
    }
  }
  return line.trim();
}

/** How much of the class string the key carries. Long enough to identify, short enough to read. */
const CLASS_KEY_LENGTH = 72;

/**
 * Every off-ladder size in one file. PURE — takes the source, returns keys that carry no line
 * number, which is the property the test pins.
 */
export function sitesIn(source, file) {
  if (file.endsWith(".ts")) return cssSitesIn(source, file);
  const out = [];
  const lines = source.split("\n");
  lines.forEach((line, index) => {
    for (const match of line.matchAll(SIZE)) {
      const px = Number(match[1]);
      if (ladderFor(file).has(px)) continue;
      // A SIGN IS NOT TYPE. Read three lines, because the glyph a span holds is usually on the
      // line under the class string that sizes it.
      if (isSign(lines.slice(index, index + 3).join(" "))) continue;
      const cls = enclosingString(line, match.index ?? 0)
        .split(/\s+/)
        .join(" ")
        .slice(0, CLASS_KEY_LENGTH);
      out.push({ file, px, cls, line: index + 1, key: `${file}|${px}|${cls}` });
    }
  });
  return out;
}

/**
 * The eleven sites this tree still carries, keyed on file + value + class string.
 *
 * NOT AN ALLOWLIST — a ratchet. A new off-ladder size fails here; an entry that stops matching
 * fails here too, so a repair deletes its line. `count` is part of the assertion: two sites in one
 * file sharing a value and a class string are recorded as two, and removing one of them fails.
 *
 * IT HELD 82 UNTIL 9 SEPTEMBER 2026 and now holds eleven, and the difference is her delivery. Her
 * `tokens.css` arrived that evening carrying the rounding table in full — including the rows for
 * 15.5 and 14.5 this file had been guessing around — so every remaining value had a rung to go to,
 * and none of it was ours to decide. The 72 were rounded by applying `ROUNDING` to this list
 * itself: nothing was chosen by hand, and no site moved that the array had not already recorded.
 *
 * WHAT IS LEFT IS NOT A DESIGN QUESTION, with the one exception recorded on the first entry
 * below. TEN of the eleven sit behind the frontend-money guard, so the
 * commit guard refuses an index holding them whatever the change is; they reach main as a reviewed
 * patch through the maintainer, the way the Shield strokes and her part-two decisions did. Their
 * targets come from the same table: 12.5 and 13.5 to 13, 11 and 12 to 11.5, and the 9.5 to 9.
 *
 * ONE OF THOSE TEN CARRIES A SECOND REASON, and it outlives the patch. The 9.5px label row in the
 * money flow is the on-screen twin of the PRINTED one, and her paper drawing sets it there
 * deliberately: measured across her four report documents, 13 of the 17 sizes she uses sit off this
 * ladder and only 28% of occurrences are on it. Whether her paper carries a ladder of its own is a
 * real question and it is open with her — and her own `tokens.css` note is on that side of it,
 * "laat de sweep van 10 de 9's niet meepakken". So this one is written down rather than rounded,
 * and the patch that clears the other nine must not take it along.
 *
 * THE BUILDER SCREEN LEFT THIS LIST, and its absence is not a repair: her A15 gives
 * `reports/builder/` a twelve-rung ladder of its own (`BUILDER_LADDER` above), so its 12.5 · 14.5 ·
 * 27 · 47 sit ON a ladder rather than off one. The five sites this comment used to name went when
 * that ladder was registered.
 */
/**
 * NONE, since 10 September 2026 — and the list only ever shrinks, which is what makes an empty one
 * mean something.
 *
 * It held ninety-two sites when the gate could not read her rounding table, then two, then one. The
 * last was a 9.5px amount label in the money-flow column: owed work rather than an open question,
 * since her G3 rules every value between two rungs to the nearest and `roundTo(9.5)` is 9. What
 * stopped it was the money guard, so it travelled as an apply script the maintainer ran.
 *
 * An entry here is work owed, never permission. A repair deletes its line rather than leaving a
 * stale exemption behind, and a stale entry fails the run exactly like an unrecorded site does.
 */
export const DEFERRED = [];

function walk(dir, out = []) {
  for (const entry of readdirSync(dir)) {
    const full = join(dir, entry);
    if (statSync(full).isDirectory()) walk(full, out);
    else if (
      (entry.endsWith(".tsx") || (entry.endsWith(".ts") && !entry.endsWith(".d.ts"))) &&
      !entry.includes(".test.")
    )
      out.push(full);
  }
  return out;
}

function scanTree(root = SRC) {
  const found = [];
  for (const full of walk(root)) {
    const file = relative(ROOT, full);
    if (file.startsWith(PHONE)) continue;
    found.push(...sitesIn(readFileSync(full, "utf8"), file));
  }
  return found;
}

/**
 * 34 IS THE PAGE TITLE AND NOTHING ELSE — the enforceable half of her question-13 answer.
 *
 * "Toets de token, niet de maat": in her `tokens.css`, `--fs-paginakop` may appear only in
 * PageHead, so a 34 anywhere else is the wrong TOKEN even when the number is on the ladder. This
 * app writes sizes as Tailwind values and has no `--fs-*` tokens at all, so the token half is not
 * measurable here; the component half is, because 34 has exactly one task and that task lives in
 * exactly one file.
 *
 * IT MATTERS BECAUSE ADDING THE RUNG MADE A DEFECT LEGAL. Reports' hero net sat at 34 and was a
 * recorded deviation until 9 September, when the new rung silently made it correct — one screen
 * where the word "Reports" and the only figure the page is about spoke in the same voice. She
 * caught that, not the gate. This is the gate catching the next one.
 *
 * 19 IS DELIBERATELY NOT HELD THIS WAY. A rung's task is the reason it exists, not a monopoly:
 * her own accounts panel puts a account name on 19, and Help puts a list question there. Only 34
 * is single-purpose.
 */
export const PAGE_TITLE_PX = 34;
export const PAGE_TITLE_FILE = "src/components/ui/page-head.tsx";

export function pageTitleSizesIn(source, file) {
  // Her Insights brief (§9) gives 34 a second task, and it lives in one file.
  if (file === PAGE_TITLE_FILE || file === INSIGHTS_NET_WORTH_FILE || file.endsWith(".test.tsx"))
    return [];
  const out = [];
  source.split("\n").forEach((line, index) => {
    for (const match of line.matchAll(SIZE)) {
      if (Number(match[1]) === PAGE_TITLE_PX) out.push({ file, line: index + 1 });
    }
  });
  return out;
}

/** Every currency symbol carrying a size of its own — the stricter rule, over the same tree. */
function scanCurrency(root = SRC) {
  const found = [];
  for (const full of walk(root)) {
    const file = relative(ROOT, full);
    if (file.startsWith(PHONE)) continue;
    found.push(...currencySizesIn(readFileSync(full, "utf8"), file));
  }
  return found;
}

/** Every 34 outside the one file the page title lives in. */
function scanPageTitle(root = SRC) {
  const found = [];
  for (const full of walk(root)) {
    const file = relative(ROOT, full);
    if (file.startsWith(PHONE)) continue;
    found.push(...pageTitleSizesIn(readFileSync(full, "utf8"), file));
  }
  return found;
}

if (import.meta.url === `file://${process.argv[1]}`) {
  const found = scanTree();
  const deferred = new Map(DEFERRED.map((d) => [`${d.file}|${d.px}|${d.cls}`, d]));

  const counted = new Map();
  const fresh = [];
  for (const site of found) {
    if (!deferred.has(site.key)) {
      fresh.push(site);
      continue;
    }
    counted.set(site.key, (counted.get(site.key) ?? 0) + 1);
  }

  const stale = [];
  for (const [key, entry] of deferred) {
    const seen = counted.get(key) ?? 0;
    if (seen !== entry.count) stale.push({ entry, seen });
  }

  // PRINTED ON EVERY RUN, green included: a deferred site is a decision still owed, and a list
  // nobody sees is how a rule regrows behind a gate that says nothing.
  const byValue = new Map();
  for (const d of DEFERRED) byValue.set(d.px, (byValue.get(d.px) ?? 0) + d.count);
  console.log(
    `[type-ladder] R23 ladder ${[...LADDER].sort((a, b) => a - b).join(" · ")} (9 and 10.5 are R28's)`,
  );
  console.log(
    `[type-ladder] ${BUILDER_SURFACE}/ also allows ` +
      `${[...BUILDER_LADDER]
        .filter((px) => !LADDER.has(px))
        .sort((a, b) => a - b)
        .join(" · ")}` +
      " — her A15 twelve-rung ladder, registered and scoped to that directory.",
  );
  console.log(
    `[type-ladder] ${INSIGHTS_SURFACE}/ also allows ` +
      `${[...INSIGHTS_LADDER]
        .filter((px) => !LADDER.has(px))
        .sort((a, b) => a - b)
        .join(" · ")}` +
      ` — her Insights brief, scoped to that directory (34 also in ${INSIGHTS_NET_WORTH_FILE}).`,
  );
  console.log(
    `[type-ladder] ${QUESTIONS_PILL_FILE} also allows 52 — her A2 of 5 October 2026, that file only.`,
  );
  console.log(
    `[type-ladder] ${found.length} off-ladder site(s) outside the phone shell, in ${byValue.size} value(s):`,
  );
  for (const [px, n] of [...byValue].sort((a, b) => b[0] - a[0])) {
    console.log(`  ${String(px).padStart(6)}px  ×${n}`);
  }
  // EACH LINE NAMES WHERE IT GOES. The list used to say only that a size was off the ladder,
  // which reads as ninety-two open decisions when eighty-two of them have an answer in the
  // rounding table. A deviation with a destination is work; one without is a question.
  for (const d of DEFERRED) {
    const at = found.find((f) => f.key === `${d.file}|${d.px}|${d.cls}`);
    const goes = roundTo(d.px);
    const target = goes === null ? "no rounding rule — ask" : `-> ${goes}px`;
    console.log(`  DEFERRED  ${d.file}:${at?.line ?? "?"}  ${d.px}px ${target}  ${d.cls}`);
  }

  const currency = scanCurrency();
  if (currency.length) {
    console.error(
      `\n[type-ladder] ${currency.length} currency symbol(s) carrying a size of their own:`,
    );
    for (const c of currency) console.error(`  ${c.file}:${c.line}  ${c.px}px  ${c.glyph}`);
    console.error(
      "\nA currency symbol is read WITH the amount beside it, so it takes that amount's size by " +
        "inheriting it. Delete the size — do not round it to a rung, which would fix the value " +
        "and keep the defect. Quieter is allowed; smaller is not.",
    );
  }

  const titles = scanPageTitle();
  if (titles.length) {
    console.error(
      `\n[type-ladder] ${titles.length} use(s) of ${PAGE_TITLE_PX}px outside ${PAGE_TITLE_FILE}:`,
    );
    for (const t of titles) console.error(`  ${t.file}:${t.line}`);
    console.error(
      `\n${PAGE_TITLE_PX} is the page title and has one task. A figure that wants to be the ` +
        "screen's answer takes 40 — one per screen — and a card answer takes 30.",
    );
  }

  if (fresh.length) {
    console.error(`\n[type-ladder] ${fresh.length} size(s) not on the ladder and not deferred:`);
    for (const f of fresh) console.error(`  ${f.file}:${f.line}  ${f.px}px  ${f.cls}`);
    console.error(
      `\nUse a rung (${[...LADDER].sort((a, b) => a - b).join(" · ")}), and the rounding table ` +
        "above says which one. A DEFERRED line is for a size that must survive with a reason, " +
        "not for one that simply has not moved yet.",
    );
  }
  if (stale.length) {
    console.error(`\n[type-ladder] ${stale.length} deferred entry/entries no longer match:`);
    for (const { entry, seen } of stale) {
      console.error(`  ${entry.file}  ${entry.px}px  recorded ${entry.count}×, found ${seen}×`);
      console.error(`    ${entry.cls}`);
    }
    console.error("\nA repaired site deletes its line here; the list only shrinks.");
  }
  if (fresh.length || stale.length || currency.length || titles.length) process.exit(1);
  console.log(
    `[type-ladder] OK — every off-ladder size is one of the ${DEFERRED.length} recorded.`,
  );
}
