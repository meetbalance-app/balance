#!/usr/bin/env node
/**
 * check-landing-untranslated — a built non-English landing page must not carry English text
 * that the copy for its language never wrote.
 *
 * WHY THIS EXISTS. On 2026-09-04 the Dutch and German home pages carried English labels in the
 * mockup cards — "Transactions", "Live sync", "Internal transfer", "Matched pair", "Counted as
 * spending", "Net worth", "Budget pacing", "End-of-month forecast", "Spending pulse", "ML review
 * queue" — plus category names, chart captions and a "Hover for dark mode" hint, all hard-coded in
 * `landing/src/App.tsx` rather than in `landing/src/copy.ts`. The same page promises 22 languages.
 * No gate looked: the copy file was fully translated, so a copy-based check was green, and the
 * prerender only asks whether a page rendered, not in which language.
 *
 * WHAT THIS CHECKS. For every non-English prerendered page, every visible text segment of its
 * BODY (a text node between tags; scripts, styles, SVG and comments removed) that appears verbatim
 * in the English page of the same family. Such a shared segment is legitimate only when
 *   - it has no lowercase letter (numbers, amounts, acronyms such as PWA, TOTP, IBAN codes,
 *     locale labels) — nothing to translate; or
 *   - the locale's own copy in `landing/src/copy.ts` contains it — a translator kept the word
 *     ("Self-hosted", "Tool", "Cloud") and that is a copy decision, not a leak; or
 *   - it is a month or weekday name the locale's own calendar spells the same way (German
 *     "September" is German); or
 *   - it is a proper noun the mockups show identically in every language (the merchants, the
 *     compared tools, GitHub, the shell) — listed in PROPER_NOUNS below, each with its reason.
 * Everything else shared is English that survived into a translated page, and fails.
 *
 * Three states that are NOT a pass: a page with too few text segments (not prerendered), a copy
 * block this file could not parse (the deliberate-word exemption would be empty and every kept
 * word would fail — loud, but for the wrong reason, so it is reported as its own failure), and a
 * missing dist on a run that was supposed to read it.
 *
 * WHAT IT DOES NOT COVER, said out loud:
 *  - Attribute text (alt, aria-label, title, placeholder): not a text node, so not compared.
 *  - Number and date FORMATS ("€4,200" vs "€ 4.200"): a format is not a word; only text with a
 *    lowercase letter is judged.
 *  - English that the locale's copy itself contains: that is the translator's call.
 *  - Text the prerender never captures (client-only states).
 *  - Whether dist is CURRENT, and what the box SERVES — run it right after the build.
 *
 * Usage: node scripts/check_landing_untranslated.mjs [--dist=DIR] [--copy=FILE]
 * Exit 1 on findings, 0 on pass. stdlib only, no deps.
 */
import { existsSync, readFileSync } from "node:fs";
import { dirname, join, relative, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const HERE = dirname(fileURLToPath(import.meta.url));
const ROOT = resolve(HERE, "..");
const LANDING = resolve(ROOT, "landing");
const argValue = (flag) => {
  const a = process.argv.find((x) => x.startsWith(`${flag}=`));
  return a ? resolve(a.slice(flag.length + 1)) : null;
};
const DIST = argValue("--dist") ?? resolve(LANDING, "dist");
const COPY = argValue("--copy") ?? resolve(LANDING, "src/copy.ts");

/** Page families and their per-locale files; mirrors landing/scripts/prerender.mjs ROUTES. The legal
 *  pages are not among them: their text is English on every locale until it is translated (the
 *  owner's decision, #487), and a Dutch or German one says so in its own language. */
const FAMILIES = {
  home: { en: "index.html", nl: "nl/index.html", de: "de/index.html" },
  founding: { en: "founding/index.html", nl: "founding/nl/index.html", de: "founding/de/index.html" },
};
/** Fewer segments than this and the body was not prerendered. Measured 2026-09-04: home ≈ 330, founding ≈ 60. */
const MIN_SEGMENTS = { home: 150, founding: 30 };
const INTL_TAG = { en: "en-GB", nl: "nl-NL", de: "de-DE" };

/**
 * Text that is the same in every language BY ITS NATURE, hard-coded in App.tsx. Each entry says
 * why. Anything not listed here, not in the locale's copy and not a date name fails — so a new
 * English label cannot hide behind this list without being written into it, with a reason.
 */
const PROPER_NOUNS = new Map([
  ["Albert Heijn", "merchant shown in the transactions mockup"],
  ["Spotify", "merchant shown in the mockups"],
  ["Netflix", "merchant shown in the subscriptions mockup"],
  ["Amazon.com", "merchant shown in the transactions mockup"],
  ["Bol.com", "merchant shown in the mockups"],
  ["Ziggo Internet", "merchant shown in the subscriptions mockup"],
  ["HelloFresh", "merchant shown in the ML mockup"],
  ["Q-Park", "merchant shown in the ML mockup"],
  ["Adobe Creative Cloud", "merchant shown in the subscriptions mockup"],
  ["GitHub", "the code host, named in the header"],
  ["bash", "the shell named on the terminal block"],
  ["meetbalance.app", "the site's own host"],
  ["balance", "the wordmark (Brand.tsx), lowercase by design"],
]);
/** An amount or a percentage: digits with a sign, a currency and a k/% suffix — a format, not a word. */
const isFigure = (s) => /^[+\-−↑↓]?\s*€?\s*[\d.,]+\s*[k%]?$/.test(s);
const isInstallCommand = (s) => /install\.sh \| bash$/.test(s);

/* ── helpers ────────────────────────────────────────────────────────────────── */
/* `&amp;` is decoded LAST: decoding it first would turn `&amp;lt;` into `&lt;` and then into `<`,
   the double-unescaping CodeQL flags (js/double-escaping). */
const decode = (s) =>
  s.replace(/&lt;/g, "<").replace(/&gt;/g, ">").replace(/&quot;/g, '"')
    .replace(/&#39;|&apos;/g, "'").replace(/&nbsp;|&#160;/g, " ").replace(/&#(\d+);/g, (_, n) => String.fromCodePoint(Number(n)))
    .replace(/&amp;/g, "&");
const normalize = (s) => decode(s).replace(/\s+/g, " ").trim();

/** Visible text segments of a built page's body. */
function segmentsOf(html) {
  const bodyStart = html.search(/<body[\s>]/i);
  let body = bodyStart >= 0 ? html.slice(bodyStart) : html;
  // Repeat until stable: a single pass over `<!<!-- -->--` leaves a fresh `<!--` behind
  // (CodeQL js/incomplete-multi-character-sanitization); the loop makes the claim hold.
  for (const re of [/<!--[\s\S]*?-->/g, /<(script|style|svg|noscript)\b[\s\S]*?<\/\1>/gi]) {
    let prev;
    do { prev = body; body = body.replace(re, " "); } while (body !== prev);
  }
  return body.split(/<[^>]+>/).map(normalize).filter(Boolean);
}
const hasLower = (s) => /\p{Ll}/u.test(s);

/** Every string literal in the `const <locale>: Copy = { … };` block of copy.ts. */
function copyStrings(source, locale) {
  const start = source.indexOf(`const ${locale}: Copy = {`);
  if (start < 0) return null;
  const end = source.indexOf("\n};", start);
  const block = source.slice(start, end < 0 ? undefined : end);
  const out = [];
  for (const m of block.matchAll(/'((?:[^'\\\n]|\\.)*)'|"((?:[^"\\\n]|\\.)*)"|`((?:[^`\\]|\\.)*)`/g)) {
    const raw = m[1] ?? m[2] ?? m[3] ?? "";
    out.push(normalize(raw.replace(/\\(['"`])/g, "$1")));
  }
  return out;
}

/** Month and weekday names, long and short, as the locale itself spells them. */
function dateNames(tag) {
  const names = new Set();
  for (const month of ["long", "short"]) {
    const f = new Intl.DateTimeFormat(tag, { month });
    for (let m = 0; m < 12; m++) names.add(f.format(new Date(2026, m, 1)).replace(/\.$/, ""));
  }
  for (const weekday of ["long", "short"]) {
    const f = new Intl.DateTimeFormat(tag, { weekday });
    for (let d = 1; d <= 7; d++) names.add(f.format(new Date(2026, 5, d)).replace(/\.$/, ""));
  }
  return names;
}
const isDateOnly = (segment, names) => {
  const words = segment.split(/[^\p{L}]+/u).filter(Boolean);
  return words.length > 0 && words.every((w) => names.has(w));
};

/* ── the check ──────────────────────────────────────────────────────────────── */
const findings = [];
const note = (file, what) => findings.push({ file: relative(ROOT, file), what });
let pagesJudged = 0;
let segmentsJudged = 0;

if (!existsSync(DIST)) {
  note(DIST, "dist does not exist — build first (cd landing && npm run build)");
} else if (!existsSync(COPY)) {
  note(COPY, "copy.ts not found — nothing to judge deliberate words against");
} else {
  const copySource = readFileSync(COPY, "utf8");
  for (const [family, files] of Object.entries(FAMILIES)) {
    const enFile = join(DIST, files.en);
    if (!existsSync(enFile)) {
      note(enFile, `the English ${family} page is missing from dist — the reference for this family`);
      continue;
    }
    const enSegments = new Set(segmentsOf(readFileSync(enFile, "utf8")));
    if (enSegments.size < MIN_SEGMENTS[family])
      note(enFile, `the English ${family} page has ${enSegments.size} text segment(s), fewer than ${MIN_SEGMENTS[family]} — was it prerendered?`);
    for (const [locale, rel] of Object.entries(files)) {
      if (locale === "en") continue;
      const file = join(DIST, rel);
      if (!existsSync(file)) {
        note(file, `page ${rel} is missing from dist — not built, so not checked`);
        continue;
      }
      const strings = copyStrings(copySource, locale);
      if (!strings || strings.length < 50) {
        note(COPY, `could not read the \`${locale}\` copy block (${strings ? strings.length : 0} string(s)) — the deliberate-word exemption would be empty`);
        continue;
      }
      const names = dateNames(INTL_TAG[locale]);
      const segments = segmentsOf(readFileSync(file, "utf8"));
      if (segments.length < MIN_SEGMENTS[family])
        note(file, `${rel} has ${segments.length} text segment(s), fewer than ${MIN_SEGMENTS[family]} — was it prerendered?`);
      pagesJudged++;
      const leaked = new Map();
      for (const s of segments) {
        segmentsJudged++;
        if (!enSegments.has(s) || !hasLower(s) || isFigure(s)) continue;
        if (strings.some((c) => c.includes(s))) continue;
        if (isDateOnly(s, names)) continue;
        if (PROPER_NOUNS.has(s) || isInstallCommand(s)) continue;
        leaked.set(s, (leaked.get(s) ?? 0) + 1);
      }
      for (const [s, n] of leaked)
        note(file, `${rel} (${locale}) shows "${s}"${n > 1 ? ` ×${n}` : ""} — identical to the English page and absent from the ${locale} copy`);
    }
  }
}

if (findings.length) {
  console.error(`[landing-untranslated] ${findings.length} finding(s):\n`);
  for (const f of findings) console.error(`  - ${f.file}\n      ${f.what}`);
  console.error(
    "\nA translated page that shows an English label is a promise broken in the one place the\n" +
      "reader can see it. Move the string into landing/src/copy.ts for every locale, or — for a\n" +
      "name that is the same in every language by its nature — add it to PROPER_NOUNS with a reason.",
  );
  process.exit(1);
}
console.log(`[landing-untranslated] ${pagesJudged} translated page(s), ${segmentsJudged} text segment(s) judged — no English left behind.`);
console.log(
  "  NIET GEDEKT: attribute text (alt, aria-label, title), number and date FORMATS, English the\n" +
    "  locale's own copy chose to keep, and client-only views the prerender never captures.\n" +
    "  NIET GEMETEN: whether dist is CURRENT (run right after a build) and what the box SERVES.",
);
