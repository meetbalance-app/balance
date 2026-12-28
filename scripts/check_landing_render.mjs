#!/usr/bin/env node
/**
 * check-landing-render — the home page, rendered in Node from the source, says only what is true, in
 * the language and the currency of its reader.
 *
 * WHY THIS EXISTS. The landing has no test runner, and part of what the owner and the designer
 * decided is about what the page RENDERS rather than about one string in `landing/src/copy.ts` or
 * `landing/src/story.ts`: amounts are made in code, so a scan of the words alone misses half. The
 * page was designed anew in December 2026 (one month as a hanging mobile); the rules below are the
 * ones that were never about the old page's look. In all three languages:
 *  - #1822, #1841, the English words: no euro, "categorisation", "Every dollar has a job", decimal
 *    comma or tick — in the words, on the page, in its head and in the legal text.
 *  - #1857, #1877, the currency follows the page: English in dollars, Dutch and German in euros, and
 *    no other sign but on the English switch. The heads' offers are in the page's currency. German
 *    writes the sign after the figure, with a no-break space (#2074); English and Dutch in front.
 *  - #1859, every amount in the legal text is one of the page's own prices (`landing/src/prices.ts`).
 *  - #1898, the worldwide version: no sentence ties the bank sync to Europe alone
 *    (`landing_bank_routes.mjs`); the bank part and its question name Enable Banking, SimpleFIN and
 *    the import; the country count is the app's own (`backend/app/core/region.py`); the import tile
 *    names OFX and QFX, and no page names a bank whose PDF `bank_importers.py` reads; the net worth
 *    tile says the base currency; the receipt tile promises the date only while `receipt_parser.py`
 *    reads one in the installation's order.
 *  - #1897, nothing is labelled Reports, Rapporten or Berichte: the section is Insights.
 *  - #1882, #2076, #2129, the tiles promise what the app does: no budgets or buffer set aside in Safe
 *    to spend, no reason with a question, a click and never a tap, tags by the app's word, and the
 *    bills still to come are this month's.
 *  - #2073, Balance Cloud is not open: the page says so where a screen reader hears it, with no date;
 *    its sentences speak of later; no head offers it; nothing calls it a pre-order.
 *  - The example month is invented and adds up in the app's words: categories and the three labels
 *    under the free amount are the app's (`categoryNames`, `safeToSpend.*`), an English row holds no
 *    IBAN, every other IBAN is a documented example with valid check digits, and the one row Balance
 *    asks about is a person.
 *  - #2604, no dead door: every link leads to a part this page renders, a published page of its own
 *    language, the repository or a known address; the demo is linked in the page's own language, and nothing links the founding page.
 *
 * HOW. Vite loads the TSX the way the build does (`ssrLoadModule`, no dist and no browser needed)
 * and React renders it to markup. Every check below reads that markup, or the words behind it.
 *
 * WHAT IT DOES NOT COVER, said out loud:
 *  - Anything a browser decides at run time (the reader's language, a click on the switch, a
 *    reload, layout, what the canvas draws). `scripts/check_landing_currency.mjs` holds the first
 *    four over the built pages in Chromium; nobody but a person looks at the drawing.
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

const LOCALES = ["en", "nl", "de"];
const findings = [];
const fail = (check, what) => findings.push({ check, what });
const read = (...path) => readFileSync(join(ROOT, ...path), "utf8");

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

/* ── the English words (#1822) ───────────────────────────────────────────────── */
/** What the English landing must never say, the page and its head (the designer, 30 September 2026). A decimal comma is a digit, a comma and one or two digits that end there: 7,99 — never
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

/** The switch names all three signs by design, and the install command stands behind a shell's `$`;
 *  every other sign on the page is an amount's. */
const withoutSwitch = (html) => html.replace(/<span aria-hidden="true">\$ ?<\/span>/g, " ").replace(/<span class="currency"[\s\S]*?<\/span>/g, " ");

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

/* ── the example statement ───────────────────────────────────────────────────── */
/** Every IBAN in a text, whole: the groups of four and the shorter group a German or Dutch one ends on. */
const IBANS = /\b[A-Z]{2}\d{2}(?: ?[A-Z0-9]{4}){3,7}(?: ?[A-Z0-9]{1,3})?\b/g;
/** ISO 13616: the BBAN, then the country and the check digits, read as one number with A = 10 to
 *  Z = 35, leaves 1 when divided by 97. */
const ibanValid = (iban) =>
  BigInt(`${iban.slice(4)}${iban.slice(0, 4)}`.replace(/[A-Z]/g, (ch) => String(ch.charCodeAt(0) - 55))) % 97n === 1n;
/** The documented example IBANs the statements show, and no real account: ING's own example, and the
 *  German Wikipedia's IBAN article's. */
const EXAMPLE_IBANS = ["NL20INGB0001234567", "DE68210501700012345678"];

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
  const { STORY } = await server.ssrLoadModule("/src/story.ts");
  const { bufferOf, FREE } = await server.ssrLoadModule("/src/page/example.ts");
  const prices = await server.ssrLoadModule("/src/prices.ts");
  const config = await server.ssrLoadModule("/src/config.ts");
  const { default: App } = await server.ssrLoadModule("/src/App.tsx");
  const home = Object.fromEntries(LOCALES.map((l) => [l, renderToStaticMarkup(React.createElement(App, { locale: l }))]));
  const appMessages = Object.fromEntries(LOCALES.map((l) => [l, JSON.parse(read("frontend", "src", "lib", "i18n", "messages", `${l}.json`))]));
  /** Everything the page can say in a language: rendered, and written but not rendered. */
  const said = Object.fromEntries(LOCALES.map((l) => [l, [...new Set([...readerText(home[l]), ...strings(COPY[l]), ...strings(STORY[l])])]]));

  /* EACH PAGE IN ITS CURRENCY (#1857). */
  for (const locale of LOCALES) {
    if (prices.currencyForPage(locale) !== PAGE_CURRENCY[locale])
      fail("currency", `the ${locale} page opens on ${prices.currencyForPage(locale)}, not ${PAGE_CURRENCY[locale]}`);
    const texts = readerText(withoutSwitch(home[locale]));
    holdsCurrency(locale, texts, PAGE_CURRENCY[locale]);
    if (/class="currency"/.test(home[locale]) !== (locale === "en")) fail("currency", `${locale}: the currency switch stands on the English page and on no other`);
    // Read as written: readerText folds a no-break space into a plain one.
    for (const text of withoutSwitch(home[locale]).split(/<[^>]+>/).map(decode))
      for (const m of text.matchAll(/(.?)[€$£](.?)/gu)) {
        const right = locale === "de" ? m[1] === "\u00a0" && !/\d/.test(m[2]) : /[\d\u00a0]/.test(m[2]) && !/\d/.test(m[1]);
        if (!right) fail("sign-side", `${locale}: “${text.slice(0, 90)}” — the sign stands ${locale === "de" ? "after the figure, with a no-break space" : "in front of the figure"}`);
      }
  }
  for (const keeper of ["localStorage", "sessionStorage", "document.cookie", "URLSearchParams", "location."])
    if (read("landing", "src", "prices.ts").replace(/\/\*[\s\S]*?\*\//g, "").includes(keeper))
      fail("currency", `landing/src/prices.ts reads or writes ${keeper}: a currency is never kept, so a reload starts on the page's own`);

  /* THE EXAMPLE MONTH, in the app's words. */
  for (const locale of LOCALES) {
    const u = COPY[locale].untangle;
    const app = appMessages[locale];
    const categories = new Set(Object.values(app.categoryNames));
    for (const { cat } of [...u.rows, ...u.upcoming])
      if (cat && !categories.has(cat)) fail("app-says", `${locale}: “${cat}” is no category of the app`);
    for (const [key, name] of [["buffer", "buffer"], ["bills", "upcomingBills"], ["cards", "cardBalancesDue"]])
      if (u[key] !== app.safeToSpend[name]) fail("app-says", `${locale}: untangle.${key} is “${u[key]}”, not the app's safeToSpend.${name} “${app.safeToSpend[name]}”`);
    /* THE SUM IS READ IN WHOLE AMOUNTS, so it adds up in whole amounts: each line is rounded by itself,
       and cents that round apart left the page one short of its own figure. */
    const shown = [bufferOf(u), -u.upcoming.reduce((sum, b) => sum + b.amount, 0), -u.cardsDue].map((n) => Math.sign(n) * Math.round(Math.abs(n)));
    if (shown.reduce((a, b) => a + b, 0) !== FREE) fail("sum", `${locale}: ${shown.join(" ")}, as shown, is not the ${FREE} beside it`);
    /* What it learns is a category of the app, first as a question. */
    const learned = STORY[locale].learn;
    if (!categories.has(learned.knows) || learned.asks !== `${learned.knows}?`) fail("app-says", `${locale}: “${learned.knows}” is no category of the app, or “${learned.asks}” does not ask for it`);
    const asked = u.rows.filter((r) => r.kind === "held");
    if (asked.length !== 1 || !/^\p{Lu}\. (de )?\p{Lu}\p{Ll}+$/u.test(asked[0].party))
      fail("asks", `${locale}: the one row Balance asks about is a person, an initial and a name — ${JSON.stringify(asked.map((r) => r.party))}`);
    for (const text of said[locale])
      for (const [iban] of text.matchAll(IBANS)) {
        const compact = iban.replace(/ /g, "");
        if (locale === "en") fail("examples", `en: an IBAN on the American page — “${iban}”`);
        else if (!ibanValid(compact) || !EXAMPLE_IBANS.includes(compact)) fail("examples", `${locale}: ${iban} is no documented example IBAN with valid check digits`);
      }
  }

  /* THE WORLDWIDE VERSION (the owner, 1 October 2026, #1898): the bank sync and every feature tile
     hold for a reader in Europe, the UK, the US and Canada, in all three languages. The banks whose PDF the import reads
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
  /** The texts held as a whole below, because they set the routes side by side in separate sentences. */
  const BESIDE = new Set(LOCALES.flatMap((l) => [...strings(STORY[l].banks), STORY[l].faq.items[0].a]));
  const region = /^ENABLE_BANKING_COUNTRIES[^{]*\{([^}]*)\}/m.exec(read("backend", "app", "core", "region.py"));
  const reach = region ? new Set(region[1].match(/"[A-Z]{2}"/g)).size : 0;
  if (!reach) fail("worldwide", "backend/app/core/region.py: cannot read the countries Enable Banking reaches");
  for (const locale of LOCALES) {
    const t = COPY[locale];
    const s = STORY[locale];
    const w = WORDS[locale];
    for (const text of said[locale]) {
      for (const sentence of text.split(/(?<=[.!?])\s+/))
        if (w.sync.test(sentence) && w.europe.test(sentence) && !namesTheOtherRoute(locale, sentence) && !BESIDE.has(text))
          fail("worldwide", `${locale}: “${sentence}” ties the bank sync to Europe and names no other route`);
      for (const [, bank] of pdfReaders)
        if (new RegExp(`\\b${bank}\\b`).test(text)) fail("worldwide", `${locale}: the page names ${bank}, a bank whose PDF the import reads — “${text.slice(0, 120)}”; the landing says what holds everywhere`);
    }
    /* Two places name the routes sentence by sentence, side by side: they are held as a whole. */
    const banks = strings(s.banks).join(" ");
    const question = s.faq.items[0].a;
    for (const [name, text] of [["the bank part", banks], ["the first question", question]]) {
      if (!/Enable Banking/.test(text) || !/SimpleFIN/.test(text) || !/import/i.test(text)) fail("worldwide", `${locale}: ${name} does not name Enable Banking, SimpleFIN and the import — “${text}”`);
      if (!new RegExp(`\\b${reach}\\b`).test(text)) fail("worldwide", `${locale}: ${name} does not say the ${reach} countries of backend/app/core/region.py — “${text}”`);
    }
    if (!/Enable Banking/.test(t.tiles[0].body) || !/SimpleFIN/.test(t.tiles[0].body)) fail("worldwide", `${locale}: the bank sync tile does not name Enable Banking and SimpleFIN — “${t.tiles[0].name}: ${t.tiles[0].body}”`);
    if (/PSD2/.test(t.tiles[0].name)) fail("worldwide", `${locale}: the bank sync tile is named for PSD2, a European law; SimpleFIN is not under it`);
    if (!/OFX/.test(t.tiles[1].body) || !/QFX/.test(t.tiles[1].body)) fail("worldwide", `${locale}: the import tile does not name OFX and QFX`);
    if (!w.base.test(t.tiles[11].body)) fail("worldwide", `${locale}: the net worth tile does not say the chart is in your base currency — “${t.tiles[11].body}”`);
    if (receiptDatesDayFirst && w.date.test(t.tiles[5].body))
      fail("worldwide", `${locale}: the receipt tile says the date is read, and receipt_parser.py reads dates day first only — an American receipt's is missed or misread`);
  }

  /* THE TILES PROMISE WHAT THE APP DOES (#1882, #1897, #2076, #2129). */
  const OLD_NAME = /^(reports|rapporten|berichte)$/i;
  for (const locale of LOCALES) {
    for (const text of said[locale]) if (OLD_NAME.test(text.trim())) fail("insights", `${locale}: “${text.trim()}” names a section by the name Insights replaced`);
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
      for (const text of said[locale]) if (other.test(text)) fail("tags", `${locale}: the landing says ${other} where the app says ${word} — “${text}”`);
    }
    const bulk = tile(10, /^(bulk actions|bulkacties|massenaktionen)$/i);
    if (!/\b(tags?|labels?|schlagw(ö|oe)rter)\b/i.test(bulk)) fail("app-says", `${locale}: the bulk tile does not say a selection gets tags too — “${bulk}”`);
    const upcoming = tile(21, /^(bills still to come|aankomende betalingen|anstehende zahlungen)$/i);
    if (!/this month|deze maand|diesen Monat/i.test(upcoming) || /surprise|verrassing|überraschung/i.test(upcoming))
      fail("app-says", `${locale}: the upcoming tile does not keep to this month, or promises no surprise — “${upcoming}”`);
  }

  /* EVERY LINK ANSWERS (#2604), and the pictures are there. The repository is public, so the page
     links it without a condition; were it private again, those links would be dead. */
  if (!config.REPO_PUBLIC) fail("links", "REPO_PUBLIC is off in landing/src/config.ts, and the page links the repository, which would answer 404");
  const urls = await server.ssrLoadModule("/src/urls.ts");
  const banks = await server.ssrLoadModule("/src/banks.ts");
  for (const locale of LOCALES) {
    const ids = new Set([...home[locale].matchAll(/\sid="([^"]+)"/g)].map((m) => m[1]));
    const homes = new Set(Object.values(urls.HOME_URLS));
    for (const [, raw] of home[locale].matchAll(/<a\b[^>]*\shref="([^"]*)"/g)) {
      const href = decode(raw);
      const known = href.startsWith("#") ? ids.has(href.slice(1)) : homes.has(href) || href === "mailto:info@meetbalance.app" || /^https:\/\/github\.com\/sponsors\/meetbalance-app\?frequency=one-time(&amount=(10|25|50))?$/.test(href) || href === banks.BANK_LIST || href === banks.SIMPLEFIN || href === urls.demoUrl(locale) || (config.PRIVACY_ENABLED && href === urls.PRIVACY_URLS[locale]) || /^https:\/\/github\.com\/meetbalance-app\/balance(\/|$)/.test(href);
      if (!known) fail("links", `${locale}: a link to “${href}”, which is no part of this page, no page of the landing and not the repository`);
      const file = /\/blob\/main\/(.+)$/.exec(href)?.[1];
      if (file && !existsSync(join(ROOT, file))) fail("links", `${locale}: a link to ${file}, which is not in the repository`);
    }
    const demos = [...home[locale].matchAll(/\shref="(\/demo\/[^"]*)"/g)].map((m) => m[1]);
    if (!demos.length || demos.some((d) => d !== `/demo/?lang=${locale}`)) fail("links", `${locale}: the demo is not linked in the page's language — ${JSON.stringify(demos)}`);
    if (/<a\b(?![^>]*\shref=)/.test(home[locale])) fail("links", `${locale}: a link with no destination`);
    for (const [, src] of home[locale].matchAll(/<img\b[^>]*\ssrc="([^"]*)"/g))
      if (!existsSync(join(LANDING, "public", src))) fail("links", `${locale}: the picture ${src} is not in landing/public`);
  }

  /* THE LEGAL TEXT NAMES THE CLOUD'S PRICE AS THE PAGE DOES (#1859). It is English on every
     locale (legal.ts), so it writes an amount the English way, with a point, and every amount in it
     is one of the page's own figures (`cloudPrices`), so a price that changes cannot leave the
     terms behind. WHICH currency a legal page names is the owner's to decide; this holds what any
     answer must keep. The pages are unpublished (config.ts), so only the source can be read. */
  const { LEGAL_DRAFTS: LEGAL } = await server.ssrLoadModule("/src/legal.ts");
  const legalTexts = strings(LEGAL);
  checkEnglish("legal.ts", legalTexts);
  {
    const column = new Set(["EUR", "USD", "GBP"].flatMap((c) => Object.values(prices.cloudPrices(c)).filter((v) => typeof v === "string")));
    for (const text of legalTexts)
      for (const m of text.matchAll(/[€$£]\s?\d(?:[\d.,]*\d)?/g))
        if (!column.has(m[0])) fail("legal", `legal.ts names ${m[0]}, which the page does not show (${[...column].join(", ")})`);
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
     says it, until the launch). One line says it is not open and has no date, where a screen reader
     reads it too; the sentences about it speak of later; no head offers it to a search engine; and
     nothing calls it a pre-order. At the launch all four go back, and this block with them. */
  const NOT_OPEN = {
    en: { line: /^Balance Cloud is not open yet\b/, date: /no date/, later: /\bwill\b/ },
    nl: { line: /^Balance Cloud is nog niet open\b/, date: /een datum is er nog niet/, later: /\b(straks|komt|dan)\b/ },
    de: { line: /^Balance Cloud ist noch nicht (geöffnet|offen)\b/, date: /Datum gibt es noch nicht/, later: /\b(dann|kommt)\b/ },
  };
  const PRE_ORDER = /pre-?order|vooraf te bestellen|voorbestel|vorbestell/i;
  for (const [locale, file] of Object.entries(PAGE_HEAD)) {
    const w = NOT_OPEN[locale];
    const s = STORY[locale];
    const line = COPY[locale].pricing.cloudNotOpen;
    if (!w.line.test(line) || !w.date.test(line)) fail("cloud-open", `${locale}: pricing.cloudNotOpen is “${line}”, not the line that says Balance Cloud is not open yet and has no date`);
    if (!new RegExp(`<p class="when">${line}</p>`).test(home[locale])) fail("cloud-open", `${locale}: the Cloud's own part does not show “${line}”`);
    if (!home[locale].includes(`<p class="small">${line}.`)) fail("cloud-open", `${locale}: “${line}” does not stand in front of the Cloud's prices`);
    for (const [name, text] of [["cloud.body", s.cloud.body], ["cloud.honest", s.cloud.honest], ["lift", `${s.lift.head} ${s.lift.italic}`]])
      if (!w.later.test(text)) fail("cloud-open", `${locale}: ${name} speaks of Balance Cloud as if it were open — “${text}”`);
    for (const text of said[locale]) if (PRE_ORDER.test(text)) fail("cloud-open", `${locale}: “${text}” calls it a pre-order`);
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

  /* The bank finder promises a personal account and no other kind: that is all that was looked up. */
  for (const q of ["ING Zakelijk", "Barclays business", "ING creditcard", "Sparkasse Geschäftskonto", "Sparkasse Gescha\u0308ftskonten", "Rabobank zakenrekening", "ING spaarrekening", "Barclays savings account"])
    if (!banks.otherKind(q) || !banks.findBanks(q)?.length) fail("bank-finder", `“${q}” is answered as if it were a personal account, or finds no bank`);
  for (const q of ["ING", "ING Bank", "Sparkasse Köln", "Sparda", "Rabobank rekening"])
    if (banks.otherKind(q) || !banks.findBanks(q)?.length) fail("bank-finder", `“${q}” is taken for another kind of account, or finds no bank`);

  /* The English words (#1822, #1841), on the page, in its head and in the words behind it. */
  checkEnglish("the English page", said.en);
  checkEnglish("index.html head", headText("index.html"));
} finally {
  await server.close();
  rmSync(cacheDir, { recursive: true, force: true });
}

if (findings.length) {
  console.error(`[landing-render] ${findings.length} finding(s):\n`);
  for (const f of findings) console.error(`  - [${f.check}] ${f.what}`);
  process.exit(1);
}
console.log("[landing-render] en, nl and de: each page in its own currency, the example month in the app's words, both bank routes named, the tiles promising what the app does, every link answering, Balance Cloud not open, and the English words American.");
console.log(
  "  NOT COVERED: what a browser decides at run time (language, a click, a reload, layout) — that is\n" +
    "  scripts/check_landing_currency.mjs; what the canvas draws; and the built dist, which the gates\n" +
    "  behind the build read.",
);
