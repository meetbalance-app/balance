#!/usr/bin/env node
/**
 * check-amount-sign — a monetary amount's sign must never be carried by colour alone.
 *
 * Balance's income (#5f8068) and expense (#ac7d72) are a red/green pair BY DESIGN,
 * and they collapse to OKLab ΔE 2.7 under simulated protanopia — indistinguishable.
 * That is accepted (ADR-0017): the protection is not the hue, it is the SIGN GLYPH
 * plus tabular alignment. This gate makes that protection mechanical instead of
 * remembered.
 *
 * Two rules:
 *
 *   AMOUNT-SIGN  An amount formatted through Math.abs() has had its sign stripped,
 *                so the surrounding element must supply it another way: an explicit
 *                sign glyph, a directional icon, or an aria-label carrying the
 *                signed value. Keyed on Math.abs() rather than on proximity to a
 *                colour class, which is almost all noise (~260 colour-class sites,
 *                ~9 with a formatter on the same line).
 *
 *   SIGN-GLYPH   The negative sign is U+2212 MINUS ("−"), not a hyphen or an en
 *                dash. Mixed glyphs break tabular alignment, because only U+2212 is
 *                designed to the digit width.
 *
 *   HAND-BUILT   A figure assembled into a string by hand — a currency symbol next to
 *                an interpolation, `style: "currency"`, `notation: "compact"`, or a
 *                displayed `toFixed()` — never reaches the two rules above, because
 *                they key on the formatter NAMES. That is not a gap in coverage, it
 *                is a hole the shape of the defect: the gate stood green on five chart
 *                axes that each printed a euro sign the rule forbids, abbreviated from
 *                zero so three pairs of ticks shared a label, and emitted an English
 *                decimal point beside amounts Intl had spelled with a comma. So the
 *                gate now asks the prior question — is a figure being BUILT here —
 *                and answers it before asking whether its sign is safe.
 *
 * WHAT IT STILL CANNOT SEE, stated because a gate trusted past its reach is worse than
 * no gate. It reads source, one line plus a small window, with no type information:
 *
 *   - a figure built in a HELPER whose name it does not know, then rendered elsewhere.
 *     It sees `€${x}` and `v.toFixed(1)`; it does not see `money(v)` in some local file.
 *   - a currency symbol supplied by DATA (`{account.symbol}{value}`) or by a token,
 *     rather than written as a literal.
 *   - whether a `toFixed()` result is displayed at all. It uses interpolation and JSX
 *     braces as the signal, so a value computed with toFixed and passed as a prop that
 *     is later rendered is invisible.
 *   - anything in the RUNTIME: what Intl actually emits for a locale, whether a label
 *     overflows its axis, whether two ticks collide on screen.
 *   - the backend, which formats nothing for display but does choose what it sends.
 *   - a figure inside GEOMETRY, excluded on purpose: an SVG path and a CSS length NEED the
 *     decimal point, so the rule is inverted there and the gate must keep its hands off.
 *
 * Tabular alignment is a separate gate's subject and it changed hands with ADR-0018: it used to
 * rest on the typeface (Hanken's digits were uniform-advance and it shipped no `tnum` at all) and
 * now rests on the CSS (Instrument Sans is proportional by default and implements `tnum`).
 * Newsreader italic's digits are NOT uniform either way. See docs/rules/design-system.md and
 * scripts/check-amount-tabular.mjs.
 *
 * Exit 1 on findings, 0 on pass. stdlib only, no deps.
 */
import { readFileSync, readdirSync, statSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { dirname, join, relative, resolve } from "node:path";

const HERE = dirname(fileURLToPath(import.meta.url));
const ROOT = resolve(HERE, "..");
const SRC = resolve(ROOT, "src");

/**
 * A money formatter wrapped around Math.abs() — the sign is gone by construction. Read over the
 * whole file, not line by line, so a call prettier splits (`formatEur(\n  Math.abs(d),\n)`) is
 * still one call; `formatMinor` is the money core's formatter, reached through `minorOf()` (#1995).
 */
const ABS_FORMAT =
  /\b(?:formatEur|formatMoney|formatWholeCurrency|formatMinor)\s*\(\s*(?:minorOf\s*\(\s*)?Math\.abs\s*\(/g;

/**
 * A FIGURE ASSEMBLED BY HAND, in the four forms that actually shipped.
 *
 * Each pattern is one of the defects found comparing our formatting against the designer's
 * `formatters.tsx`, not a category invented for completeness.
 */
const HAND_BUILT = [
  {
    // `€${v}` / "€" + v — the five chart axes, each with its own rule for symbol and floor.
    //
    // The dollar is written `\$(?!\{)` rather than put in the class: `$` opens every template
    // interpolation in the language, so a bare `[€$£¥]` matched `${monthLabel(month)}` and
    // `${String(error)}` and reported a month label and an error toast as hand-built money.
    // A gate that reports the wrong site gets switched off, which is how the last one died.
    id: "currency-string",
    re: /(?:[€£¥]|\$(?!\{))\s*(?:\$\{|"\s*\+|'\s*\+)|(?:\}\s*|\+\s*)["'`]\s*(?:[€£¥]|\$(?!\{))/,
    fix: "formatEur() for an amount, formatAxisLabel() for an axis tick — the symbol belongs to the axis title, once",
  },
  {
    // Intl asked for money directly: the separator and the symbol placement stop being ours.
    id: "intl-currency",
    re: /style:\s*["']currency["']/,
    fix: "formatEur() — it already resolves the locale, the symbol side and the U+2212 sign",
  },
  {
    // `compact` has no floor and a per-locale vocabulary: nl abbreviates from 1.000, de not
    // until 1.000.000, so one report reads differently per language.
    id: "intl-compact",
    re: /notation:\s*["']compact["']/,
    fix: 'formatEur(v, "row") — abbreviation with a floor of 10.000 that is the same in all 22 languages',
  },
  {
    // toFixed is an English formatter wearing no label: always a point, always a hyphen.
    id: "tofixed-displayed",
    re: /\.toFixed\s*\([^)]*\)/,
    displayedOnly: true,
    fix: "formatDecimal() / formatPercent() / formatAxisLabel() — toFixed emits a POINT and a U+002D in every language",
  },
];

/** Only a toFixed whose result is RENDERED is a finding; a computed intermediate is not. */
const DISPLAYED =
  /\$\{[^}]*\.toFixed|\{[^}]*\.toFixed[^}]*\}\s*(?:<|\}|$)|return\s+`[^`]*\.toFixed|\.toFixed\s*\([^)]*\)\s*(?:\+|`|<\/)/;

/**
 * GEOMETRY IS NOT A FIGURE — and this exclusion is what separates a gate from a nuisance.
 *
 * An SVG path command, a polyline coordinate and a CSS length all reach the screen through the
 * same `toFixed` inside the same template literal that a megabyte count does. None of them is
 * read as a number: nobody reads `M 12.4 88.1`, and a decimal POINT is what CSS and SVG require,
 * so "wrong separator" is not merely harmless there, it is mandatory. Six of this rule's first
 * twenty-two findings were exactly that — a sparkline's coordinate pair, a forecast line's path,
 * two CSS percentages — and acting on any of them would have broken the drawing.
 */
const GEOMETRY = [
  /style\s*[=:]/, // an inline style value: a length, not a figure
  // ...and a CSS property inside a style OBJECT, where the word `style` is a line or two above:
  // `height: \`${pct.toFixed(2)}%\`` is a length whose percent sign is CSS, not a percentage.
  /\b(?:height|width|left|top|right|bottom|inset|margin|padding|gap|flex|size|offset)\s*:/,
  /`\s*[MLCQAZmlcqaz]\s|\bd=|points=/, // an SVG path command or a polyline
  /\b(?:transform|translate|stroke|viewBox|cx|cy|rx|ry)\b/,
  /\.toFixed[\s\S]*\.toFixed/, // two in one expression: a coordinate pair
];

/**
 * Files allowed to build a figure by hand, each for a reason that is written down.
 *
 * A list, not a pattern: an exemption that matches by shape grows silently, and this one must
 * not — it is the whole surface the rule protects.
 */
const HAND_BUILT_ALLOWED = new Map([
  ["src/lib/utils.ts", "the shared formatters themselves — this is where the rule is implemented"],
  [
    "src/lib/installation-region.ts",
    "formats fixed probe values to tell whether CLDR writes a language apart in a country (#1799); " +
      "the string is compared, never shown",
  ],
  [
    "src/lib/money.ts",
    "the money core's formatter (#1846): minor units through Intl with the currency's own " +
      "decimals, its sign through withMinusSign()",
  ],
]);

/**
 * Any of these in the surrounding element discharges the AMOUNT-SIGN obligation.
 *
 * A SIGN, NOT AN OPERATOR (#1995). The first rule took any `+`, `-` or dash with a space or a
 * quote on either side, so the arithmetic `figure.applies + 0.005` seven lines away, a
 * `current - previous` above the call, an em dash in a comment and a `—` placeholder all read as
 * the sign, and the auto-assign menu shipped an amount in income colour with no sign at all. Now
 * only a glyph that can be nothing else counts: U+2212 or `&minus;` anywhere in the code (no
 * operator is spelled so), and a `+` that is a string of its own or JSX text. Comments are read
 * as nothing.
 */
const DISCHARGE = [
  // U+2212 is never an operator; `&minus;` is the entity; a lone "+" string or JSX text is a glyph
  /−|&minus;|["'`]\+["'`]|>\s*\+\s*(?:\{|<)/,
  // a directional icon carries polarity without a glyph
  /\b(?:ArrowUp|ArrowDown|ArrowUpRight|ArrowDownRight|TrendingUp|TrendingDown|ChevronUp|ChevronDown|Plus|Minus)\b/,
  // an aria-label can carry the signed value for assistive tech
  /aria-label=/,
  // a sign-carrying variable or helper next to the value (sign, signFor(), prefix)
  /\bsign[A-Za-z]*\s*\(|\bsign\b|\bSign\b|\bprefix\b/,
  /* THE SIGN PICKS THE SENTENCE. A reading line that says "your holdings lost € 678 in value"
     states the direction in WORDS and the amount as a magnitude — which is what her own sentence
     does ("je bezittingen werden € 678 minder waard"), and it is why the value arrives here
     through `Math.abs`. That is not a stripped sign; it is a sign carried by a different part of
     speech. The pattern requires BOTH halves — a test of this value against zero, and a
     translated sentence chosen by it, before the call or as its key — so a bare `Math.abs` on an
     amount still fails. */
  /[<>]=?\s*0\s*\?[\s\S]{0,160}\bt\(|\bt\(\s*[\w.]+\s*[<>]=?\s*0\s*\?\s*["'`]/,
];

/**
 * A MAGNITUDE BY CONSTRUCTION, site by site. A list whose rows a filter has already made one sign
 * prints each row's size, and its title names what the rows are; a glyph on every row would say
 * nothing the list does not. Keyed on the file AND the call's own line, so a changed line leaves
 * the list and is judged again, and each with its reason, like the allowances above.
 */
const MAGNITUDE_ONLY = new Map([
  [
    'src/components/dashboard/cashflow-waterfall.tsx|{formatEur(Math.abs(st.bar.value), "row")}',
    "the drawer's rows are `drawerRows`, filtered on `st.bar.value < 0`: every row is a post that " +
      "money went OUT to, in the primary ink, under the title 'per post'",
  ],
]);

/** Lines that decide a negative sign glyph — must use U+2212. */
const SIGN_TERNARY = /[<>]\s*0\s*\?\s*["'`]([–—-])["'`]|["'`]([–—-])["'`]\s*:\s*["'`]["'`]/;

const WINDOW = 7; // lines of context treated as "the surrounding element"

/** The code of a line without its comment: a comment names glyphs, it renders none. */
function codeOf(line) {
  if (/^\s*(?:\/\/|\*|\/\*|\{\s*\/\*)/.test(line)) return "";
  return line.replace(/\s\/\/.*$/, "");
}

function walk(dir, out = []) {
  for (const entry of readdirSync(dir)) {
    const p = join(dir, entry);
    const st = statSync(p);
    if (st.isDirectory()) walk(p, out);
    else if (/\.(tsx?|mjs)$/.test(entry) && !/\.test\.tsx?$/.test(entry)) out.push(p);
  }
  return out;
}

const findings = [];
/** The MAGNITUDE_ONLY sites this run met: an entry no site matches is stale, and says so. */
const magnitudeSeen = new Set();
/** Files RAW-INTL deliberately does not read, printed on a green run so the reach is visible. */
const rawIntlExemptions = [];
for (const file of walk(SRC)) {
  const text = readFileSync(file, "utf8");
  const lines = text.split("\n");
  const rel = relative(ROOT, file);
  for (const call of text.matchAll(ABS_FORMAT)) {
    const i = text.slice(0, call.index).split("\n").length - 1;
    if (!codeOf(lines[i]).includes(call[0].split(/\s|\(/)[0])) continue;
    const ctx = lines
      .slice(Math.max(0, i - WINDOW), Math.min(lines.length, i + WINDOW + 1))
      .map(codeOf)
      .join("\n");
    const site = `${rel.replace(/\\/g, "/")}|${lines[i].trim()}`;
    if (MAGNITUDE_ONLY.has(site)) {
      magnitudeSeen.add(site);
      continue;
    }
    if (!DISCHARGE.some((re) => re.test(ctx))) {
      findings.push({
        rule: "AMOUNT-SIGN",
        where: `${rel}:${i + 1}`,
        src: lines[i].trim(),
        fix: 'render the sign: {v < 0 ? "−" : "+"}{formatEur(Math.abs(v))}',
      });
    }
  }
  lines.forEach((line, i) => {
    /* A comment is not code, and this rule describes the very patterns it forbids — the doc
       comment explaining why `notation: "compact"` is wrong reported itself as a defect. */
    const isComment = /^\s*(?:\/\/|\*|\/\*)/.test(line);
    if (!isComment && !HAND_BUILT_ALLOWED.has(rel.replace(/\\/g, "/"))) {
      for (const rule of HAND_BUILT) {
        if (!rule.re.test(line)) continue;
        if (rule.displayedOnly && !DISPLAYED.test(line)) continue;
        if (rule.displayedOnly && GEOMETRY.some((g) => g.test(line))) continue;
        findings.push({
          rule: `HAND-BUILT/${rule.id}`,
          where: `${rel}:${i + 1}`,
          src: line.trim(),
          fix: rule.fix,
        });
      }
    }
    const m = line.match(SIGN_TERNARY);
    if (m) {
      findings.push({
        rule: "SIGN-GLYPH",
        where: `${rel}:${i + 1}`,
        src: line.trim(),
        fix: `use U+2212 MINUS "−", not ${JSON.stringify(m[1] ?? m[2])}`,
      });
    }
  });
}

/**
 * NORMALISER  Every money formatter must force U+2212, itself or through `signed()`.
 *
 * The SIGN-GLYPH rule above reads source, so it never saw the hyphen that actually shipped:
 * `Intl` emits it, and inconsistently — nl/en/de/fr yield U+002D while sv/fi yield U+2212, so
 * the glyph depended on the reader's language. A source gate cannot see runtime output, so it
 * asserts the guard instead: both formatters must return through the normaliser.
 */
{
  const utilsPath = resolve(SRC, "lib/utils.ts");
  const utils = readFileSync(utilsPath, "utf8");
  const where = relative(ROOT, utilsPath);
  const normaliser = /function\s+withMinusSign\s*\([^)]*\)[^{]*\{[^}]*replace\([^)]*\)/s;

  if (!normaliser.test(utils)) {
    findings.push({
      where,
      rule: "NORMALISER",
      src: "withMinusSign(...) missing",
      fix: "restore the helper that rewrites Intl's sign to U+2212 MINUS",
    });
  }
  // `signed()` is the second half of the same guard: it formats the ABSOLUTE value and puts the
  // glyph in front of the whole amount, symbol included, because nl-NL is the one locale where
  // Intl puts the sign AFTER the symbol. It is accepted here only while it demonstrably routes
  // through the normaliser itself — otherwise a formatter could reach it and bypass U+2212.
  const signedWrapper = /function\s+signed\s*\([^)]*\)[^{]*\{[^}]*withMinusSign\(/s;
  const viaSigned = signedWrapper.test(utils);
  if (utils.includes("signed(") && !viaSigned) {
    findings.push({
      where,
      rule: "NORMALISER",
      src: "signed() does not route through withMinusSign()",
      fix: "the sign wrapper must return through the normaliser, or the formatters bypass U+2212",
    });
  }
  for (const fn of ["formatEur", "formatMoney", "formatWholeCurrency"]) {
    const body = utils.split(`export function ${fn}(`)[1]?.split("\nexport ")[0] ?? "";
    const normalised = body.includes("withMinusSign(") || (viaSigned && body.includes("signed("));
    if (!normalised) {
      findings.push({
        where,
        rule: "NORMALISER",
        src: `${fn}() does not call withMinusSign()`,
        fix: "return the formatted string through withMinusSign() so the sign glyph is U+2212",
      });
    }
  }
}

/**
 * RAW-INTL  A formatter declared OUTSIDE lib/utils.ts must normalise its own sign.
 *
 * The NORMALISER rule above names three functions and reads one file, so it could only ever be
 * green about `lib/utils.ts`. The report builder had written a fourth money formatter of its own —
 * a bare `Intl.NumberFormat` under a name that does not say "money" — and it emitted U+002D for
 * nl, en and de against U+2212 for sv and fi. Seventeen printed figures went through it, beside a
 * percentage column that used the other glyph, and the gate written for exactly that defect passed
 * every run: it was not looking outside one file.
 *
 * Read as whole-file source rather than line by line, because the constructor and its wrapper sit
 * on different lines. A per-line read is how a sibling gate missed five findings (#654).
 */
{
  // Exempt, each for a stated reason. A file added here without one is a hole, not an exception.
  const RAW_INTL_EXEMPT = new Map([
    ["src/lib/utils.ts", "the normaliser's own home — covered by NORMALISER above"],
    [
      "src/lib/money-input.ts",
      "seeds an EDITABLE field, and the parser beside it reads back what a keyboard produces; " +
        "forcing U+2212 into the input would make the field disagree with its own parser",
    ],
    [
      "src/lib/installation-region.ts",
      "a notation fingerprint of fixed positive values, compared and never shown (#1799)",
    ],
  ]);

  for (const file of walk(SRC)) {
    const rel = relative(ROOT, file).replace(/\\/g, "/");
    if (RAW_INTL_EXEMPT.has(rel)) continue;
    const src = readFileSync(file, "utf8");
    let idx = src.indexOf("new Intl.NumberFormat");
    while (idx !== -1) {
      const after = src.slice(idx, idx + 400);
      const before = src.slice(Math.max(0, idx - 200), idx);
      // `formatToParts` inspects a locale's separators; nothing it returns is displayed.
      const parts = after.indexOf(".formatToParts(");
      const plain = after.indexOf(".format(");
      const rendered = !(parts !== -1 && (plain === -1 || parts < plain));
      if (rendered && !before.includes("withMinusSign(")) {
        findings.push({
          where: `${rel}:${src.slice(0, idx).split("\n").length}`,
          rule: "RAW-INTL",
          src: "new Intl.NumberFormat(...) outside lib/utils.ts, not wrapped",
          fix: "return it through withMinusSign() — Intl's sign glyph depends on the reader's locale",
        });
      }
      idx = src.indexOf("new Intl.NumberFormat", idx + 1);
    }
  }
  for (const [file, why] of RAW_INTL_EXEMPT) rawIntlExemptions.push(`${file} — ${why}`);
}

/**
 * REPORTS-MONEY  The reports tree formats no number of its own. At all.
 *
 * RAW-INTL above lets a formatter live outside `lib/utils.ts` as long as it normalises its sign,
 * and that is the right rule for the app at large — but it is not enough here, and the measurement
 * that says so is an eight-page PDF a customer would receive. The report document had exactly such
 * a formatter: correctly wrapped, therefore green under RAW-INTL, and carrying no currency and no
 * minimum. The euro sign printed on SEVEN amounts and on none of the other two hundred, and nine
 * amounts printed a single decimal in a money column.
 *
 * A number a reader is handed on paper is money, a count or a ratio, and `lib/utils.ts` has one
 * formatter for each. So in this tree the rule is not "normalise your sign" but "do not have a
 * formatter": `formatEur`, `formatCount`, `formatDecimal`, `formatPercent`, `formatAxisLabel`.
 * `Intl.DateTimeFormat` is untouched — a date is not a quantity.
 *
 * This is the #597 shape's other half: that one keeps two lists equal, this one keeps a second list
 * from ever being written.
 */
{
  const REPORTS = join(SRC, "components", "reports");
  for (const file of walk(REPORTS)) {
    const rel = relative(ROOT, file).replace(/\\/g, "/");
    if (/\.test\.tsx?$/.test(rel)) continue;
    const src = readFileSync(file, "utf8");
    let idx = src.indexOf("new Intl.NumberFormat");
    while (idx !== -1) {
      findings.push({
        where: `${rel}:${src.slice(0, idx).split("\n").length}`,
        rule: "REPORTS-MONEY",
        src: "a number formatter of its own, inside the reports tree",
        fix: "use the shared formatter for what the figure IS — formatEur / formatCount / formatDecimal / formatPercent",
      });
      idx = src.indexOf("new Intl.NumberFormat", idx + 1);
    }
  }
}

for (const site of MAGNITUDE_ONLY.keys()) {
  if (magnitudeSeen.has(site)) continue;
  findings.push({
    rule: "MAGNITUDE-STALE",
    where: site.split("|")[0],
    src: site.split("|").slice(1).join("|"),
    fix: "the line this allowance names is gone or changed: take it off MAGNITUDE_ONLY, or re-judge the new line",
  });
}

if (findings.length) {
  console.error(`[amount-sign] ${findings.length} amount(s) where the sign is not safely carried:`);
  for (const f of findings) console.error(`  - ${f.where} [${f.rule}] ${f.src}\n      → ${f.fix}`);
  console.error(
    "\nWhy: income and expense are indistinguishable under protanopia (ΔE 2.7), so colour" +
      "\nis not a channel. See docs/rules/design-system.md.",
  );
  process.exit(1);
}
console.log("[amount-sign] every abs()-formatted amount carries its sign; sign glyphs normalised");
console.log(
  "  and no figure is assembled by hand: no currency symbol beside an interpolation, no\n" +
    "  Intl currency or compact notation, no displayed toFixed. What it cannot see is listed\n" +
    "  at the top of this file — a green run is a statement about SOURCE, not about pixels.",
);
console.log(`  RAW-INTL did not read ${rawIntlExemptions.length} file(s):`);
for (const line of rawIntlExemptions) console.log(`    - ${line}`);
console.log(`  AMOUNT-SIGN let ${MAGNITUDE_ONLY.size} magnitude-only site(s) through:`);
for (const [site, why] of MAGNITUDE_ONLY) console.log(`    - ${site.split("|")[0]} — ${why}`);
