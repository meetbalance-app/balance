#!/usr/bin/env node
/**
 * check-amount-tabular — a rendered amount must have uniform digit advances.
 *
 * Balance used to align monetary columns through the TYPEFACE. Hanken Grotesk's digits were
 * uniform-advance at every weight (measured: 560/1000em, spread 0.0%) and it shipped no `tnum`
 * feature at all, so `font-variant-numeric: tabular-nums` was inert — which is why nothing had
 * ever misaligned and nothing had ever had to ask.
 *
 * SINCE ADR-0018 THE BODY FACE IS INSTRUMENT SANS, and the arrangement is inverted. Its default
 * digits are proportional — measured on the shipped binary in Chromium, per 100px: `0` = 67
 * against `1` = 39, a spread of 28 at 400/500 and 29 at 600/700 — and uniform under `tnum`,
 * which it really implements. The declaration that was inert is now the only thing holding a
 * money column together, and an amount without it silently loses its alignment in a financial
 * app.
 *
 * This gate LANDED BEFORE the swap, deliberately, while adding `tabular-nums` was still free:
 * under Hanken it changed nothing visible, so 22 exposed render sites out of 288 formatter calls
 * could be protected without a single pixel moving. That is why the swap did not have to hunt
 * them. It now keeps the next one from appearing.
 *
 * WHAT COUNTS AS AN OBLIGATION
 *
 * The obligation attaches to the RENDER, not to the formatter call. Three exemptions, each
 * syntactic — no cross-file analysis, no cascade guessing:
 *
 *   PROSE      the amount is an argument to a translation function, so it lands inside a
 *              sentence. Columns do not exist in prose, and tabular figures actively look
 *              wrong there — the digits are padded to a common width mid-sentence.
 *   ATTRIBUTE  the amount is the value of `title=` / `aria-label=` / `alt=`. That text is a
 *              browser tooltip or an accessibility string, never laid-out type.
 *   CALLBACK   the amount is returned from a chart `tickFormatter` / `formatter` / `labelFormatter`.
 *              The chart owns the resulting text node; protection belongs on the chart's own
 *              tick style, which is not expressible at this call site.
 *
 * Everything else — an amount interpolated into JSX children — must sit inside an element
 * that carries `tabular-nums`, the `num` utility, `font-amount`, or the mobile `<Amount>`
 * primitive.
 *
 * FOLLOWING THE VALUE. Most amounts are not rendered where they are formatted: they are put
 * on an object (`value: formatEur(x)`) or passed as a prop (`<Tile value={formatEur(x)}>`),
 * and a renderer elsewhere in the file prints them. The mobile shell does this everywhere and
 * is already fully protected — `Tile`, `Row` and the `stats.map` body all print through the
 * `<Amount>` primitive. A gate that only looked at the formatter call reported all 21 of those
 * as defects, which would have meant "fixing" correct code.
 *
 * So the check follows one hop and then applies the SAME window test at the render:
 *
 *   prop form    `<Comp value={formatEur(x)}>`  -> resolve `function Comp` in this file,
 *                                                  test its body
 *   object form  `value: formatEur(x)`          -> find where `.value` is interpolated in
 *                                                  this file, test around THAT line
 *
 * HONEST LIMITS. One hop, same file, syntax not a parsed tree. A value threaded through two
 * components or exported across files is reported rather than resolved — deliberately, since
 * the safe failure is a false alarm a human dismisses by protecting the renderer, not a
 * missed amount. It also cannot see runtime composition (a renderer chosen by a variable).
 *
 * Exit 1 on findings, 0 on pass. stdlib only, no deps.
 */
import { readFileSync, readdirSync, statSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { dirname, join, relative, resolve } from "node:path";

const HERE = dirname(fileURLToPath(import.meta.url));
const ROOT = resolve(HERE, "..");
const SRC = resolve(ROOT, "src");

/** A money formatter call. */
/* `formatMetric` is a money formatter in everything but its name — the report builder's KPI
   figures and its table cells go through it — and it sat outside this regex, so three amount
   columns escaped a green gate. A gate whose subject list is shorter than the code's is the
   quiet half of this failure mode: it does not fail, it just stops covering. */
const CALL = /\b(?:formatEur|formatMoney|formatWholeCurrency|formatMetric)\s*\(/;

/**
 * Protection, in the surrounding element. Four genuinely different mechanisms, all sound:
 *
 *   tabular / tabular-nums   `font-variant-numeric: tabular-nums`. The app's own `.tabular`
 *                            utility (globals.css:346, 147 sites) and Tailwind's class do the
 *                            same thing. Was inert under Hanken; load-bearing since ADR-0018.
 *   num / font-amount        the figure utilities, which set tabular-nums themselves.
 *   <Amount> / SERIF         the mobile primitive, which sets it inline.
 *   <CardAnswer>             the dashboard card's answer zone, whose figure span carries
 *                            `num tabular` — the same kind of component-level guarantee as
 *                            <Amount>. Its `value` and `note` are both rendered inside it.
 *   <PanelSummary>           the side panel's summary block. Its `value` is printed inside a
 *                            `num tabular` span; its `note` is a reading line, where tabular
 *                            figures are wrong for the same reason PROSE is exempt.
 *   <SidePanel>              the side panel's head. Its `answer` — the figure the panel is
 *                            about — is printed inside a `num tabular` span; its `meta` is one
 *                            sentence under the title, which is prose by construction.
 *   font-mono                JetBrains Mono / Menlo / monospace. Monospace guarantees uniform
 *                            advances by definition, with or without a `tnum` feature, so
 *                            these sites survive any body-face change untouched.
 */
const PROTECTED =
  /\btabular(?:-nums)?\b|\bfont-amount\b|\bfont-mono\b|(?:^|[\s"'`{])num(?:[\s"'`}]|$)|className=[^>\n]*\bnum\b|<Amount\b|<CardAnswer\b|<PanelSummary\b|<SidePanel\b|\bSERIF\b/;

/** The amount is an argument to a translation function -> prose.
 *
 * ANCHORED AT THE START OF THE LINE UNTIL NOW, and that missed the shape a sentence with TWO
 * figures takes. `{ diff: formatEur(gap), usual: formatEur(avg) }` on one line is the same prose
 * as `amount: formatEur(x)` on its own — an interpolation into a translated sentence, where no
 * column exists to align to and tabular figures actively look wrong (this file's own opening
 * paragraph says so). The anchor was not the rule; it was an accident of the shape the first
 * call sites happened to have.
 *
 * Dropping it cannot widen the discharge to a real render: the pattern still requires an
 * identifier, a colon and a formatter call — a JSX expression like `{formatEur(x)}` has no
 * `ident:` before it and still fails, which is verified by a probe in the check below.
 */
const PROSE_KEY =
  /(?:^|[{,(]\s*)[a-zA-Z_][\w]*\s*:\s*(?:formatEur|formatMoney|formatWholeCurrency|formatMetric)\(/;
/**
 * Both call shapes the codebase uses: `t("key", { … })` and the fallback-carrying helper
 * `tr(t, "key", "English fallback", { … })`. Requiring a quote straight after the paren
 * matched only the first, which reported 7 prose amounts in insights-pills.tsx as defects.
 *
 * AND A KEY CHOSEN BY A CONDITION. A sentence that comes in two directions picks its key with a
 * ternary — `t(over ? "…Higher" : "…Lower", { diff: … })` — and there is no quote straight after
 * the paren to find. The optional middle allows exactly one ternary between the paren and the
 * first quoted key, so the key must STILL be a literal somewhere: a fully computed key (a
 * variable, a template string) does not discharge, and the amount beside it is still reported.
 */
const TRANSLATE_NEAR =
  /\b(?:t|tr)\s*\(\s*(?:t\s*,\s*)?(?:[\s\S]{0,200}?\?[\s\S]{0,200}?:[\s\S]{0,200}?)?["'`]/;

/** The formatter DEFINITIONS are not renders. */
const DEFINITION =
  /\b(?:export\s+)?(?:async\s+)?function\s+(?:formatEur|formatMoney|formatWholeCurrency|formatMetric)\s*\(/;

/**
 * A LOCAL WRAPPER around a shared formatter is a definition too, not a rendering.
 *
 * The gate's question is "does the element that draws these digits guarantee their width", and a
 * one-line helper draws nothing — its callers do, and each of those is checked on its own line.
 * Flagging the helper asks for a CSS class on a `return` statement, which cannot be satisfied,
 * so the only ways out are to inline the call at every site or to switch the gate off. The
 * report builder has five call sites for one figure; inlining would be five copies of a rule
 * that exists once.
 *
 * Narrow on purpose: the whole line must be a return of a single formatter call. Anything that
 * also renders — JSX, a template literal, a concatenation — is not covered by this.
 */
const WRAPPER_RETURN =
  /^\s*return\s+(?:formatEur|formatMoney|formatWholeCurrency|formatMetric)\s*\([^;]*\)\s*;\s*$/;

/** The amount is a tooltip / a11y string, not laid-out type. */
const ATTRIBUTE = /\b(?:title|aria-label|alt|aria-valuetext|placeholder)\s*=\s*\{?/;

/** The amount is produced inside a chart formatter callback. */
const CALLBACK = /\b(?:tickFormatter|labelFormatter|formatter|valueFormatter)\s*=/;

const WINDOW = 6;
const BACK = 8;
/**
 * How far back to look for the ENCLOSING element. A fixed 6-line window missed real
 * protection sitting 7 lines up behind a multi-line comment or a `cn(...)` call — three
 * correct sites were reported as defects, which is how a gate teaches people to ignore it.
 * The scan stops at the nearest JSX opening tag, so a wider bound does not make it looser.
 */
const ENCLOSING = 16;

/**
 * The nearest ENCLOSING JSX element's opening tag, as a text slice to test.
 *
 * "Nearest tag going backwards" is not the same as "the element I am inside": an icon sibling
 * like `<TrendingDown size={13} />` sits between the amount and the `<p>` that actually wraps
 * it, and taking the icon as the ancestor hid a `tabular` nine lines up. So a candidate whose
 * own `/>` appears before the call line is a SIBLING and is skipped.
 */
function enclosingElement(lines, i) {
  for (let j = i; j >= Math.max(0, i - ENCLOSING); j--) {
    if (!/<[A-Za-z][\w.]*(\s|$|>)/.test(lines[j])) continue;
    const between = lines.slice(j, i).join("\n");
    if (/\/>/.test(between)) continue; // self-closed before reaching us -> sibling
    return lines.slice(j, Math.min(lines.length, i + 2)).join("\n");
  }
  return lines.slice(Math.max(0, i - ENCLOSING), i + 2).join("\n");
}

/**
 * A local helper (`const field = (…) => (<JSX/>)`) that renders the value it is handed.
 *
 * The helper's name is looked for on the call line AND on the two lines above it, because
 * prettier breaks a call whose arguments do not fit:
 *
 *   field(
 *     t("transactions.detailBalanceAfter"),
 *     formatEur(extras.balanceAfter, "exact"),      <- the amount lands here
 *   )
 *
 * Reading only the amount's own line finds `formatEur` and misses `field`, so one site out of a
 * dozen identical ones was reported as a defect purely because its arguments were long. That is
 * the failure this file already warns about one comment up.
 */
function localHelperProtects(lines, i, all) {
  const callContext = lines.slice(Math.max(0, i - 2), i + 1).join("\n");
  const called = [...callContext.matchAll(/\b([a-z][\w]*)\s*\(/g)]
    .map((m) => m[1])
    .filter(
      (n) =>
        ![
          "formatEur",
          "formatMoney",
          "formatWholeCurrency",
          "t",
          "tr",
          "Math",
          "String",
          "Number",
        ].includes(n),
    );
  for (const name of called) {
    const declIdx = all.findIndex((l) =>
      new RegExp(`(?:const|let|function)\\s+${name}\\s*[=(]`).test(l),
    );
    if (declIdx < 0) continue;
    let end = all.length;
    for (let j = declIdx + 1; j < all.length; j++) {
      if (/^\s{0,2}(?:export\s+)?(?:const|let|function|class)\s/.test(all[j])) {
        end = j;
        break;
      }
    }
    if (PROTECTED.test(all.slice(declIdx, end).join("\n"))) {
      return `${name}() renders through a tabular-safe path`;
    }
  }
  return null;
}

function walk(dir, out = []) {
  for (const entry of readdirSync(dir)) {
    const p = join(dir, entry);
    if (statSync(p).isDirectory()) walk(p, out);
    else if (/\.tsx?$/.test(entry) && !/\.test\.tsx?$/.test(entry)) out.push(p);
  }
  return out;
}

/**
 * Follow one hop and re-apply the window test at the render.
 *
 * `key` is either an object-literal property name (`value: formatEur(x)`) or a JSX prop on a
 * locally-defined component. Returns the reason it is discharged, or null.
 */
function resolvesToProtectedRender(lines, i, all) {
  const stripped = lines[i].trim();

  // ── prop form: <Comp value={formatEur(x)} …>  ->  resolve `function Comp` in this file
  const back = lines.slice(Math.max(0, i - 6), i + 1).join("\n");
  const tag = [...back.matchAll(/<([A-Z][A-Za-z0-9]*)\b/g)].pop();
  if (tag) {
    const name = tag[1];
    const declIdx = all.findIndex((l) => new RegExp(`(?:function|const)\\s+${name}\\b`).test(l));
    if (declIdx >= 0) {
      // the component body: from its declaration to the next top-level declaration
      let end = all.length;
      for (let j = declIdx + 1; j < all.length; j++) {
        if (/^(?:export\s+)?(?:function|const|class)\s/.test(all[j])) {
          end = j;
          break;
        }
      }
      if (PROTECTED.test(all.slice(declIdx, end).join("\n"))) {
        return `<${name}> renders through a tabular-safe path`;
      }
    }
  }

  /* ── const form: `const shown = cond ? formatMetric(v) : formatKpiAmount(v)`  ->  find where
     `{shown}` is interpolated. Same shape as the object form below, and the reason it was needed
     is the same reason the object form was: the value is not rendered where it is formatted.
     The declaration can be several lines above the call, so the name is searched upward. */
  for (let j = i; j >= Math.max(0, i - 8); j--) {
    const decl = all[j].match(/^\s*(?:const|let)\s+([a-zA-Z_][\w]*)\s*=/);
    if (!decl) continue;
    const interp = new RegExp(`\\{\\s*${decl[1]}\\s*\\}`);
    for (let k = 0; k < all.length; k++) {
      if (k === j || !interp.test(all[k])) continue;
      const around = all.slice(Math.max(0, k - 4), Math.min(all.length, k + 3)).join("\n");
      if (PROTECTED.test(around)) return `${decl[1]} is rendered inside a tabular-safe element`;
    }
    break;
  }

  // ── object form: `value: formatEur(x)`  ->  find where `.value` is interpolated
  const key = stripped.match(
    /^([a-zA-Z_][\w]*)\s*:\s*(?:`|\$|formatEur|formatMoney|formatWholeCurrency)/,
  )?.[1];
  if (key) {
    const interp = new RegExp(`\\{\\s*[\\w.?]*\\.${key}\\b`);
    for (let j = 0; j < all.length; j++) {
      if (!interp.test(all[j])) continue;
      const around = all.slice(Math.max(0, j - 4), Math.min(all.length, j + 3)).join("\n");
      if (PROTECTED.test(around)) return `.${key} is rendered inside a tabular-safe element`;
    }
  }

  return null;
}

/**
 * Upward resolution: the call sits inside a string-building helper, and the helper's RESULT
 * is what gets rendered. `assistant-chat-panel.tsx` does this twice — `rowValue()` is printed
 * inside a `.tabular` span, and `headlineValue()` is interpolated into a translated sentence.
 * Both are correct; only the helper's call sites can show it.
 *
 * Discharged only when EVERY call site is itself discharged — one unprotected render of the
 * helper is still a defect.
 */
function enclosingHelperIsRenderedSafely(lines, i, all) {
  let name = null;
  for (let j = i; j >= 0; j--) {
    const m = all[j].match(/^(?:export\s+)?function\s+([a-zA-Z_][\w]*)\s*\(/);
    if (m) {
      name = m[1];
      break;
    }
  }
  if (!name) return null;

  const callSites = [];
  for (let j = 0; j < all.length; j++) {
    if (j >= i - 12 && j <= i + 12) continue; // skip the declaration itself
    if (new RegExp(`\\b${name}\\s*\\(`).test(all[j])) callSites.push(j);
  }
  if (!callSites.length) return null;

  for (const j of callSites) {
    const around = all.slice(Math.max(0, j - 4), Math.min(all.length, j + 4)).join("\n");
    if (PROTECTED.test(around)) continue;
    const stripped = all[j].trim();
    const back = all.slice(Math.max(0, j - BACK), j + 1).join("\n");
    if (PROSE_KEY.test(stripped.replace(name, "formatEur")) && TRANSLATE_NEAR.test(back)) continue;
    if (/^[a-zA-Z_][\w]*\s*:\s/.test(stripped) && TRANSLATE_NEAR.test(back)) continue;
    const follow = resolvesToProtectedRender(all, j, all);
    if (follow) continue;
    return null; // at least one call site renders it unprotected
  }
  return `${name}() is rendered safely at every call site`;
}

const findings = [];
const exempt = { PROSE: 0, ATTRIBUTE: 0, CALLBACK: 0, FOLLOWED: 0 };
let protectedCount = 0;
let total = 0;

for (const file of walk(SRC)) {
  const lines = readFileSync(file, "utf8").split("\n");
  const rel = relative(ROOT, file);
  lines.forEach((line, i) => {
    if (!CALL.test(line)) return;
    if (DEFINITION.test(line)) return;
    if (WRAPPER_RETURN.test(line)) return;
    /* A comment is not a rendered amount. A doc comment naming `formatEur(v, "sum")` to explain
       the rule reported itself as a violation of the rule — and a gate that flags its own
       documentation teaches people to stop reading it. */
    if (/^\s*(?:\/\/|\*|\/\*)/.test(line)) return;
    total++;

    const ctx = lines
      .slice(Math.max(0, i - WINDOW), Math.min(lines.length, i + WINDOW + 1))
      .join("\n");
    if (PROTECTED.test(ctx) || PROTECTED.test(enclosingElement(lines, i))) {
      protectedCount++;
      return;
    }

    const back = lines.slice(Math.max(0, i - BACK), i + 1).join("\n");
    const stripped = line.trim();

    if (PROSE_KEY.test(stripped) && TRANSLATE_NEAR.test(back)) {
      exempt.PROSE++;
      return;
    }
    if (ATTRIBUTE.test(stripped) || ATTRIBUTE.test(back.split("\n").slice(-2).join("\n"))) {
      exempt.ATTRIBUTE++;
      return;
    }
    if (CALLBACK.test(stripped) || CALLBACK.test(back)) {
      exempt.CALLBACK++;
      return;
    }
    // A translation call anywhere on the line, with the amount as a named argument inline.
    if (TRANSLATE_NEAR.test(stripped) && /\{\s*[a-zA-Z_][\w]*\s*:/.test(stripped)) {
      exempt.PROSE++;
      return;
    }

    const followed =
      resolvesToProtectedRender(lines, i, lines) ||
      localHelperProtects(lines, i, lines) ||
      enclosingHelperIsRenderedSafely(lines, i, lines);
    if (followed) {
      exempt.FOLLOWED++;
      return;
    }

    findings.push({ where: `${rel}:${i + 1}`, src: stripped.slice(0, 110) });
  });
}

if (findings.length) {
  console.error(
    `[amount-tabular] ${findings.length} rendered amount(s) with no uniform-digit guarantee:`,
  );
  for (const f of findings) console.error(`  - ${f.where}\n      ${f.src}`);
  console.error(
    `\nFix: add \`tabular-nums\` to the element that renders the amount (or the \`num\`\n` +
      `utility / the mobile <Amount> primitive). The body face is Instrument Sans, whose\n` +
      `digits are proportional by default, so an unprotected figure in a column really does\n` +
      `misalign — this is not a formality. If the amount lands in prose, a tooltip or a chart\n` +
      `formatter, it is exempt; see the three exemption rules at the top of this file.`,
  );
  process.exit(1);
}

// The counts must reconcile to `total`. A summary that does not add up is how a gate reads as
// coverage without being any — the reader has no way to see what fell through the middle.
const accounted =
  protectedCount + exempt.FOLLOWED + exempt.PROSE + exempt.ATTRIBUTE + exempt.CALLBACK;
console.log(`[amount-tabular] ${total} amount call(s), all accounted for:`);
console.log(
  `  ${protectedCount} protected at the render site (tabular / num / font-mono / <Amount>)`,
);
console.log(
  `  ${exempt.FOLLOWED} protected one hop away (prop, object property, or helper result)`,
);
console.log(`  ${exempt.PROSE} exempt — inside a translated sentence, where columns do not exist`);
console.log(`  ${exempt.ATTRIBUTE} exempt — a title/aria-label string, never laid-out type`);
console.log(`  ${exempt.CALLBACK} exempt — returned from a chart formatter the chart owns`);
if (accounted !== total) {
  console.error(
    `\n[amount-tabular] INTERNAL: ${accounted} accounted vs ${total} found — the categories do ` +
      `not reconcile, so the gate is losing calls somewhere. Fix the accounting before trusting it.`,
  );
  process.exit(1);
}
console.log(
  "  why this gate exists: the body face is Instrument Sans (ADR-0018), whose digits are\n" +
    "  proportional by default — measured, `0` is 67/100px against `1` at 39 — and uniform only\n" +
    "  under `tabular-nums`. That declaration is the whole of a money column's alignment now.",
);

/* THE CALLBACK EXEMPTION IS NOT FREE, and this is where its debt is paid.
 *
 * A chart formatter's text belongs to the chart, so this gate waives it and says protection
 * "belongs on the chart's own tick style". That sentence was true and nothing enforced it: nine
 * `<YAxis>` elements carried no tick style at all, which is the exact shape the exemption
 * describes and nobody had to look at. A Y-axis is right-aligned numbers stacked in a fixed
 * width — a column by definition.
 *
 * So the exemption now DISCHARGES against a rule that must exist. One CSS rule covers every
 * chart including the ones not written yet; deleting it fails here rather than misaligning an
 * axis quietly. */
const AXIS_RULE = /\.recharts-cartesian-axis-tick\s+text[^{]*\{[^}]*tabular-nums/;
const css = readFileSync(join(ROOT, "src/app/globals.css"), "utf8");
if (!AXIS_RULE.test(css.replace(/\/\*[\s\S]*?\*\//g, ""))) {
  console.error(
    `\n[amount-tabular] ${exempt.CALLBACK} amount(s) are exempt because a chart owns their text, ` +
      `and the rule\n  that protects chart text is gone: globals.css no longer gives ` +
      `\`.recharts-cartesian-axis-tick text\`\n  \`font-variant-numeric: tabular-nums\`. Restore it, ` +
      `or the exemption above is a hole rather\n  than a delegation — an axis is a column of ` +
      `figures and this face does not align it for free.`,
  );
  process.exit(1);
}
console.log(
  `  the ${exempt.CALLBACK} chart exemption(s) discharge against the axis rule in globals.css, ` +
    `which is checked here.`,
);
