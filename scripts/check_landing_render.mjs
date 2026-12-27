#!/usr/bin/env node
/**
 * check-landing-render — the landing's pages, rendered in Node from the source, keep what the
 * designer's acceptance says of them.
 *
 * WHY THIS EXISTS. The landing has no test runner, and two of her acceptances are about what the
 * page RENDERS rather than about a string in `landing/src/copy.ts`:
 *  - #1822, the stories: "remove one story above Open source, and every side below it flips
 *    while the alternation stays right". Open source sat on `reverse` by hand (`App.tsx`), so the
 *    alternation held only as long as nobody added or removed a story above it. Since the calmer
 *    page (the owner, 11 October 2026) there are five, Internal transfers first and Open source no
 *    longer among them; the proof is the same, for each story above the last.
 *  - #1822, the English text: nowhere the word euro, "categorisation", "Every dollar has a job" or a
 *    decimal comma. Amounts are made in code (`€${…}`), so a scan of copy.ts alone misses half.
 *  - #1797, the prices per currency: the monthly equivalent and the saving are derived from the
 *    two prices in one place (`landing/src/prices.ts`), and the saving is 30% in pounds, not 28%.
 *  - #1857, the currency follows the page (the owner, 30 September 2026, evening): English in
 *    dollars, Dutch and German in euros, never the browser language and never a stored choice.
 *    Rendered without a currency, as the prerender renders it, each page carries its own sign and
 *    no other. The heads' offers are in the page's currency.
 *  - #1877, the English page is American everywhere and £ or € changes only the prices (the owner,
 *    1 October 2026, replacing the rule of #1857 that the switch moves every amount): rendered in
 *    each currency of the English switch, the Cloud price column carries that one and every other
 *    amount — hero, story cards — stays in dollars; the board is the one dollar board whatever the
 *    currency, or the euro board until it is captured (`BOARD_STAND_IN`, held here to the images in
 *    `landing/public/screenshots/`); no English card names a Dutch shop or carries an IBAN, and
 *    they carry the designer's American shops and account labels; the Dutch cards keep their Dutch
 *    ones.
 *  - #1903, the German page is German the way the English page is American: its cards name German
 *    shops and services, no Dutch shop, and show only the two documented German example IBANs, each
 *    with valid check digits; every amount on them is in euros, and written the German way (#2074):
 *    the figure, a no-break space, then €, while the Dutch and English cards keep the sign in front.
 *  - #1882, her answer of 1 October 2026, part A, in all three languages: the comparison heading
 *    has no key left (A2); no label above the three questions (A3; since 11 October 2026 they stand
 *    under the board with no heading, and open on their first question); the
 *    Bank sync story names Enable Banking, SimpleFIN and the import, in that order (A4); nothing says
 *    Safe to spend sets budgets aside (A13); OFX in the import tile and right after MT940 in the
 *    story (A16). Whether the longer tile name wraps at 1024 is layout, and not read here.
 *  - #1888, the payment line follows the reader's route, the route the reader's country (the
 *    owner's decision in #1802): in the EU through Stripe (his decision of 25 October 2026 put it
 *    in place of Mollie), outside it by card, in any currency; with no country known, the page's
 *    language, as for the currency, whatever currency is chosen.
 *    And no *tick* in the English: a box gets a checkmark (#1841) — read in the copy as well, since
 *    a tile's description is rendered only while its name is chosen.
 *  - #1859, the legal text (English on every locale, unpublished): the English words above, and
 *    every amount one of the price column's own figures, written with a point.
 *  - #1898, the worldwide version (the owner, 1 October 2026), in all three languages: no sentence
 *    ties the bank sync to Europe without naming the other route (the figures that stood under the
 *    Bank sync story, counted from `backend/app/core/region.py`, left the page with it on
 *    11 October 2026); the
 *    bank sync tile and the bank line under the prices name Enable Banking and SimpleFIN; the import
 *    tile names OFX and QFX, and no page names a bank whose PDF `bank_importers.py` reads (the owner,
 *    2 October 2026: the landing says what holds everywhere); the net worth tile says the
 *    chart is in the base currency (#1851); and while `receipt_parser.py` reads a date day first
 *    only, the receipt tile does not promise the date.
 *  - #1897, Reports is Insights (the owner, 1 October 2026): the story about the year carries the
 *    app's own name for the section (`header.insights` in the app's en/nl/de message files) and
 *    says the years side by side, what stood out and the report for the accountant; no label on
 *    the home or founding page, and no string in the copy, is Reports, Rapporten or Berichte.
 *    And the owner's evening word of the same day: a new drawing, and the report named briefly,
 *    never as the main thing. The story's card is the app's finding 01 in the app's own words
 *    (`insightsPage.findings`, `categoryNames`), its amounts derived from the months it holds
 *    (`STOOD_OUT`) by the server's rules; the card names no report, the head does not either, and
 *    in the text the report is one short closing sentence. That those months are the demo's own is
 *    `backend/tests/test_landing_insights_card.py`. Its drawing is what a finding in the app draws
 *    (#2063): one line of the shown month and the eleven before it in the app's 240 × 48 box, in
 *    equal steps and in the months' order, and one gold dot on the month; nothing dashed, nothing in
 *    the band's SOFT, no gold but the dot, and no words but the title, the month, the figure, the
 *    sentence and the note. The figure is in the app's serif.
 *  - #2076, the landing says what the app does (the owner, 5 October 2026: the text moves, not
 *    the app), in all three languages: the envelope card writes its targets in the board's own
 *    words (`budgets.target.*`) with the board's dash where there is none, and draws each bar as
 *    the board does, spent of what was in the envelope, full in the expense colour when over (its
 *    figures are `ENVELOPES`, so a bar written by hand is red); the subscriptions card lists the
 *    most expensive first, each line opening on the app's `subscriptions.dateNext`; Safe to spend
 *    sets the credit cards aside and no buffer, a question promises no reason, bulk actions name
 *    tags, and the payments still to come are this month's and promise no surprise.
 *  - #2118, a day and a month in the page's own order, in all three languages: the subscriptions
 *    card's next charges are written as Intl writes
 *    them in the page's language (German "9. Okt.", not "9 Okt"), as the app's `formatDate` does.
 *  - #2073, Balance Cloud is not open (the owner, 5 October 2026, until the launch), in all three
 *    languages: the Cloud price column carries the line that says so, across from the install
 *    caption and not hidden from a screen reader; the two sentences about the Cloud speak in the
 *    future; no head's structured data offers it; and nothing there calls it a pre-order.
 *  - #1899, the founding page after the worldwide launch, its head included, in all three
 *    languages: it takes no payment and names no amount (its checkout went in #2604, and the
 *    one-time amounts and the sponsorship with it, the owner's choice A): no money figure in any
 *    currency's sign or name on the page, in its copy, in its head or in the home page's founding
 *    strip, no sentence that asks for a sponsorship, a contribution or a donation, and no dead door —
 *    every link on the page leads to a published page of its language, an anchor that page renders,
 *    or a known outside address, and the section that took the amounts holds exactly the live demo
 *    and the install; no sentence ties the bank sync to Europe alone or names Enable Banking without
 *    SimpleFIN; Balance is not "an app for Europe"; nothing calls it a beta, since Balance launches
 *    as v1.0.0.
 *  - #2129, the designer's answer of 5 October 2026: the English cards name Xfinity where they named
 *    Comcast (A6a), and their dates are the en-US formatter's ("next Oct 9") while the Dutch and German ones keep the day first (A6b); the row Balance asks
 *    about names a person, no shop and no payment service, with no amount (A6c); the question tile
 *    says a click, never a tap, and a tag is the app's word, Schlagwörter in German and tags in
 *    Dutch (B2); the Insights card's sentence keeps no height and no width of its own (B1).
 *
 * HOW. Vite loads the TSX the way the build does (`ssrLoadModule`, no dist and no browser needed)
 * and React renders it to markup. Every check below reads that markup.
 *
 * WHAT IT DOES NOT COVER, said out loud:
 *  - Anything a browser decides at run time (the reader's language, a click on the switch, a
 *    reload, layout). That is `scripts/check_landing_currency.mjs`, over the built pages in Chromium.
 *  - The prerendered dist: this reads the source. The dist is held by the gates behind the build.
 *
 * Usage: node scripts/check_landing_render.mjs      (needs landing/node_modules)
 * Exit 1 on findings, 0 on pass.
 */
import { existsSync, mkdtempSync, readFileSync, rmSync } from "node:fs";
import { createRequire } from "node:module";
import { tmpdir } from "node:os";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";
import { namesTheOtherRoute } from "./landing_bank_routes.mjs";

const HERE = dirname(fileURLToPath(import.meta.url));
const ROOT = resolve(HERE, "..");
const LANDING = resolve(ROOT, "landing");
const require = createRequire(join(LANDING, "package.json"));
const React = require("react");
const { renderToStaticMarkup } = require("react-dom/server");
const { createServer } = await import(pathToFileURL(require.resolve("vite")).href);

const findings = [];
const fail = (check, what) => findings.push({ check, what });
/** Said in the pass line: which currencies still borrow the euro board. */
let standInsInForce = [];
/** Said in the pass line: how many readers the payment line was rendered for. */
let payReaders = 0;
const h = React.createElement;

/* ── reading rendered markup ─────────────────────────────────────────────────── */
const decode = (s) =>
  s.replace(/&lt;/g, "<").replace(/&gt;/g, ">").replace(/&quot;/g, '"')
    .replace(/&#x27;|&#39;|&apos;/g, "'").replace(/&nbsp;|&#160;/g, " ")
    .replace(/&#(\d+);/g, (_, n) => String.fromCodePoint(Number(n)))
    .replace(/&amp;/g, "&");

/** Every piece of text a reader can meet in `html`: text nodes, and the attributes a screen reader
 *  or a search engine reads (alt, aria-label, title, placeholder, content). */
function readerText(html) {
  let body = html;
  for (const re of [/<!--[\s\S]*?-->/g, /<(script|style|svg)\b[\s\S]*?<\/\1>/gi]) {
    let prev;
    do { prev = body; body = body.replace(re, " "); } while (body !== prev);
  }
  const out = body.split(/<[^>]+>/).map((s) => decode(s).replace(/\s+/g, " ").trim()).filter(Boolean);
  for (const m of html.matchAll(/\s(?:alt|aria-label|title|placeholder|content)="([^"]*)"/g)) out.push(decode(m[1]));
  return out;
}

/** Every string in a copy object: what the page can show, rendered or not (a tile's description
 *  is on the page only while its name is chosen). */
const strings = (v) => (typeof v === "string" ? [v] : v && typeof v === "object" ? Object.values(v).flatMap(strings) : []);

/** The feature rows of rendered markup, top to bottom: each row's badge and whether its text
 *  stands first (left) or its card does. */
function storyRows(html) {
  return html.split('class="feature-row').slice(1).map((row) => {
    const text = row.indexOf('class="feat-text"');
    const viz = row.indexOf('class="feat-viz"');
    const badge = /class="feat-text"><span[^>]*>([^<]*)<\/span>/.exec(row);
    return { badge: badge ? decode(badge[1]) : "?", textFirst: text >= 0 && (viz < 0 || text < viz) };
  });
}

/* ── the English words (#1822) ───────────────────────────────────────────────── */
/** What the English landing must never say, founding page included (the designer, 30 September
 *  2026). A decimal comma is a digit, a comma and one or two digits that end there: 7,99 — never
 *  the thousands in 2,700 or 1,842. */
const ENGLISH_NEVER = [
  { re: /\beuros?\b/i, why: "the English landing reads in the reader's currency; the word euro is not in it" },
  { re: /categoris/i, why: "American spelling: categorization, categorize" },
  { re: /every dollar has a job/i, why: "the slogan of another budgeting program; the envelope story is 'Know what each paycheck is for.'" },
  { re: /\d,\d{1,2}(?!\d)/, why: "a decimal comma; in English the separator is a point (€7.99)" },
  { re: /\b(?:un)?tick(?:s|ed|ing)?\b/i, why: "one English version since #1841 (#1888): a box gets a checkmark, and a row is selected — never ticked" },
];

function checkEnglish(label, texts) {
  for (const text of texts)
    for (const { re, why } of ENGLISH_NEVER) {
      const m = re.exec(text);
      if (m) fail("english", `${label}: "${m[0]}" in “${text.length > 140 ? `${text.slice(0, 140)}…` : text}” — ${why}`);
    }
}

/** The static head of an English page: its <title>, its meta and its JSON-LD. */
function headText(file) {
  const html = readFileSync(join(LANDING, file), "utf8");
  const head = html.slice(0, html.search(/<\/head>/i));
  const texts = readerText(head.replace(/<script type="application\/ld\+json">([\s\S]*?)<\/script>/g, (_, json) => `<p>${json}</p>`));
  return texts;
}

/* ── each page in its currency (#1857) ────────────────────────────────────────── */
const SIGNS = { EUR: "€", USD: "$", GBP: "£" };
/** The currency each page opens on: the page's language decides, nothing else. */
const PAGE_CURRENCY = { en: "USD", nl: "EUR", de: "EUR" };
const PAGE_HEAD = { en: "index.html", nl: "nl/index.html", de: "de/index.html" };
const SHOTS = join(LANDING, "public", "screenshots");

/** The switch names all three signs by design; everything else on the page is an amount. */
const withoutSwitch = (html) => html.replace(/<div role="radiogroup"[\s\S]*?<\/div>/g, " ");

/** Where each sign stands in `texts`, as the first places a reader meets it. */
function signsIn(texts) {
  const at = {};
  for (const text of texts)
    for (const m of text.matchAll(/[€$£]/g))
      (at[m[0]] ??= []).push(text.length > 90 ? `…${text.slice(Math.max(0, m.index - 30), m.index + 40)}…` : text);
  return at;
}

/** `label` shows `currency`, and no other currency's sign. */
function holdsCurrency(label, texts, currency) {
  const at = signsIn(texts);
  if (!at[SIGNS[currency]]) fail("currency", `${label}: no ${SIGNS[currency]} anywhere — its amounts are not in ${currency}`);
  for (const [sign, where] of Object.entries(at))
    if (sign !== SIGNS[currency])
      fail("currency", `${label}: ${sign} ${where.length}× on a ${currency} page, e.g. “${where[0]}”${where[1] ? ` and “${where[1]}”` : ""}`);
}

/** The board image under the hero, as rendered. */
const boardSrc = (html) => /class="board-shot"[\s\S]*?<img[^>]*\ssrc="([^"]+)"/.exec(html)?.[1] ?? null;
/** The English board of `currency`, if one has been captured (landing/scripts/capture-board.mjs). */
const hasOwnBoard = (currency) => existsSync(join(SHOTS, `board-en-${currency.toLowerCase()}.webp`));

/** Every `<div>` in `html` that opens with `marker` in its tag, whole: its tag, everything inside it
 *  and its closing tag. React's markup closes every div, so counting them finds the end. */
function divsWith(html, marker) {
  const out = [];
  for (let from = html.indexOf(marker); from >= 0; from = html.indexOf(marker, from + 1)) {
    const start = html.lastIndexOf("<div", from);
    const tags = /<div[\s>]|<\/div>/g;
    tags.lastIndex = start;
    let depth = 0;
    for (let m = tags.exec(html); m; m = tags.exec(html)) {
      depth += m[0] === "</div>" ? -1 : 1;
      if (depth === 0) {
        out.push(html.slice(start, tags.lastIndex));
        break;
      }
    }
  }
  return out;
}

/** THE PRICES, and only the prices (#1877): the Cloud half of the price split (the owner, 11 October
 *  2026) — its price beside the name, the line under it, its rows and the box with the month price —
 *  as rendered. `rest` is the page without them and without the switch. */
function splitPrices(html) {
  const cells = divsWith(html, 'class="ps-cloud"');
  const rest = cells.reduce((page, cell) => page.replace(cell, " "), html);
  return { prices: cells.join(" "), rest: withoutSwitch(rest) };
}

/* ── the examples in the stories (#1877) ──────────────────────────────────────── */
/** Shops and providers a Dutch statement names, and an English card must not (the designer, 1 October
 *  2026: Albert Heijn, Bol.com and Ziggo became Trader Joe's, Amazon and Comcast, and Comcast the name
 *  the American household books, Xfinity, on 5 October, #2129). Matched as words. */
const DUTCH_SHOPS = ["Albert Heijn", "Jumbo", "bol.com", "Ziggo", "Q-Park", "HelloFresh", "KPN", "Coolblue", "HEMA", "Kruidvat", "Eneco", "Vattenfall"];
/** The designer's American names (#1877, her comment of 1 October 2026), as the English cards carry
 *  them; Costco and CVS were offered too and are not needed. */
const AMERICAN_SHOPS = ["Trader Joe's", "Amazon", "Xfinity", "Target", "Shell", "Chipotle"];
/** Those still on a card since the transactions card left the page (the owner, 11 October 2026):
 *  Amazon and Target stood on it alone. */
const AMERICAN_SHOPS_SHOWN = AMERICAN_SHOPS.filter((s) => s !== "Amazon" && s !== "Target");
/** What an English card named before the household's own name (#2129, her A6a). */
const NOT_THE_HOUSEHOLDS = ["Comcast"];
/** Her account labels in place of an IBAN: *Checking ····4821* and *Savings ····7310*. */
const AMERICAN_ACCOUNTS = ["····4821", "····7310"];
/** An IBAN as a card prints one: two letters, two digits, then groups of four. */
const IBAN = /\b[A-Z]{2}\d{2}(?: ?[A-Z0-9]{4}){3,7}\b/;
/** Every IBAN in a text, whole: the groups of four and the shorter group a German or Dutch one ends on. */
const IBANS = /\b[A-Z]{2}\d{2}(?: ?[A-Z0-9]{4}){3,7}(?: ?[A-Z0-9]{1,3})?\b/g;
/** ISO 13616: the BBAN, then the country and the check digits, read as one number with A = 10 to
 *  Z = 35, leaves 1 when divided by 97. */
const ibanValid = (iban) =>
  BigInt(`${iban.slice(4)}${iban.slice(0, 4)}`.replace(/[A-Z]/g, (ch) => String(ch.charCodeAt(0) - 55))) % 97n === 1n;
/** The German cards' shops and services (#1903): the Dutch household's rows under German names. */
const GERMAN_SHOPS = ["REWE", "Amazon.de", "Otto", "Telekom", "Aral", "Vapiano"];
/** Those still on a card since the transactions card left the page: Amazon.de and Otto stood on it alone. */
const GERMAN_SHOPS_SHOWN = GERMAN_SHOPS.filter((s) => s !== "Amazon.de" && s !== "Otto");
/** The two documented German example IBANs the German transfer card shows, and no real account:
 *  the SWIFT IBAN Registry's example for Germany, and the German Wikipedia's IBAN article's. */
const GERMAN_EXAMPLE_IBANS = ["DE89370400440532013000", "DE68210501700012345678"];
const named = (texts, name) =>
  texts.some((t) => new RegExp(`(^|[^\\w])${name.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}([^\\w]|$)`, "i").test(t));
/** The words of the story cards — the picture beside each story's text, not the text. */
const cardTexts = (html) => divsWith(html, 'class="feat-viz"').flatMap(readerText);

/* ── run ─────────────────────────────────────────────────────────────────────── */
const cacheDir = mkdtempSync(join(tmpdir(), "landing-render-"));
const server = await createServer({
  root: LANDING,
  configFile: false,
  cacheDir,
  logLevel: "error",
  appType: "custom",
  optimizeDeps: { noDiscovery: true, include: [] },
  server: { middlewareMode: true, hmr: false, ws: false },
});
try {
  const { COPY } = await server.ssrLoadModule("/src/copy.ts");
  const app = await server.ssrLoadModule("/src/App.tsx");
  const { Founding } = await server.ssrLoadModule("/src/components/Founding.tsx");
  const theme = await server.ssrLoadModule("/src/theme.ts");
  const render = (el) => renderToStaticMarkup(el);

  /* The five stories (#1822; five since the calmer page, the owner, 11 October 2026). Every language
     shows the same five in the same order — Internal transfers, Envelopes, Subscriptions, Insights,
     Categorization (`sections` 1, 2, 3, 5 and 6 of copy.ts) — and the side a story takes follows its
     place in the row: text first on the first, then turn and turn about. */
  const STORY_SECTIONS = [1, 2, 3, 5, 6];
  for (const locale of ["en", "nl", "de"]) {
    const rows = storyRows(render(h(app.default, { locale })));
    if (rows.length !== STORY_SECTIONS.length) fail("stories", `${locale}: ${rows.length} stories on the page, not ${STORY_SECTIONS.length}`);
    const want = STORY_SECTIONS.map((i) => COPY[locale].sections[i].badge);
    if (rows.map((r) => r.badge).join(" | ") !== want.join(" | "))
      fail("stories", `${locale}: the stories are “${rows.map((r) => r.badge).join(", ")}”, not “${want.join(", ")}”`);
    rows.forEach((row, i) => {
      if (row.textFirst !== (i % 2 === 0))
        fail("stories", `${locale}: story ${i + 1} ("${row.badge}") has its text on the ${row.textFirst ? "left" : "right"}; the alternation puts it on the ${i % 2 === 0 ? "left" : "right"}`);
    });
  }
  /* Her proof, as she wrote it: take one story above the last away, and every story below it
     changes side while the row still alternates. Tried for each of the four in turn. */
  if (typeof app.Stories !== "function" || typeof app.storyList !== "function") {
    fail("stories", "App.tsx exports no `Stories` and `storyList`: the side of a story cannot follow its place in the row, so her proof has nothing to remove a story from");
  } else {
    const full = app.storyList(COPY.en, "en");
    const before = storyRows(render(h(app.Stories, { stories: full })));
    const last = full.length - 1;
    for (let k = 0; k < last; k++) {
      const after = storyRows(render(h(app.Stories, { stories: full.filter((_, j) => j !== k) })));
      after.forEach((row, i) => {
        if (row.textFirst !== (i % 2 === 0))
          fail("stories", `without story ${k + 1}: "${row.badge}" breaks the alternation`);
        const was = before[i < k ? i : i + 1];
        const flips = i >= k;
        if (row.textFirst !== (flips ? !was.textFirst : was.textFirst))
          fail("stories", `without story ${k + 1}: "${row.badge}" ${flips ? "kept its side although a story above it went" : "changed side although nothing above it moved"}`);
      });
    }
  }

  /* HER ANSWER OF 1 OCTOBER 2026, PART A (#1882), in all three languages. */
  const home = Object.fromEntries(["en", "nl", "de"].map((l) => [l, render(h(app.default, { locale: l }))]));
  // A2: there is no comparison on the page, so no key for its heading may wait in a message file.
  const messageFiles = [
    readFileSync(join(LANDING, "src", "copy.ts"), "utf8"),
    readFileSync(join(ROOT, "frontend", "src", "lib", "i18n", "messages", "en.json"), "utf8"),
  ];
  for (const locale of ["en", "nl", "de"])
    for (const [where, obj] of [["", COPY[locale]], ["nav.", COPY[locale].nav]])
      if ("compare" in obj) fail("a2", `${locale}: copy.ts still has a key ${where}compare — the comparison left the page, and its heading goes with it`);
  for (const heading of [/what you get,? and what it costs/i, /the alternatives\./i])
    if (messageFiles.some((text) => heading.test(text))) fail("a2", `the comparison heading ${heading} is still in a message file`);
  for (const locale of ["en", "nl", "de"]) {
    // A3: no label above the three questions. Since 11 October 2026 (the owner) they stand under the
    // board with no heading of their own either: the block opens on its first question, and each of
    // the three is a heading.
    if ("badge" in COPY[locale].questions) fail("a3", `${locale}: questions.badge is still in copy.ts`);
    const questions = divsWith(home[locale], 'id="questions"')[0] ?? "";
    const first = COPY[locale].questions.items[0];
    const opening = /^<div[^>]*>(<div[^>]*>)/.exec(questions);
    const firstItem = opening ? divsWith(questions.slice(opening[0].length - opening[1].length), "<div")[0] : "";
    if (!firstItem || !readerText(firstItem).includes(first.q))
      fail("a3", `${locale}: the three questions do not open on their first question, “${first.q}” — “${questions.slice(0, 160)}”`);
    const heads = [...questions.matchAll(/<h3[^>]*>([^<]*)<\/h3>/g)].map((m) => decode(m[1]));
    if (heads.join(" | ") !== COPY[locale].questions.items.map((it) => it.q).join(" | "))
      fail("a3", `${locale}: the three questions are not three headings, in order — ${JSON.stringify(heads)}`);
    // A4: the Bank sync story names both routes and the import, in that order; its head stays.
    const bank = COPY[locale].sections[0];
    const order = [/Enable Banking/, /SimpleFIN/, /\b(import|importeer|importier)/i].map((re) => bank.body.search(re));
    if (order.some((i) => i < 0) || !(order[0] < order[1] && order[1] < order[2]))
      fail("a4", `${locale}: the Bank sync story does not name Enable Banking, SimpleFIN and the import in that order — “${bank.body.slice(0, 160)}…”`);
    // A16: OFX in the tile and in the story's list, right after MT940. The tile's name lost "PDF" on 2 October
    // 2026 (the owner: the landing says what holds everywhere, and the import reads the PDF of two Dutch
    // banks only); the designer has been told.
    if (!/MT940-?, OFX\b/.test(bank.body)) fail("a16", `${locale}: the Bank sync story does not list OFX right after MT940`);
    const tile = COPY[locale].tiles[1].name;
    const wantTile = { en: "CAMT.053, MT940, OFX & CSV import", nl: "CAMT.053-, MT940-, OFX- & CSV-import", de: "CAMT.053-, MT940-, OFX- & CSV-Import" }[locale];
    if (tile !== wantTile) fail("a16", `${locale}: the import tile is “${tile}”, not “${wantTile}”`);
    // A13: Safe to spend sets no budgets aside — nowhere on the page, the rest of the sentence stays.
    // The copy is read too: a tile's description is on the page only while its name is chosen.
    for (const text of new Set([...readerText(home[locale]), ...strings(COPY[locale])]))
      for (const re of [/\b(budgets?|begrotingen?)\b[^.!?]{0,80}(set aside|apart|opzij|beiseite)/i, /(set aside|apart|opzij|beiseite)[^.!?]{0,80}\b(budgets?|begrotingen?)\b/i])
        if (re.test(text)) fail("a13", `${locale}: “${text}” says budgets are set aside`);
  }
  if (!COPY.en.sections[0].body.startsWith("Connect your bank through Enable Banking in Europe and the UK, or SimpleFIN in the US and Canada. Anywhere else, import your bank's statements."))
    fail("a4", "en: the Bank sync story does not open on her two sentences");
  if (`${COPY.en.sections[0].head} ${COPY.en.sections[0].italic}` !== "Never type in a transaction again.")
    fail("a4", "en: the Bank sync story's head changed; it stays “Never type in a transaction again.”");

  /* THE WORLDWIDE VERSION (the owner, 1 October 2026, #1898): the bank sync and every feature tile
     hold for a reader in Europe, the UK, the US and Canada, in all three languages. The figures that
     stood under the Bank sync story (counted from `backend/app/core/region.py`) left the page with
     that story on 11 October 2026. The banks whose PDF the import reads
     (`backend/app/services/bank_importers.py`) are named nowhere on the page. */
  const importers = readFileSync(join(ROOT, "backend", "app", "services", "bank_importers.py"), "utf8");
  const pdfReaders = [["AbnAmroTextParser", "ABN AMRO"], ["IcsCardTextParser", "ICS"]];
  for (const m of importers.matchAll(/^class (\w+TextParser)\b/gm))
    if (!pdfReaders.some(([cls]) => cls === m[1])) fail("worldwide", `bank_importers.py has a PDF reader ${m[1]} this gate does not know: add its bank here, so the page keeps it unnamed`);
  const receiptDatesDayFirst = !/date_order|DateOrder/.test(readFileSync(join(ROOT, "backend", "app", "services", "receipt_parser.py"), "utf8"));
  /* The other route counts by name or by the countries it reaches, listed with Europe
     (`landing_bank_routes.mjs`): the core tagline (#1858, the owner, 1 October 2026) names Europe,
     the UK, the US and Canada and no provider, and does not tie the bank sync to Europe alone. */
  const WORDS = {
    en: { sync: /\b(bank sync|sync|bank connection|Enable Banking|PSD2)\b/i, europe: /\b(Europe|European|EEA)\b/i, base: /base currency/i, date: /\bdates?\b/i },
    nl: { sync: /\b(banksync|sync|bankkoppeling|Enable Banking|PSD2)/i, europe: /\b(Europa|Europese|EER)\b/i, base: /basisvaluta/i, date: /\bdatum/i },
    de: { sync: /(Bankabgleich|Abgleich|Bankverbindung|Bank-Anbindung|Enable Banking|PSD2)/i, europe: /(Europa|europäisch|EWR)/i, base: /Basiswährung/i, date: /\bDatum/i },
  };
  for (const locale of ["en", "nl", "de"]) {
    const t = COPY[locale];
    const w = WORDS[locale];
    const { founding: _founding, ...page } = t;
    // No sentence ties the bank sync to Europe alone: one that names Europe names the other route too.
    for (const text of new Set([...readerText(home[locale]), ...strings(page)]))
      for (const sentence of text.split(/(?<=[.!?])\s+/))
        if (w.sync.test(sentence) && w.europe.test(sentence) && !namesTheOtherRoute(locale, sentence))
          fail("worldwide", `${locale}: “${sentence}” ties the bank sync to Europe and names no other route`);
    // The tiles: the bank sync tile names both routes, and is not named for the European law alone.
    if (!/Enable Banking/.test(t.tiles[0].body) || !/SimpleFIN/.test(t.tiles[0].body))
      fail("worldwide", `${locale}: the bank sync tile does not name Enable Banking and SimpleFIN — “${t.tiles[0].name}: ${t.tiles[0].body}”`);
    if (/PSD2/.test(t.tiles[0].name)) fail("worldwide", `${locale}: the bank sync tile is named for PSD2, a European law; SimpleFIN is not under it`);
    if (!/Enable Banking/.test(t.pricing.bankKey) || !/SimpleFIN/.test(t.pricing.bankKey))
      fail("worldwide", `${locale}: the bank line under the prices names one route — “${t.pricing.bankKey}”`);
    // The import tile names OFX and QFX, what banks outside Europe export. It names no single bank's PDF
    // statement, and neither does the page: the import reads the PDF of two Dutch banks only, and the
    // landing says what holds everywhere (the owner, 2 October 2026).
    if (!/OFX/.test(t.tiles[1].body) || !/QFX/.test(t.tiles[1].body)) fail("worldwide", `${locale}: the import tile does not name OFX and QFX`);
    for (const text of new Set([...readerText(home[locale]), ...strings(page)]))
      for (const [, bank] of pdfReaders)
        if (new RegExp(`\\b${bank}\\b`).test(text)) fail("worldwide", `${locale}: the page names ${bank}, a bank whose PDF the import reads — “${text.slice(0, 120)}”; the landing says what holds everywhere`);
    // Net worth sums in the installation's base currency (#1851), whatever it is.
    if (!w.base.test(t.tiles[11].body)) fail("worldwide", `${locale}: the net worth tile does not say the chart is in your base currency — “${t.tiles[11].body}”`);
    // A receipt's date is read day first only (receipt_parser.py), so an American receipt's is not.
    if (receiptDatesDayFirst && w.date.test(t.tiles[5].body))
      fail("worldwide", `${locale}: the receipt tile says the date is read, and receipt_parser.py reads dates day first only — an American receipt's is missed or misread`);
  }

  /* REPORTS IS INSIGHTS (the owner, 1 October 2026, #1897). The story about the year carries the
     name the app gives the section (`header.insights` in the app's message files), and no text on
     the landing names a section Reports, Rapporten or Berichte any more: a label that IS one of
     those words. "The report for your accountant" in a sentence is the report, and stays. The story
     says what Insights does now: the years side by side, what stood out (the app's own words), and
     the report for the accountant. */
  const appMessages = Object.fromEntries(["en", "nl", "de"].map((l) => [l, JSON.parse(readFileSync(join(ROOT, "frontend", "src", "lib", "i18n", "messages", `${l}.json`), "utf8"))]));
  const OLD_NAME = /^(reports|rapporten|berichte)$/i;
  const INSIGHTS_SAYS = {
    en: [/\byears?\b/i, /stood out/i, /accountant/i],
    nl: [/\bjaren?\b/i, /opviel/i, /boekhouder/i],
    de: [/\bJahre?\b/i, /aufgefallen/i, /Steuerberater/i],
  };
  for (const locale of ["en", "nl", "de"]) {
    const t = COPY[locale];
    const story = t.sections.find((s) => s.badge === appMessages[locale].header.insights);
    if (!story) fail("insights", `${locale}: no story carries the app's name for Insights, “${appMessages[locale].header.insights}” — the badges are ${t.sections.map((s) => s.badge).join(", ")}`);
    else
      for (const re of INSIGHTS_SAYS[locale])
        if (!re.test(`${story.head} ${story.italic} ${story.body}`)) fail("insights", `${locale}: the Insights story does not say ${re} — “${story.head} ${story.italic} ${story.body}”`);
    const founding = render(h(Founding, { locale, copy: t }));
    for (const text of new Set([...readerText(home[locale]), ...readerText(founding), ...strings(t)]))
      if (OLD_NAME.test(text.trim())) fail("insights", `${locale}: “${text.trim()}” names a section by the name Insights replaced`);
  }

  /* WHAT STOOD OUT, AND THE REPORT KEPT SMALL (the owner, 1 October 2026, evening, #1897): the
     Insights story gets a new drawing and better words, and the report may be named briefly but no
     longer as the main thing. Its card is the app's own finding 01 in the app's own words — the
     section title, the sentence and the note of `insightsPage.findings`, with the category's name
     from `categoryNames` — so a reader who opens the demo after the page meets the same sentence.
     Its amounts are the ones the server's rules give for the thirteen months the card holds
     (`STOOD_OUT`): the normal is the mean of the twelve before the month (`insights.normal_of`), the
     figure the month less that normal. Whether those months are the demo households' own is
     `backend/tests/test_landing_insights_card.py`, which seeds them; this reads what is rendered. The
     card names no report, no file type and no inbox; in the story the head does not name the report,
     and the body names it once, in its last sentence, in a few words. */
  const STOOD_OUT_INTL = { en: "en-US", nl: "nl-NL", de: "de-DE" };
  // German writes the sign after the figure (#2074); the space is plain here because `readerText` made it so.
  const wholeMoney = (locale, n) => {
    const figure = Math.round(n).toLocaleString(STOOD_OUT_INTL[locale]);
    return locale === "de" ? `${figure} €` : `${SIGNS[PAGE_CURRENCY[locale]]}${figure}`;
  };
  const fillMessage = (s, vars) => s.replace(/\{(\w+)\}/g, (_, k) => String(vars[k] ?? `{${k}}`));
  const REPORT_ON_CARD = /\b(?:PDF|XLSX)\b|report|rapport|bericht|inbox|postfach|accountant|boekhouder|steuerberater/i;
  const REPORT_IN_TEXT = /report|rapport|bericht/i;
  for (const locale of ["en", "nl", "de"]) {
    const msgs = appMessages[locale];
    const badge = msgs.header.insights;
    const story = COPY[locale].sections.find((s) => s.badge === badge);
    const row = divsWith(home[locale], 'class="feature-row').find((r) => readerText(r).includes(badge));
    const card = readerText(row ? (divsWith(row, 'class="feat-viz"')[0] ?? "") : "").join(" ");
    if (!story || !card) {
      fail("stood-out", `${locale}: no Insights story with a card found under the badge “${badge}”`);
      continue;
    }
    const f = msgs.insightsPage.findings;
    const want = [f.title];
    const months = app.STOOD_OUT?.[locale === "en" ? "us" : "nl"];
    if (!Array.isArray(months) || months.length !== 13)
      fail("stood-out", `${locale}: App.tsx exports no STOOD_OUT with thirteen months for this page — the twelve the normal is made of, then the month the card shows`);
    else {
      const before = months.slice(0, 12);
      const normal = before.reduce((a, b) => a + b, 0) / before.length;
      const diff = months[12] - normal;
      const name = msgs.categoryNames[locale === "en" ? "cat_shopping" : "cat_groceries"];
      want.push(`+${wholeMoney(locale, diff)}`, fillMessage(f.aboveTitle, { amount: wholeMoney(locale, diff), name }), fillMessage(f.normalSub, { amount: wholeMoney(locale, normal) }));
    }
    for (const w of want)
      if (!card.includes(w)) fail("stood-out", `${locale}: the Insights card does not say “${w}” (the app's words, the server's rules) — it says “${card.slice(0, 200)}”`);
    const onCard = REPORT_ON_CARD.exec(card);
    if (onCard) fail("stood-out", `${locale}: the Insights card names the report (“${onCard[0]}”); the report is the text's last sentence and nothing on the card`);
    if (REPORT_IN_TEXT.test(`${story.head} ${story.italic}`)) fail("stood-out", `${locale}: the Insights head names the report — “${story.head} ${story.italic}”`);
    const sentences = story.body.split(/(?<=[.!?])\s+/);
    const withReport = sentences.filter((s) => REPORT_IN_TEXT.test(s));
    if (withReport.length !== 1 || withReport[0] !== sentences.at(-1) || withReport[0].split(/\s+/).length > 8)
      fail("stood-out", `${locale}: the report is not one short closing sentence of the Insights story — “${withReport.join(" | ") || "(not named)"}”`);
    const spelled = /\b(?:PDF|XLSX)\b|inbox|postfach/i.exec(story.body);
    if (spelled) fail("stood-out", `${locale}: the Insights story spells out the report's files or delivery (“${spelled[0]}”); that is the report tile's job, not this story's`);
    /* THE CARD DRAWS WHAT A FINDING DRAWS (#2063), her sparkline of twelve months with a gold dot
       (Insights brief §5; `sparkLine` in frontend/src/components/insights/findings.tsx): one line of
       the shown month and the eleven before it in the app's 240 × 48 box, one gold dot on the month,
       and nothing else — no band, no dashed normal, no stem, no initials. */
    const cardHtml = divsWith(row, 'class="feat-viz"')[0];
    const lines = [...cardHtml.matchAll(/<(polyline|path)\b([^>]*)>/g)].map(([, tag, attrs]) => {
      const geometry = (tag === "polyline" ? /\spoints="([^"]*)"/ : /\sd="([^"]*)"/).exec(attrs)?.[1] ?? "";
      // A path counts only with straight segments (M and L), so its numbers are the points.
      const numbers = tag === "path" && /[^ML\d.,\se+-]/.test(geometry) ? [] : (geometry.match(/-?\d+(?:\.\d+)?(?:e[+-]?\d+)?/g) ?? []).map(Number);
      return Array.from({ length: Math.floor(numbers.length / 2) }, (_, i) => [numbers[2 * i], numbers[2 * i + 1]]);
    });
    const drawn = Array.isArray(months) ? months.slice(1) : [];
    const line = lines[0] ?? [];
    if (lines.length !== 1 || line.length !== 12 || drawn.length !== 12)
      fail("stood-out", `${locale}: the Insights card draws ${lines.length} line(s) of ${JSON.stringify(lines.map((l) => l.length))} point(s); a finding draws one line of twelve months`);
    else {
      const box = /<svg\b[^>]*\sviewBox="([^"]*)"/.exec(cardHtml)?.[1];
      if (box !== "0 0 240 48") fail("stood-out", `${locale}: the Insights card's line is drawn in the box “${box}”, not the app's 0 0 240 48`);
      if (line.some(([x], i) => Math.abs(x - (i * 240) / 11) > 0.01))
        fail("stood-out", `${locale}: the Insights card's twelve points do not run from x 0 to x 240 in equal steps — x ${JSON.stringify(line.map(([x]) => x))}`);
      for (let i = 0; i < 12; i++)
        for (let j = 0; j < 12; j++)
          if (drawn[i] > drawn[j] && !(line[i][1] < line[j][1]))
            fail("stood-out", `${locale}: the Insights card draws month ${i + 1} (${drawn[i]}) no higher than month ${j + 1} (${drawn[j]}); the line is not STOOD_OUT's last twelve`);
    }
    const gold = theme.GOLD.toLowerCase(), soft = theme.SOFT.toLowerCase();
    const circles = [...cardHtml.matchAll(/<circle\b([^>]*)>/g)].map(([, attrs]) => Object.fromEntries([...attrs.matchAll(/\s([\w-]+)="([^"]*)"/g)].map((m) => [m[1], m[2]])));
    const end = line.at(-1);
    if (circles.length !== 1 || circles[0].fill?.toLowerCase() !== gold || !end || Math.abs(Number(circles[0].cx) - end[0]) > 0.01 || Math.abs(Number(circles[0].cy) - end[1]) > 0.01)
      fail("stood-out", `${locale}: the Insights card has not one gold dot (${gold}) on its line's last point ${JSON.stringify(end ?? null)} — circles ${JSON.stringify(circles)}`);
    if (/dashed/i.test(cardHtml)) fail("stood-out", `${locale}: the Insights card draws a dashed line; a finding has no normal line and no guide`);
    if (cardHtml.toLowerCase().includes(soft)) fail("stood-out", `${locale}: the Insights card paints in SOFT (${soft}), the band a finding does not draw`);
    const golds = cardHtml.toLowerCase().split(gold).length - 1;
    if (golds !== (circles.some((c) => c.fill?.toLowerCase() === gold) ? 1 : 0))
      fail("stood-out", `${locale}: the Insights card paints ${golds} thing(s) in GOLD (${gold}); the dot alone is gold`);
    // The card's words, and no more: the title, the last whole month, the figure, the sentence, the note.
    const today = new Date();
    const head = new Intl.DateTimeFormat(STOOD_OUT_INTL[locale], { month: "long", year: "numeric" }).format(new Date(today.getFullYear(), today.getMonth() - 1, 1));
    const fiveWant = [want[0], head, ...want.slice(1)];
    const said = readerText(cardHtml);
    if (JSON.stringify(said) !== JSON.stringify(fiveWant))
      fail("stood-out", `${locale}: the Insights card says ${JSON.stringify(said)}, not exactly its title, month, figure, sentence and note ${JSON.stringify(fiveWant)}`);
    /* The sentence keeps no height of its own (#2129, the designer's B1): held to two lines, it left
       a blank line under the English one, and a blank line reads as a fault. The line under it
       follows at its fixed distance, so the card may stand a little lower in one language. */
    const sentenceStyle = [...cardHtml.matchAll(/<div style="([^"]*)">([^<]*)<\/div>/g)].find(([, , text]) => decode(text).replace(/\s+/g, " ").trim() === want[2])?.[1];
    if (sentenceStyle === undefined) fail("stood-out", `${locale}: the Insights card's sentence “${want[2]}” is not one block of its own`);
    else if (/min-height/.test(sentenceStyle)) fail("stood-out", `${locale}: the Insights card's sentence holds a height of its own — “${decode(sentenceStyle)}”`);
    // And it runs the card's full width (B1): at 380px the Dutch and German broke halfway across.
    else if (/max-width|(?:^|;)width/.test(sentenceStyle)) fail("stood-out", `${locale}: the Insights card's sentence is narrower than the card — “${decode(sentenceStyle)}”`);
    // The figure is set in the app's serif, as her findings set it, not in the loudest face among the cards.
    const figureStyle = /<div style="([^"]*)">\+[^<]*<\/div>/.exec(cardHtml)?.[1] ?? "";
    if (!/Newsreader/.test(figureStyle) || /Hanken/.test(figureStyle))
      fail("stood-out", `${locale}: the Insights card's figure is not set in the app's serif (Newsreader), as her findings set it — “${decode(figureStyle)}”`);
  }

  /* THE FOUNDING PAGE AFTER THE WORLDWIDE LAUNCH (#1899), in all three languages, its head included.
     What it may say without a decision: no sentence ties the bank sync to Europe alone, and one that
     names Enable Banking names SimpleFIN too; Balance is not "an app for Europe"; and nothing calls
     it a beta, since Balance launches as v1.0.0.
     NO AMOUNT, NO PLEDGE, NO DEAD DOOR (#2604, the owner's choice A of 27 October 2026). The founding
     checkout went, and with it the one-time amounts (#1282) and the sponsorship they asked for: a
     figure nobody can pay is a promise the page cannot keep. So no money figure stands in the
     founding copy, its head, the page as rendered or the home page's founding strip, whatever sign or
     currency name writes it; no sentence asks for a sponsorship, a contribution, a donation or an
     amount of the reader's own; and every link on the page leads somewhere that answers — a page of
     the landing that the build publishes, in the page's language, with an anchor that page renders,
     or one of the outside addresses the landing already links. The section that held the amounts
     holds exactly the install and, while `DEMO_LINKED` is on, the live demo. */
  const FOUNDING_HEAD = { en: "founding/index.html", nl: "founding/nl/index.html", de: "founding/de/index.html" };
  const FOR_EUROPE = { en: /\bfor Europe\b/i, nl: /\bvoor Europa\b/i, de: /\bfür Europa\b/i };
  /* The words a pledge is made of, in each language. "Steun" and "Unterstützung" stay: the page asks
     for backing, which today is trying Balance and running it, and those words carry no payment. */
  const PLEDGE = {
    en: /\b(?:sponsor\w*|pledg\w*|contribut\w*|donat\w*|one-time|your own amount|in the credits)/i,
    nl: /\b(?:sponsor\w*|bijdrage\w*|bijdragen|doneer\w*|donati\w*|eenmalig\w*|eigen bedrag|in de credits)/i,
    de: /\b(?:sponsor\w*|beitr[aä]g\w*|spende\w*|spenden|einmalig\w*|eigenen betrag|in den credits)/i,
  };
  /* EVERY MONEY FIGURE IN A SENTENCE: a sign, or a currency's code or name, before or after the
     number. A "(about $27)" or a "30 Euro" is a figure too. */
  const moneyIn = (text) =>
    [...text.matchAll(/([€$£]|\b(?:EUR|USD|GBP)\b)\s?(\d+(?:[.,]\d+)?)|(\d+(?:[.,]\d+)?)\s?([€$£]|\b(?:EUR|USD|GBP|euros?|dollars?|pounds?|pfund)\b)/gi)].map((m) => m[0]);
  const urls = await server.ssrLoadModule("/src/urls.ts");
  const config = await server.ssrLoadModule("/src/config.ts");
  const PUBLISHED = { home: true, founding: true, privacy: config.PRIVACY_ENABLED, terms: config.CLOUD_LEGAL_ENABLED, impressum: config.CLOUD_LEGAL_ENABLED };
  // The outside addresses the landing links: the repository and, while linked, the live demo of each language.
  const OUTSIDE = new Set([...(config.DEMO_LINKED ? Object.values(urls.DEMO_URLS) : []), "https://github.com/meetbalance-app/balance"]);
  const idsIn = (html) => new Set([...html.matchAll(/\sid="([^"]+)"/g)].map((m) => decode(m[1])));
  const hrefsIn = (html) => [...html.matchAll(/<a\b[^>]*>/g)].map((m) => m[0]).map((tag) => {
    const href = /\shref="([^"]*)"/.exec(tag);
    return href ? decode(href[1]) : null;
  });
  for (const locale of ["en", "nl", "de"]) {
    const t = COPY[locale];
    const w = WORDS[locale];
    const markup = render(h(Founding, { locale, copy: t }));
    const page = readerText(markup);
    const head = headText(FOUNDING_HEAD[locale]);
    const said = new Set([...page, ...head, ...strings(t.founding ?? {})]);
    // It takes no payment (#2604): no sentence promises a checkout, and none asks for money.
    for (const text of strings(t.founding ?? {}))
      if (/checkout|afreken/i.test(text)) fail("founding", `${locale}: “${text.slice(0, 120)}” promises a checkout the page does not have (#2604)`);
    for (const text of said) {
      for (const figure of moneyIn(text))
        fail("founding", `${locale}: “${text.slice(0, 120)}” names ${figure}; the founding page names no amount (#2604)`);
      const pledge = PLEDGE[locale].exec(text);
      if (pledge) fail("founding", `${locale}: “${text.slice(0, 120)}” asks for “${pledge[0]}”, a pledge nobody can make (#2604)`);
    }
    // The home page's founding strip: the way to the page, no amount beside it.
    const strip = /<div id="founding"[\s\S]*?(?=\sid="|<footer|$)/.exec(home[locale])?.[0];
    if (!strip) fail("founding", `${locale}: the home page has no founding strip (#founding)`);
    else for (const text of readerText(strip))
      for (const figure of moneyIn(text)) fail("founding", `${locale}: the home page's founding strip names ${figure} (#2604)`);
    // No dead door: every link on the page answers.
    // A page of any language counts: the language switcher links this page's own family in the other
    // two, and check_landing_links.mjs holds every other link to the reader's language.
    const pages = Object.entries(urls.PAGE_URLS).flatMap(([family, byLocale]) =>
      Object.entries(byLocale).map(([lang, url]) => ({ family, lang, url })));
    for (const href of hrefsIn(markup)) {
      if (!href || href === "#") { fail("founding", `${locale}: a link with no destination (href “${href ?? ""}”)`); continue; }
      if (/^[a-z][a-z0-9+.-]*:/i.test(href) || href.startsWith("//")) {
        if (!OUTSIDE.has(href)) fail("founding", `${locale}: a link to ${href}, which is no address the landing knows answers`);
        continue;
      }
      const [path, hash] = href.split("#");
      const target = path === "" ? { family: "founding", lang: locale } : pages.find((p) => p.url === path);
      if (!target) { fail("founding", `${locale}: a link to ${href}, which is no page of the landing`); continue; }
      if (!PUBLISHED[target.family]) fail("founding", `${locale}: a link to ${href}, a page the build does not publish`);
      const anchors = target.family === "home" ? idsIn(home[target.lang])
        : target.family === "founding" ? idsIn(render(h(Founding, { locale: target.lang, copy: COPY[target.lang] })))
        : new Set();
      if (hash !== undefined && !anchors.has(hash))
        fail("founding", `${locale}: a link to ${href}, and that page renders no #${hash}`);
    }
    if (/<(form|input|select|textarea)\b/i.test(markup)) fail("founding", `${locale}: the page carries a form control, and it takes nothing from the reader (#2604)`);
    // The section that held the amounts: exactly the install and, while linked, the live demo.
    const today = /<div class="fnd fnd-today"[\s\S]*?<\/section>/.exec(markup)?.[0];
    const doors = today ? hrefsIn(today) : [];
    const wantDoors = [...(config.DEMO_LINKED ? [urls.DEMO_URLS[locale]] : []), `${urls.HOME_URLS[locale]}#install`];
    if (!config.DEMO_LINKED && [...hrefsIn(home[locale]), ...hrefsIn(markup)].some((href) => href?.includes("demo.")))
      fail("founding", `${locale}: a page links the live demo while DEMO_LINKED is off`);
    if (JSON.stringify(doors) !== JSON.stringify(wantDoors))
      fail("founding", `${locale}: the section after the honesty pieces links ${JSON.stringify(doors)}, not ${JSON.stringify(wantDoors)}`);
    // The claims.
    for (const text of said) {
      for (const sentence of text.split(/(?<=[.!?])\s+/)) {
        if (w.sync.test(sentence) && w.europe.test(sentence) && !namesTheOtherRoute(locale, sentence))
          fail("founding", `${locale}: “${sentence}” ties the bank sync to Europe and names no other route`);
        if (/Enable Banking/.test(sentence) && !/SimpleFIN/.test(sentence))
          fail("founding", `${locale}: “${sentence}” names Enable Banking as the one bank route`);
        if (FOR_EUROPE[locale].test(sentence)) fail("founding", `${locale}: “${sentence}” calls Balance an app for Europe`);
        if (/\bbeta\b/i.test(sentence)) fail("founding", `${locale}: “${sentence}” calls the app a beta; Balance launches as v1.0.0`);
      }
    }
  }

  /* The prices per currency (#1797): the owner's round prices, never converted, and each figure
     under them DERIVED from them in one place — the monthly equivalent and the saving, which is 30%
     in pounds and 28% in euros and dollars. */
  let prices = null;
  try {
    prices = await server.ssrLoadModule("/src/prices.ts");
  } catch {
    fail("prices", "landing/src/prices.ts does not load: the prices per currency have no one place");
  }
  if (prices) {
    const want = {
      EUR: { year: "€69", perMonthYearly: "€5.75", month: "€7.99", saves: 28 },
      USD: { year: "$69", perMonthYearly: "$5.75", month: "$7.99", saves: 28 },
      GBP: { year: "£59", perMonthYearly: "£4.92", month: "£6.99", saves: 30 },
    };
    for (const [currency, w] of Object.entries(want)) {
      const got = prices.cloudPrices(currency);
      for (const [k, v] of Object.entries(w))
        if (got[k] !== v) fail("prices", `${currency} ${k}: ${JSON.stringify(got[k])}, not ${JSON.stringify(v)}`);
    }
  }

  /* THE CURRENCY FOLLOWS THE PAGE (#1857). The page's language picks it — English dollars, Dutch
     and German euros — and nothing else does: not the browser language, not a choice kept from an
     earlier visit. So the functions that read those are gone, and the one home of the currency
     keeps nothing: no storage, no cookie, no address. */
  if (prices) {
    if (typeof prices.currencyForPage !== "function")
      fail("currency", "landing/src/prices.ts exports no currencyForPage: nothing says which currency a page opens on");
    else
      for (const [locale, currency] of Object.entries(PAGE_CURRENCY))
        if (prices.currencyForPage(locale) !== currency)
          fail("currency", `the ${locale} page opens on ${prices.currencyForPage(locale)}, not ${currency}`);
    for (const gone of ["currencyForLanguage", "initialCurrency", "rememberCurrency"])
      if (gone in prices)
        fail("currency", `landing/src/prices.ts still exports ${gone}: the currency would follow the browser or a stored choice, and the owner took both out`);
  }
  const pricesSource = readFileSync(join(LANDING, "src", "prices.ts"), "utf8");
  for (const keeper of ["localStorage", "sessionStorage", "document.cookie", "URLSearchParams", "location."])
    if (pricesSource.includes(keeper))
      fail("currency", `landing/src/prices.ts reads or writes ${keeper}: a currency is never kept, so a reload starts on the page's own`);

  /* Each page as the prerender renders it — no currency handed in — carries its own sign and no
     other, and so does the English page in each currency of its switch: prices, the hero amount,
     every story card. The switch itself names all three and is left out. */
  for (const locale of ["en", "nl", "de"])
    holdsCurrency(`${locale} as prerendered`, readerText(withoutSwitch(render(h(app.default, { locale })))), PAGE_CURRENCY[locale]);
  /* £ AND € CHANGE ONLY THE PRICES (the owner, 1 October 2026, #1877, replacing the rule of #1857
     that the switch moves every amount): the Cloud column's price, the line under it and the box
     are in the currency chosen, and every other amount on the English page — the hero, the story
     cards — stays in dollars. */
  for (const currency of ["EUR", "USD", "GBP"]) {
    const { prices: priceHtml, rest } = splitPrices(render(h(app.default, { locale: "en", currency })));
    if (!priceHtml) fail("currency", `en with ${SIGNS[currency]} chosen: no Cloud price column found`);
    else holdsCurrency(`en with ${SIGNS[currency]} chosen, the prices`, readerText(priceHtml), currency);
    holdsCurrency(`en with ${SIGNS[currency]} chosen, everything but the prices`, readerText(rest), "USD");
  }

  /* THE ENGLISH PAGE IS AMERICAN EVERYWHERE, THE DUTCH AND GERMAN EUROPEAN (#1877). Her cards of
     1 October 2026: no Dutch shop and no IBAN on an English card, in any currency; her American
     names and account labels on it instead. Dutch and German keep their own examples. */
  for (const currency of ["EUR", "USD", "GBP"]) {
    const cards = cardTexts(render(h(app.default, { locale: "en", currency })));
    const label = `en with ${SIGNS[currency]} chosen`;
    if (!cards.length) fail("examples", `${label}: no story cards found`);
    for (const shop of DUTCH_SHOPS) if (named(cards, shop)) fail("examples", `${label}: an English card names ${shop}, a Dutch shop`);
    for (const text of cards) if (IBAN.test(text)) fail("examples", `${label}: an English card carries an IBAN — “${IBAN.exec(text)[0]}”`);
    for (const shop of AMERICAN_SHOPS_SHOWN) if (!named(cards, shop)) fail("examples", `${label}: no English card names ${shop} (the designer's card)`);
    for (const shop of NOT_THE_HOUSEHOLDS) if (named(cards, shop)) fail("examples", `${label}: an English card names ${shop}, where the household books Xfinity`);
    for (const account of AMERICAN_ACCOUNTS)
      if (!cards.some((t) => t.includes(account))) fail("examples", `${label}: no English card shows the account ${account}`);
  }
  for (const locale of ["nl", "de"]) {
    const cards = cardTexts(render(h(app.default, { locale })));
    // Amazon and Shell trade in Europe too; the other four are the American examples.
    for (const shop of AMERICAN_SHOPS.filter((s) => s !== "Amazon" && s !== "Shell"))
      if (named(cards, shop)) fail("examples", `${locale}: a card names ${shop}; the ${locale} page keeps its European examples`);
    for (const account of AMERICAN_ACCOUNTS)
      if (cards.some((t) => t.includes(account))) fail("examples", `${locale}: a card shows the American account ${account}`);
    if (locale === "nl" && (!named(cards, "Albert Heijn") || !cards.some((t) => IBAN.test(t))))
      fail("examples", `${locale}: the cards lost their Dutch examples (Albert Heijn, an IBAN)`);
  }

  /* THE ROW BALANCE ASKS ABOUT IS A PERSON (#2129, the designer's answer of 5 October 2026, A6c):
     a payment to a person is one Balance never knows, so its question there is believable, and a
     shop it files itself is not. On every page the row names no shop of its cards and no payment
     service such as Venmo or Tikkie, and keeps its shape: the name, "Balance asks you", the chip, no
     amount (A8 for Dutch and German, where it named Bol.com and Otto). Which person, and that the
     name reads as one, is test_landing_says_how_balance_files.py. */
  const PAYMENT_SERVICES = ["Venmo", "Zelle", "Cash App", "PayPal", "Tikkie"];
  const SHOPS_OF = { en: AMERICAN_SHOPS, nl: [...DUTCH_SHOPS, "Amazon.com"], de: [...GERMAN_SHOPS, ...DUTCH_SHOPS] };
  for (const locale of ["en", "nl", "de"]) {
    const c = COPY[locale].cards;
    const ml = readerText(divsWith(home[locale], 'class="feat-viz"').find((v) => readerText(v).includes(c.mlTitle)) ?? "");
    const at = ml.indexOf(c.mlAsks);
    const row = at > 0 ? ml.slice(at - 1) : [];
    if (row.length !== 3 || row[2] !== c.mlAsksChip)
      fail("asks", `${locale}: the row Balance asks about is not a name, “${c.mlAsks}” and the chip “${c.mlAsksChip}” — it is ${JSON.stringify(row)}`);
    const asked = row[0] ?? "";
    for (const name of [...SHOPS_OF[locale], ...PAYMENT_SERVICES])
      if (named([asked], name)) fail("asks", `${locale}: the row Balance asks about names ${name}, which is no person`);
    if (row.some((t) => /\d/.test(t))) fail("asks", `${locale}: the row Balance asks about carries a figure — ${JSON.stringify(row)}`);
  }

  /* THE GERMAN PAGE IS GERMAN (#1903, the owner, 1 October 2026, evening), as the English page is
     American: where the Dutch cards name Albert Heijn, bol.com, Ziggo and Dutch IBANs, the German
     ones name German shops and services and show German example IBANs, with the Dutch household's
     amounts in euros. No German card names a Dutch shop or shows another country's IBAN; every IBAN
     on one is a documented German example with valid check digits; every amount on one is in euros;
     and every row's letter is its own name's, where Gehalt sat beside an S and Girokonto beside a C.
     That the amounts are the bookings of the Dutch household's September is
     `backend/tests/test_landing_german_cards.py`, since no gate here can seed a household. */
  {
    const html = render(h(app.default, { locale: "de" }));
    const cards = cardTexts(html);
    const lettered = [...divsWith(html, 'class="feat-viz"').join("").matchAll(/border-radius:50%[^"]*">([^<]{1,2})<\/div><div style="flex:1[^"]*"><div[^>]*>([^<]+)<\/div>/g)]
      .map((m) => [m[1], decode(m[2]).trim()]);
    // Two transfer legs and five subscriptions (the transactions card's five left the page on
    // 11 October 2026): a rule that found fewer read nothing.
    if (lettered.length < 7) fail("german", `de: found ${lettered.length} lettered rows on the cards, where there are seven`);
    for (const [ch, name] of lettered)
      if (ch !== name[0]) fail("german", `de: the row “${name}” shows the letter ${ch}, not its own initial`);
    for (const shop of DUTCH_SHOPS) if (named(cards, shop)) fail("german", `de: a card names ${shop}, a Dutch shop`);
    for (const shop of GERMAN_SHOPS_SHOWN) if (!named(cards, shop)) fail("german", `de: no card names ${shop}, the German counterpart of a Dutch row`);
    const ibans = cards.flatMap((t) => [...t.matchAll(IBANS)].map((m) => m[0]));
    if (ibans.length < 2) fail("german", `de: the transfer card shows ${ibans.length} IBAN(s) where it has two accounts`);
    for (const iban of ibans) {
      const compact = iban.replace(/\s/g, "");
      if (!compact.startsWith("DE")) fail("german", `de: a card shows ${iban}, an IBAN that is not German`);
      else if (!ibanValid(compact)) fail("german", `de: a card shows ${iban}, whose check digits are wrong`);
      else if (!GERMAN_EXAMPLE_IBANS.includes(compact)) fail("german", `de: a card shows ${iban}, which is not one of the documented German examples (${GERMAN_EXAMPLE_IBANS.join(", ")})`);
    }
    holdsCurrency("de, the story cards", cards, "EUR");
  }

  /* THE SIDE OF THE SIGN IS THE READER'S (#2074): German writes the figure, a no-break space, then
     the euro ("−64,21 €"), as the German prices on the same page and the app's `formatEur` do;
     Dutch and English keep the sign in front, against the figure. Read in the raw markup, since
     `readerText` turns a no-break space into a plain one. */
  {
    const raw = (locale) => divsWith(home[locale], 'class="feat-viz"').join("");
    const de = raw("de");
    for (const amount of ["−296,57\u00a0€", "+296,57\u00a0€", "0,00\u00a0€", "65,40\u00a0€"])
      if (!de.includes(`>${amount}<`)) fail("sign-side", `de: no card writes “${amount.replace("\u00a0", "<U+00A0>")}” — the figure, a no-break space, then €`);
    const signFirst = /€[\s\u00a0]*\d/.exec(de);
    if (signFirst) fail("sign-side", `de: a card puts € before its figure — “${de.slice(Math.max(0, signFirst.index - 20), signFirst.index + 20)}”`);
    const plainSpace = /\d\x20€/.exec(de);
    if (plainSpace) fail("sign-side", `de: a card breaks a plain space between figure and € — “${de.slice(Math.max(0, plainSpace.index - 20), plainSpace.index + 20)}”`);
    const nl = raw("nl");
    for (const amount of ["−€500,00", "+€500,00"])
      if (!nl.includes(`>${amount}<`)) fail("sign-side", `nl: no card writes ${JSON.stringify(amount)}; the Dutch cards keep € in front, against the figure`);
    const signAfter = /\d[\s\u00a0]*€/.exec(nl);
    if (signAfter) fail("sign-side", `nl: a card puts € after its figure — “${nl.slice(Math.max(0, signAfter.index - 20), signAfter.index + 20)}”`);
    const en = raw("en");
    for (const amount of ["−$321.59", "+$321.59"])
      if (!en.includes(`>${amount}<`)) fail("sign-side", `en: no card writes ${JSON.stringify(amount)}; the English cards keep $ in front, against the figure`);
  }

  /* THE LANDING SAYS WHAT THE APP DOES (#2076; the owner, 5 October 2026: the text moves, not the
     app), in all three languages. The envelope card writes each target in the board's own words
     (`budgets.target.*`), a row without one as the board's dash, and draws each bar as the board
     does: what was spent of what was in the envelope, full and in the expense colour when the
     envelope is over. The subscriptions card lists the most expensive first, with the app's word for
     the next charge (`subscriptions.dateNext`). Four tiles promise no more than the app keeps: Safe
     to spend sets the credit cards aside and no buffer, a question gives no reason, bulk actions
     give tags too, and the payments still to come are this month's. */
  {
    const clay = theme.CLAY.toLowerCase();
    // An amount in the page's own number format: English groups with a comma, Dutch and German with a point.
    const amountOf = (locale, text) => {
      const digits = text.replace(/[^\d.,]/g, "");
      return Number(locale === "en" ? digits.replace(/,/g, "") : digits.replace(/\./g, "").replace(",", "."));
    };
    const vizWith = (locale, title) => divsWith(home[locale], 'class="feat-viz"').find((v) => readerText(v).includes(title)) ?? "";
    for (const locale of ["en", "nl", "de"]) {
      const c = COPY[locale].cards;
      const msgs = appMessages[locale];
      // (a) The cards' words are the app's own.
      for (const [key, want, source] of [
        ["targetMonthly", msgs.budgets.target.monthly, "budgets.target.monthly"],
        ["targetRefill", msgs.budgets.target.refill, "budgets.target.refill"],
        ["targetByDate", msgs.budgets.target.byDate, "budgets.target.byDate"],
        ["dateNext", msgs.subscriptions.dateNext, "subscriptions.dateNext"],
      ])
        if (c[key] !== want) fail("app-says", `${locale}: cards.${key} is ${JSON.stringify(c[key])}, not the app's ${source} ${JSON.stringify(want)}`);
      // (b) The envelope card: the three targets as the board writes them, the dash, the board's bars.
      const envelope = vizWith(locale, c.envelopeBoard);
      const said = readerText(envelope);
      const e = app.ENVELOPES?.[locale === "en" ? "us" : "eu"];
      if (!envelope || !e) {
        fail("app-says", `${locale}: no envelope card, or App.tsx exports no ENVELOPES for it`);
      } else {
        const december = new Intl.DateTimeFormat(STOOD_OUT_INTL[locale], { month: "short", year: "numeric" }).format(new Date(new Date().getFullYear(), 11, 1)).replace(/\.$/, "");
        for (const target of [
          fillMessage(msgs.budgets.target.monthly, { amount: wholeMoney(locale, e.housing) }),
          fillMessage(msgs.budgets.target.refill, { amount: wholeMoney(locale, e.groceriesTo) }),
          fillMessage(msgs.budgets.target.byDate, { amount: wholeMoney(locale, e.holidayBy), date: december }),
        ])
          if (!said.includes(target)) fail("app-says", `${locale}: the envelope card does not write the target “${target}” as the board does — it says ${JSON.stringify(said)}`);
        if (!said.includes("—")) fail("app-says", `${locale}: the envelope card's row without a target does not show the board's dash`);
        const bars = [...envelope.matchAll(/<div style="height:100%;width:([\d.]+)%;background:(#[0-9a-fA-F]{6})/g)].map((m) => ({ width: Number(m[1]), colour: m[2].toLowerCase() }));
        const board = e.spent.map((spent, i) => {
          const inIt = e.available[i] + spent;
          return { width: inIt > 0.005 ? Math.max(0, Math.min(100, (spent / inIt) * 100)) : 0, over: e.available[i] < -0.005 };
        });
        if (bars.length !== board.length || bars.some((b, i) => Math.abs(b.width - board[i].width) > 0.05 || (b.colour === clay) !== board[i].over))
          fail("app-says", `${locale}: the envelope card's bars ${JSON.stringify(bars)} are not the board's, what was spent of what was in the envelope and the expense colour when over — ${JSON.stringify(board)}`);
        if (!board.some((b) => b.over && b.width === 100) || !bars.some((b) => b.colour === clay && b.width === 100))
          fail("app-says", `${locale}: the envelope card's overspent row has no full bar in the expense colour`);
      }
      // (c) The subscriptions card: the most expensive first, each line opening on the app's word.
      const subs = readerText(vizWith(locale, c.subsTitle));
      const amounts = subs.filter((t) => /^[−+]?(?:[€$£] ?)?\d[\d.,]*(?: ?[€$£])?$/.test(t)).map((t) => amountOf(locale, t));
      if (amounts.length !== 5 || amounts.some((n, i) => i > 0 && n > amounts[i - 1]))
        fail("app-says", `${locale}: the subscriptions card's five amounts ${JSON.stringify(amounts)} are not the most expensive first`);
      const lines = subs.filter((t) => /\s\d{1,2}\.?\s\S+$|\s[A-Z][a-z]{2} \d{1,2}$/.test(t));
      if (lines.length !== 5 || lines.some((t) => !t.startsWith(`${msgs.subscriptions.dateNext} `)))
        fail("app-says", `${locale}: the subscriptions card's lines ${JSON.stringify(lines)} do not each open on the app's “${msgs.subscriptions.dateNext}”`);
      /* (h) THE DATES ARE THE READER'S (#2129, the designer's A6b): English through the en-US formatter
         as it gives them, "next Oct 9", never an abbreviation of our own; Dutch and German day first, through their own formatter as the app
         writes them (#2118), German with its dot, "9. Okt.". */
      const dayFirst = locale !== "en";
      const shape = dayFirst ? { line: /\s\d{1,2}\.? \S+$/ } : { line: /^next [A-Z][a-z]{2} \d{1,2}$/ };
      for (const line of lines) if (!shape.line.test(line)) fail("dates", `${locale}: the subscriptions line “${line}” is not ${shape.line}`);
      // (d)–(g) The four tiles, at the places TILE_GROUPS gives them.
      const tiles = COPY[locale].tiles;
      const tile = (i, name) => {
        if (!name.test(tiles[i]?.name ?? "")) fail("app-says", `${locale}: tile ${i} is “${tiles[i]?.name}”, not ${name}`);
        return tiles[i]?.body ?? "";
      };
      const safe = tile(16, /^(safe to spend|vrij te besteden|frei verfügbar)$/i);
      if (!/credit[- ]?card|creditcard|Kreditkarte/i.test(safe) || /buffer|puffer/i.test(safe))
        fail("app-says", `${locale}: Safe to spend does not say the credit cards are set aside, or names a buffer — “${safe}”`);
      const asks = tile(7, /^(asks instead of guessing|vraagt in plaats van te gokken|fragt statt zu raten)$/i);
      if (/reason|reden|begründung/i.test(asks)) fail("app-says", `${locale}: the question tile promises a reason, which the question card does not show — “${asks}”`);
      /* A click, not a tap (#2129, the designer's B2): the landing is read on a desktop. Her follow-up
         gives the click to confirming, in her words. */
      const CLICK = { en: "its proposal one click away.", nl: "het voorstel, met één klik te bevestigen.", de: "dem Vorschlag, mit einem Klick bestätigt." };
      if (!asks.endsWith(CLICK[locale]) || /\btap\b|\btik\b|Fingertipp/i.test(asks))
        fail("click", `${locale}: the question tile does not end on “${CLICK[locale]}”, or still says a tap — “${asks}”`);
      /* ONE WORD FOR A TAG, THE APP'S (#2129, the designer's B2): German Schlagwörter, as the German
         app's bulk bar, filter and chip say it, and Dutch tags; never Tags or labels beside them. */
      if (locale !== "en") {
        const details = tile(9, /^(rijke transactiedetails|umfangreiche umsatzdetails)$/i);
        const word = { nl: /\btags\b/, de: /\bSchlagwörter\b/ }[locale];
        const other = { nl: /\blabels?\b/i, de: /\bTags\b/ }[locale];
        if (!word.test(details)) fail("tags", `${locale}: the transaction details tile does not say ${word} — “${details}”`);
        for (const text of strings(COPY[locale])) if (other.test(text)) fail("tags", `${locale}: the landing says ${other} where the app says ${word} — “${text}”`);
      }
      const bulk = tile(10, /^(bulk actions|bulkacties|massenaktionen)$/i);
      if (!/\b(tags?|labels?|schlagw(ö|oe)rter)\b/i.test(bulk)) fail("app-says", `${locale}: the bulk tile does not say a selection gets tags too — “${bulk}”`);
      const upcoming = tile(21, /^(bills still to come|aankomende betalingen|anstehende zahlungen)$/i);
      if (!/this month|deze maand|diesen Monat/i.test(upcoming) || /surprise|verrassing|überraschung/i.test(upcoming))
        fail("app-says", `${locale}: the upcoming tile does not keep to this month, or promises no surprise — “${upcoming}”`);
    }
  }

  /* A DAY AND A MONTH IN THE PAGE'S OWN ORDER (#2118). The subscriptions card (and the spending
     pulse, until it left the page on 11 October 2026) wrote the day, a space and the month by hand in
     every language, so the German page read “9 Okt” where German, and the app's `formatDate`, write
     “9. Okt.”. Each date on the card is one Intl writes in the page's language for a day of the
     window it draws from. */
  {
    const vizWith = (locale, title) => divsWith(home[locale], 'class="feat-viz"').find((v) => readerText(v).includes(title)) ?? "";
    const today = new Date();
    const written = (locale, opts) => {
      const f = new Intl.DateTimeFormat(STOOD_OUT_INTL[locale], opts);
      return new Set(Array.from({ length: 180 }, (_, i) => f.format(new Date(today.getFullYear(), today.getMonth(), today.getDate() - 75 + i)).replace(/\s+/g, " ")));
    };
    for (const locale of ["en", "nl", "de"]) {
      const c = COPY[locale].cards;
      const dayMonth = written(locale, { day: "numeric", month: "short" });
      const example = [...dayMonth][75];
      const next = `${c.dateNext} `;
      const subs = readerText(vizWith(locale, c.subsTitle)).filter((t) => t.startsWith(next)).map((t) => t.slice(next.length));
      if (subs.length !== 5 || subs.some((d) => !dayMonth.has(d)))
        fail("dates", `${locale}: the subscriptions card's dates ${JSON.stringify(subs)} are not a day and a month as ${STOOD_OUT_INTL[locale]} writes them (“${example}”)`);
    }
  }

  /* THE BOARD IS THE PAGE'S, NOT THE SWITCH'S (#1877): one dollar board for the English page
     whatever the currency, `board-en-usd.webp` as capture-board.mjs names it. Until that image is
     captured the page borrows the euro board, and says so in one place, `BOARD_STAND_IN` (prices.ts):
     it may name the dollar board only, and only while there is no `board-en-usd.webp` in
     public/screenshots — so the day the real image lands this asks for the stand-in to go. */
  const standIn = prices?.BOARD_STAND_IN;
  standInsInForce = Object.keys(standIn ?? {}).map((c) => `${c} → ${standIn[c]}`);
  if (!standIn || typeof standIn !== "object") {
    fail("board", "landing/src/prices.ts exports no BOARD_STAND_IN: whether the English page borrows another board is said nowhere");
  } else {
    if (!hasOwnBoard("USD") && !standIn.USD)
      fail("board", "the English page has no dollar board (public/screenshots/board-en-usd.webp) and BOARD_STAND_IN names no stand-in for it");
    for (const [c, lender] of Object.entries(standIn)) {
      if (c !== "USD") fail("board", `BOARD_STAND_IN names ${c}: the English page has one board, the dollar board, whatever the switch shows`);
      else if (hasOwnBoard(c)) fail("board", `board-en-${c.toLowerCase()}.webp has landed: take ${c} out of BOARD_STAND_IN in landing/src/prices.ts`);
      else if (!hasOwnBoard(lender)) fail("board", `BOARD_STAND_IN lends ${c} the ${lender} board, and there is no board-en-${String(lender).toLowerCase()}.webp either`);
    }
  }
  /* And with every stand-in taken away for a moment, the board asks for the one name the capture
     writes for the English page, in each currency: a stand-in hides which file a currency would ask
     for, so this is the only place that can see the switch reach the board. */
  if (standIn && typeof standIn === "object") {
    const kept = { ...standIn };
    for (const c of Object.keys(standIn)) delete standIn[c];
    try {
      for (const currency of ["EUR", "USD", "GBP"]) {
        const got = boardSrc(render(h(app.default, { locale: "en", currency })));
        if (got !== "/screenshots/board-en-usd.webp")
          fail("board", `en with ${SIGNS[currency]} chosen and no stand-in: the board asks for ${got}, not /screenshots/board-en-usd.webp — the switch moves it`);
      }
    } finally {
      Object.assign(standIn, kept);
    }
  }
  const englishBoard = `/screenshots/board-en-${(standIn?.USD ?? "USD").toLowerCase()}.webp`;
  for (const [locale, currency] of [["en", "EUR"], ["en", "USD"], ["en", "GBP"], ["en", undefined], ["nl", undefined], ["de", undefined]]) {
    const got = boardSrc(render(h(app.default, { locale, currency })));
    const want = locale === "en" ? englishBoard : `/screenshots/board-${locale}.webp`;
    const label = `${locale}${currency ? ` with ${SIGNS[currency]} chosen` : " as prerendered"}`;
    if (got !== want) fail("board", `${label}: the board is ${got}, not ${want}`);
    else if (!existsSync(join(LANDING, "public", want))) fail("board", `${label}: ${want} is not in landing/public`);
  }

  /* THE PAYMENT LINE FOLLOWS THE ROUTE, AND THE ROUTE FOLLOWS THE COUNTRY (#1888; the owner's
     decision in #1802: the EU route in the EU, outside it always the card route, in euros too; the
     EU route pays through Stripe, which the owner's decision of 25 October 2026 put in place of
     Mollie). Until the country is known, the page's language decides, as it does the currency — and
     a currency chosen by hand changes nothing. Her lines, one per route; the Dutch and German card
     lines are ours. */
  const PAY = {
    en: { eu: "Payment by card, Apple Pay or Google Pay, through Stripe.", card: "Payment by card." },
    nl: { eu: "Betalen met een kaart, Apple Pay of Google Pay, via Stripe.", card: "Betalen met een kaart." },
    de: { eu: "Bezahlung per Karte, Apple Pay oder Google Pay, über Stripe.", card: "Bezahlung per Karte." },
  };
  /** The 27 member states, as ISO 3166-1 alpha-2: written out here a second time on purpose. */
  const EU = "AT BE BG CY CZ DE DK EE ES FI FR GR HR HU IE IT LT LU LV MT NL PL PT RO SE SI SK".split(" ");
  const payCases = [
    ...["EUR", "USD", "GBP"].map((currency) => ["en", currency, undefined, "card"]),
    ["nl", undefined, undefined, "eu"],
    ["de", undefined, undefined, "eu"],
    ...["US", "CA", "GB", "CH", "NO"].map((country) => ["en", "EUR", country, "card"]),
    ...["NL", "IE", "DE"].flatMap((country) => ["EUR", "USD", "GBP"].map((currency) => ["en", currency, country, "eu"])),
    ["nl", undefined, "US", "card"],
    ["nl", undefined, "BE", "eu"],
    ["de", undefined, "CH", "card"],
    ["de", undefined, "AT", "eu"],
  ];
  payReaders = payCases.length;
  for (const [locale, currency, country, route] of payCases) {
    const texts = readerText(render(h(app.default, { locale, currency, country })));
    const label = `${locale}${currency ? ` with ${SIGNS[currency]} chosen` : ""}, country ${country ?? "unknown"}`;
    if (!texts.some((t) => t.includes(PAY[locale][route]))) fail("payment", `${label}: no “${PAY[locale][route]}” at the prices`);
    const other = PAY[locale][route === "eu" ? "card" : "eu"];
    if (texts.some((t) => t.includes(other))) fail("payment", `${label}: “${other}” at the prices; this reader's route is ${route}`);
  }
  if (typeof prices?.paymentRoute !== "function") {
    fail("payment", "landing/src/prices.ts exports no paymentRoute: nothing says which route a reader pays through");
  } else {
    for (const locale of ["en", "nl", "de"]) {
      const byLanguage = prices.currencyForPage(locale) === "EUR" ? "eu" : "card";
      if (prices.paymentRoute(locale) !== byLanguage)
        fail("payment", `${locale}, country unknown: route ${prices.paymentRoute(locale)}; the language says ${byLanguage}, as it says ${prices.currencyForPage(locale)}`);
    }
    for (const country of EU) if (prices.paymentRoute("en", country) !== "eu") fail("payment", `${country} is in the EU and does not pay on the EU route`);
    for (const country of ["GB", "CH", "NO", "IS", "LI", "US", "CA", "AU"])
      if (prices.paymentRoute("nl", country) !== "card") fail("payment", `${country} is outside the EU and pays on the EU route`);
  }

  /* THE LEGAL TEXT NAMES THE CLOUD'S PRICE AS THE PRICE COLUMN DOES (#1859). It is English on every
     locale (legal.ts), so it writes an amount the English way, with a point, and every amount in it
     is one of the column's own figures (`cloudPrices`), so a price that changes cannot leave the
     terms behind. WHICH currency a legal page names is the owner's to decide; this holds what any
     answer must keep. The pages are unpublished (config.ts), so only the source can be read. */
  const { LEGAL_DRAFTS: LEGAL } = await server.ssrLoadModule("/src/legal.ts");
  const legalTexts = strings(LEGAL);
  checkEnglish("legal.ts", legalTexts);
  if (prices) {
    const column = new Set(["EUR", "USD", "GBP"].flatMap((c) => Object.values(prices.cloudPrices(c)).filter((v) => typeof v === "string")));
    for (const text of legalTexts)
      for (const m of text.matchAll(/[€$£]\s?\d(?:[\d.,]*\d)?/g))
        if (!column.has(m[0])) fail("legal", `legal.ts names ${m[0]}, which the price column does not show (${[...column].join(", ")})`);
  }

  /* The heads say what the page says: the offers of `/` in dollars, of /nl/ and /de/ in euros. An
     amount a head writes out is in that currency too; since #2073 the heads may name none, because
     the one they wrote was the Cloud's. */
  for (const [locale, file] of Object.entries(PAGE_HEAD)) {
    const html = readFileSync(join(LANDING, file), "utf8");
    const currencies = [...html.matchAll(/"priceCurrency":\s*"([A-Z]{3})"/g)].map((m) => m[1]);
    if (!currencies.length) fail("head", `${file}: no offer names its currency`);
    for (const c of currencies)
      if (c !== PAGE_CURRENCY[locale]) fail("head", `${file}: an offer in ${c}; the ${locale} page is in ${PAGE_CURRENCY[locale]}`);
    if (Object.keys(signsIn(headText(file))).length) holdsCurrency(`${file} head`, headText(file), PAGE_CURRENCY[locale]);
  }

  /* BALANCE CLOUD IS NOT OPEN, AND THE PAGE SAYS SO (#2073; the owner, 5 October 2026: the landing
     says it, until the launch). The Cloud column carries one line saying it is not open and has no
     date, on the line across from the install caption, where a screen reader reads it too; the two
     sentences that spoke of it in the present speak in the future; no head offers it to a search
     engine; and nothing calls it a pre-order, which the FAQ says a donation is not. At the launch
     all four go back, and this block with them. */
  const NOT_OPEN = {
    en: { line: /^Balance Cloud is not open yet\b/, date: /no date/, future: /\bwill\b/, present: /Balance Cloud gives|in the Cloud — the same Balance/ },
    nl: { line: /^Balance Cloud is nog niet open\b/, date: /een datum is er nog niet|geen datum/, future: /\b(zal|wordt)\b/, present: /Balance Cloud geeft|in de Cloud — dezelfde Balance/ },
    de: { line: /^Balance Cloud ist noch nicht (geöffnet|offen)\b/, date: /Datum gibt es noch nicht|kein Datum/, future: /\bwird\b/, present: /Balance Cloud gibt|in der Cloud — dasselbe Balance/ },
  };
  const PRE_ORDER = /pre-?order|vooraf te bestellen|voorbestel|vorbestell/i;
  for (const [locale, file] of Object.entries(PAGE_HEAD)) {
    const t = COPY[locale];
    const w = NOT_OPEN[locale];
    const line = t.pricing.cloudNotOpen ?? "";
    if (!w.line.test(line) || !w.date.test(line) || PRE_ORDER.test(line))
      fail("cloud-open", `${locale}: pricing.cloudNotOpen is “${line}”, not the line that says Balance Cloud is not open yet and has no date`);
    const { prices: cloudColumn } = splitPrices(home[locale]);
    // The price split sets an empty dot before the line, hidden from a screen reader; the line is not.
    const shown = line && new RegExp(`<p\\b(?![^>]*aria-hidden)[^>]*>(?:<span aria-hidden="true"[^>]*></span>)?${line.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}</p>`).test(cloudColumn.replace(/&#x27;/g, "'"));
    if (!shown) fail("cloud-open", `${locale}: the Cloud price column does not show “${line}” where a reader, and a screen reader, meets it`);
    for (const [key, text] of [["openSource.cloud", t.openSource.cloud], ["cta.sub", t.cta.sub]])
      if (!w.future.test(text) || w.present.test(text) || PRE_ORDER.test(text))
        fail("cloud-open", `${locale}: ${key} speaks of Balance Cloud in the present, or as a pre-order — “${text}”`);
    const ld = /<script type="application\/ld\+json">([\s\S]*?)<\/script>/.exec(readFileSync(join(LANDING, file), "utf8"))?.[1] ?? "";
    const offers = [];
    const walk = (v) => {
      if (!v || typeof v !== "object") return;
      if (v["@type"] === "Offer") offers.push(v);
      Object.values(v).forEach(walk);
    };
    try {
      walk(JSON.parse(ld));
    } catch {
      fail("cloud-open", `${file}: the structured data does not parse`);
    }
    for (const offer of offers)
      if (/cloud/i.test(`${offer.name} ${offer.description}`)) fail("cloud-open", `${file}: the structured data offers “${offer.name}” to search engines; Balance Cloud is not open`);
  }

  /* The English words (#1822), on both English pages and in their heads — in every currency. */
  for (const currency of ["EUR", "USD", "GBP"])
    checkEnglish(`home (en, ${currency})`, readerText(render(h(app.default, { locale: "en", currency }))));
  checkEnglish("founding (en)", readerText(render(h(Founding, { locale: "en", copy: COPY.en }))));
  checkEnglish("copy.ts (en)", strings(COPY.en));
  checkEnglish("index.html head", headText("index.html"));
  checkEnglish("founding/index.html head", headText("founding/index.html"));
} finally {
  await server.close();
  rmSync(cacheDir, { recursive: true, force: true });
}

/* THE GITHUB LINKS FOLLOW REPO_PUBLIC (launch audit L-addenda-github). While the repository is
   private its address answers 404, so the header's two links (wide and phone) and the footer's are
   drawn only when `REPO_PUBLIC` in config.ts is true. Both states are rendered, whatever the flag
   says today: a server whose config.ts is read with the flag set to each value. */
const REPO_HREF = "https://github.com/meetbalance-app/balance";
const REPO_FLAG = /export const REPO_PUBLIC: boolean = (?:true|false);/;
for (const value of [false, true]) {
  const flagDir = mkdtempSync(join(tmpdir(), "landing-render-repo-"));
  let flagSet = false;
  const flagServer = await createServer({
    root: LANDING,
    configFile: false,
    cacheDir: flagDir,
    logLevel: "error",
    appType: "custom",
    optimizeDeps: { noDiscovery: true, include: [] },
    server: { middlewareMode: true, hmr: false, ws: false },
    plugins: [{
      name: "repo-public",
      enforce: "pre",
      transform(code, id) {
        if (!id.endsWith("/src/config.ts")) return null;
        flagSet = REPO_FLAG.test(code);
        return code.replace(REPO_FLAG, `export const REPO_PUBLIC: boolean = ${value};`);
      },
    }],
  });
  try {
    const flagApp = await flagServer.ssrLoadModule("/src/App.tsx");
    const { COPY: flagCopy } = await flagServer.ssrLoadModule("/src/copy.ts");
    const { Founding: FlagFounding } = await flagServer.ssrLoadModule("/src/components/Founding.tsx");
    // The imprint names the repository only while it answers (#2874), published or not.
    const { LEGAL_DRAFTS: flagLegal } = await flagServer.ssrLoadModule("/src/legal.ts");
    const imprintNamesRepo = JSON.stringify(flagLegal.impressum).includes("github.com/meetbalance-app/balance");
    if (imprintNamesRepo !== value)
      fail("repo-link", `the imprint with REPO_PUBLIC=${value} ${imprintNamesRepo ? "names" : "does not name"} the repository`);
    if (!flagSet) fail("repo-link", "config.ts has no `export const REPO_PUBLIC: boolean = …;` line to set");
    for (const locale of ["en", "nl", "de"]) {
      for (const [name, el] of [
        ["home", h(flagApp.default, { locale })],
        ["founding", h(FlagFounding, { locale, copy: flagCopy[locale] })],
      ]) {
        const markup = renderToStaticMarkup(el);
        const links = [...markup.matchAll(/<a\b[^>]*\shref="([^"]*)"/g)].filter((m) => decode(m[1]).startsWith(REPO_HREF)).length;
        const want = value ? 3 : 0;
        if (links !== want)
          fail("repo-link", `${name} (${locale}) with REPO_PUBLIC=${value}: ${links} link(s) to the repository, not ${want}`);
      }
    }
  } finally {
    await flagServer.close();
    rmSync(flagDir, { recursive: true, force: true });
  }
}

if (findings.length) {
  console.error(`[landing-render] ${findings.length} finding(s):\n`);
  for (const f of findings) console.error(`  - [${f.check}] ${f.what}`);
  process.exit(1);
}
console.log("[landing-render] the five stories, in her order, alternate by their place (and her proof holds for each of four removed); the prices per currency are derived in one place (28%, 28%, 30%); the English pages carry no euro, no -isation, no borrowed slogan, no decimal comma and no tick, in any currency.");
console.log(
  `  each page in its currency (#1857): / in $, /nl/ and /de/ in €; the English switch moves the prices only, the rest stays in $ (#1877); ` +
    `one English board whatever the currency, ${standInsInForce.length ? `with ${standInsInForce.join(", ")}` : "no stand-in"} (BOARD_STAND_IN); ` +
    `English cards American (her shops, ····4821 and ····7310, no Dutch shop, no IBAN), Dutch cards Dutch, German cards German (#1903: ${GERMAN_SHOPS_SHOWN.join(", ")}, the two documented German example IBANs with valid check digits, no Dutch shop, every amount in euros and written “64,21 €” with a no-break space while Dutch and English keep the sign in front (#2074), every row's letter its own name's).`,
);
console.log(`  the payment line follows the route (#1888): the EU route in the EU (through Stripe), by card outside it in any currency, the language's route while the country is unknown — ${payReaders} readers.`);
console.log("  the legal text (#1859): English words, and every amount one of the price column's figures.");
console.log("  Reports is Insights (#1897): the story carries the app's name (Insights, Inzichten, Einblicke) and says the years, what stood out and the accountant; no label is Reports, Rapporten or Berichte; its card is the app's What stood out in the app's words, its amounts the server's rules over STOOD_OUT, its drawing a finding's (#2063: one line of twelve months and one gold dot, no band, no dash, no stem, no initials) and the figure in the serif, and the report is no more than the story's short last sentence — en, nl, de.");
console.log("  the founding page (#1899, #2604): it takes no payment and names no amount (no money figure in its strings, its head, the page or the home page's founding strip, no pledge, no checkout, no form control), every link answers (a published page, an anchor it renders, a known outside address) and the section after the honesty pieces holds the live demo and the install; no sentence ties the bank sync to Europe or names Enable Banking alone, no \"app for Europe\", no beta — en, nl, de.");
console.log("  the worldwide version (#1898): no sentence ties the bank sync to Europe alone; the bank sync tile and the bank line name both routes, the import tile OFX and QFX and no single bank's PDF, the net worth tile the base currency, and the receipt tile no date while receipts are read day first — en, nl, de.");
console.log("  Balance Cloud is not open (#2073): the Cloud column says so across from the install caption, the two Cloud sentences speak in the future, no head offers it, nothing calls it a pre-order — en, nl, de.");
console.log("  the landing says what the app does (#2076): the envelope card's targets in the board's words with its dash, its bars the board's (full in the expense colour when over); the subscriptions most expensive first, each line on the app's dateNext; Safe to spend sets the credit cards aside and no buffer, a question gives no reason, bulk actions name tags, the payments still to come are this month's — en, nl, de.");
console.log("  a day and a month in the page's own order (#2118): the subscriptions card's next charges as Intl writes them (German “9. Okt.”) — en, nl, de.");
console.log("  her answer of 1 October (#1882): no comparison-heading key, no label above the three questions, Bank sync names both routes and the import, OFX in the tile and the story, no budgets set aside — en, nl, de.");
console.log("  the repository's links follow REPO_PUBLIC (launch audit L-addenda-github): none while it is false, the header's two and the footer's while it is true — home and founding, en, nl, de; the imprint names it only while it is true (#2874).");
console.log(
  "  NOT COVERED: what a browser decides at run time (language, a click, a reload, layout) — that is\n" +
    "  scripts/check_landing_currency.mjs; and the built dist, which the gates behind the build read.",
);
