#!/usr/bin/env node
/**
 * i18n translation script.
 *
 * Fills missing translation keys per target language based on the EN source and
 * regenerates messages/index.ts. Existing (manually refined) translations are
 * left untouched — only missing keys are added.
 *
 * Usage:
 *   node scripts/i18n-translate.mjs              # fill every target language
 *   node scripts/i18n-translate.mjs --locales=de,fr
 *   node scripts/i18n-translate.mjs --check      # CI: fail on missing keys (no API call)
 *
 * ONE TRANSLATOR, AND IT IS AN LLM. DeepL was the preferred engine for a year and its quota ran
 * out; the owner took it out entirely on 8 September 2026. The key comes from `backend/.env` — the
 * app's own assistant key, which the owner has ruled IS the translation key — and an explicit
 * `LLM_TRANSLATE_PROVIDER` + `LLM_TRANSLATE_API_KEY` still wins for a one-off run. Both live in
 * `lib/llm-translate.mjs`, shared with the assistant-lexicon script.
 *
 * ONE ENGINE ALSO MEANS ONE FAILURE TO EXPLAIN. The old chain reported which of two engines
 * produced a string and retried on the other, and its two paths had to be kept in step through
 * every retry below. There is now one path.
 */

import { createHash } from "node:crypto";
import { readFileSync, writeFileSync, existsSync, readdirSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { dirname, join } from "node:path";

import {
  addressRegister,
  disagreesWithFile,
  foreignLetters,
  formalAddress,
  wordCounts,
} from "./lib/i18n-spelling.mjs";
import {
  LANGUAGE_NAMES,
  describeTranslator,
  llmChatJson,
  loadLlmConfig,
  sameNumericKeys,
  stripCodeFence,
} from "./lib/llm-translate.mjs";

const __dirname = dirname(fileURLToPath(import.meta.url));
const ROOT = join(__dirname, "..");
const I18N_DIR = join(ROOT, "src", "lib", "i18n");
const MESSAGES_DIR = join(I18N_DIR, "messages");
const LOCALES_FILE = join(I18N_DIR, "locales.ts");
const INDEX_FILE = join(MESSAGES_DIR, "index.ts");
const SOURCE_LOCALE = "en";

// Locales that are maintained BY HAND in natural, native language and must NEVER be
// machine-translated. Dutch (nl) is one of Balance's biggest markets, so its copy is
// written by a human (or an AI writing native Dutch), not DeepL'd from English. These
// are still validated for completeness by `--check` (so the i18n gate enforces that
// every key has a hand-written translation), but the translate run skips them.
const HAND_MAINTAINED_LOCALES = new Set(["nl"]);

/**
 * THE PROVENANCE TRAIL. `source-hashes.json` records, per key, the hash of the ENGLISH text a
 * translation was filled from — `sha256(source).slice(0, 12)`, which is the shape #495 settled.
 *
 * WHY IT IS NEEDED AT ALL, and #464 is the reason: `buildFromSource` above fills a key only when
 * the existing value is null, so repairing an English string reaches no other file and no rerun of
 * this script ever will. Twenty locales kept a translation of an English wording that no longer
 * exists, and nothing anywhere could tell a translation of today's source from a translation of a
 * sentence three revisions old. The hash is that difference, written down at the moment the value
 * is filled.
 *
 * ONLY WHAT IS MEASURED GETS WRITTEN. A run records the keys it filled, in this run, from this
 * source. A key with no entry means "provenance predates the trail", which is true; backfilling
 * every key with today's hash would assert something nobody measured. `began` says when the trail
 * started, so an empty file and a lost file are not the same picture.
 *
 * NO DETECTOR HERE. The check that compares a recorded hash against today's English is separate
 * work; this only keeps the record honest.
 */
// OUTSIDE `messages/`, and that is the whole reason it moved. In that directory every `.json` file
// means "this is a language", and two independent readers proved it on the same day: the labels test
// counted the trail as a 23rd locale, and `check_docs_claims.py` reported README as wrong about 22
// languages because of it. Both were repaired — and repairing readers is the wrong end of a
// directory whose convention is the trap. One level up it is the only JSON there and nothing can
// mistake it for a locale. It cost four keys to move; in a month it would have been a migration.
const TRAIL_FILE = join(I18N_DIR, "source-hashes.json");

function sourceHash(text) {
  return createHash("sha256").update(String(text)).digest("hex").slice(0, 12);
}

function readTrail() {
  if (!existsSync(TRAIL_FILE)) {
    return { began: new Date().toISOString().slice(0, 10), entries: {} };
  }
  const parsed = JSON.parse(readFileSync(TRAIL_FILE, "utf8"));
  return { began: parsed.began, entries: parsed.entries ?? {} };
}

function writeTrail(trail) {
  const entries = Object.fromEntries(
    Object.entries(trail.entries).sort(([a], [b]) => (a < b ? -1 : 1)),
  );
  writeFileSync(TRAIL_FILE, JSON.stringify({ began: trail.began, entries }, null, 2) + "\n");
}

function parseArgs(argv) {
  const args = { check: false, locales: null };
  for (const a of argv) {
    if (a === "--check") args.check = true;
    else if (a.startsWith("--locales=")) {
      args.locales = a
        .slice("--locales=".length)
        .split(",")
        .map((s) => s.trim())
        .filter(Boolean);
    }
  }
  return args;
}

/** Reads LOCALE_META keys from locales.ts (the canonical language list). */
function readAllLocales() {
  const src = readFileSync(LOCALES_FILE, "utf8");
  const block = src.match(/LOCALE_META[^{]*{([\s\S]*?)\n};/);
  if (!block) throw new Error("Could not find LOCALE_META in locales.ts");
  return [...block[1].matchAll(/^\s*([a-z]{2}):/gm)].map((m) => m[1]);
}

function readJson(path) {
  return JSON.parse(readFileSync(path, "utf8"));
}

function localePath(locale) {
  return join(MESSAGES_DIR, `${locale}.json`);
}

/** Flat key->string map; arrays are expanded per index. */
function flatten(obj, prefix = "", out = {}) {
  for (const [k, v] of Object.entries(obj)) {
    const key = prefix ? `${prefix}.${k}` : k;
    if (Array.isArray(v)) {
      v.forEach((item, i) => {
        out[`${key}[${i}]`] = item;
      });
    } else if (v && typeof v === "object") {
      flatten(v, key, out);
    } else {
      out[key] = v;
    }
  }
  return out;
}

/** Deep clone with the same structure as the source, values taken from `pick`. */
function buildFromSource(source, existing) {
  if (Array.isArray(source)) {
    return source.map((item, i) => {
      const ex = Array.isArray(existing) ? existing[i] : undefined;
      return typeof item === "object" && item !== null ? buildFromSource(item, ex) : (ex ?? null);
    });
  }
  if (source && typeof source === "object") {
    const out = {};
    for (const [k, v] of Object.entries(source)) {
      const ex = existing && typeof existing === "object" ? existing[k] : undefined;
      out[k] = typeof v === "object" && v !== null ? buildFromSource(v, ex) : (ex ?? null);
    }
    return out;
  }
  return existing ?? null;
}

/** Collects the key paths whose value is still missing (null). */
function collectMissing(obj, sourceFlat, prefix = "", out = []) {
  for (const [k, v] of Object.entries(obj)) {
    const key = prefix ? `${prefix}.${k}` : k;
    if (Array.isArray(v)) {
      v.forEach((item, i) => {
        if (item === null) out.push(`${key}[${i}]`);
      });
    } else if (v && typeof v === "object") {
      collectMissing(v, sourceFlat, key, out);
    } else if (v === null) {
      out.push(key);
    }
  }
  return out;
}

function setByPath(obj, path, value) {
  const arrMatch = path.match(/^(.*)\[(\d+)\]$/);
  if (arrMatch) {
    const [, base, idx] = arrMatch;
    const arr = getByPath(obj, base);
    arr[Number(idx)] = value;
    return;
  }
  const parts = path.split(".");
  let node = obj;
  for (let i = 0; i < parts.length - 1; i++) node = node[parts[i]];
  node[parts[parts.length - 1]] = value;
}

function getByPath(obj, path) {
  return path.split(".").reduce((n, p) => n[p], obj);
}

// ── the translator ─────────────────────────────────────────────────────────
// One engine, and it is the same LLM the app already uses for its assistant. DeepL was preferred
// for a year and its quota ran out; the owner took it out on 8 September 2026. The config and the
// HTTP calls live in `lib/llm-translate.mjs`, which the assistant-lexicon script shares.

/**
 * A placeholder must keep the space in FRONT of it, whatever the translator did.
 *
 * Both engines lose it. DeepL joins the `<x>` tag to the previous word; the LLM reads `{period}`
 * as a word and glues it to its neighbour. The braces come back intact either way, so a check on
 * the placeholder SET sees nothing wrong, and nothing renders differently until a value is
 * interpolated — which is how 124 strings across twenty languages got here unnoticed.
 *
 * A letter AFTER a placeholder is a case ending (Finnish, Estonian, Hungarian, Latvian) and is
 * left alone. So is anything English itself glues: `{count}x` is a shape the source chose.
 */
function gluedPlaceholders(text) {
  const hits = [];
  const re = /\{(\w+)\}/g;
  let m;
  while ((m = re.exec(text)) !== null) {
    if (m.index > 0 && /\p{L}/u.test(text[m.index - 1])) hits.push(m[0]);
  }
  return hits;
}

/** Indexes of translations that broke a placeholder the source kept whole. */
function brokenIndexes(sources, translations) {
  const bad = [];
  translations.forEach((out, i) => {
    if (typeof out !== "string") return bad.push(i);
    if (gluedPlaceholders(sources[i]).length > 0) return; // the source glues it too
    if (gluedPlaceholders(out).length > 0) bad.push(i);
  });
  return bad;
}

async function llmTranslate(texts, locale, cfg) {
  const lang = LANGUAGE_NAMES[locale] || locale;
  // THE TWO INSTRUCTIONS AFTER THE PLACEHOLDER RULE ARE PAID FOR, each by a defect this
  // translator produced and every gate beside it passed.
  //
  //   The product name, and it has now been paid for in BOTH directions. `Balance` is also an
  //   ordinary word in this app's own domain, so the translator treated it as one: 55 strings
  //   across 19 locales renamed the product, and
  //   Bulgarian called it `Балансът`, `Баланса` and `Балансът` in the same file that says
  //   `Balance` 43 times (#568). The instruction has to say BOTH halves — keep the name, and
  //   translate the ordinary noun — or it trades one defect for the opposite one. It did, on
  //   30 aug 2026: the instruction as first written made `accountsPanel.balanceAsOf` ("Balance
  //   date") come back as the PRODUCT in all twenty locales — "Дата на Balance", "Fecha de
  //   Balance", "Balance-Datum" — because a UI label's leading capital looks like a proper noun.
  //   Hence the sentence-case clause below. The other fifteen "Balance …" labels are NOT
  //   re-translated on that finding: three of them really are the product, and the rest were
  //   never measured (#756 says why the sample cannot be extrapolated).
  //
  //   The language itself. A Bulgarian batch came back with Russian orthography — `по состояние`
  //   where Bulgarian writes `състояние`, a Russian imperative, a Russian participle (#566). Same
  //   script, so the foreign-script check saw nothing.
  //
  //   `dark` / `light`. On the chart cards these name PARTS OF A BAR — the dark head of a stem is
  //   the share income paid for — never a colour theme. Left to itself the translator read it as
  //   dark MODE: French `le thème sombre est hors du forfait` on `moneyFlow.drawerTitle`, which
  //   tells a reader their dark theme is outside their plan. Measured the same day as the `post`
  //   defect below, on the same string, which is how one cryptic label produced two.
  //
  //   `bill` and `stock`, added after a sweep measured the shape of the defect (#756). It goes
  //   wrong where the NON-financial sense is the ordinary one in everyday language: `bill` came
  //   back as a legislative bill in all four locales checked — German readers were told about
  //   "Anstehende Gesetzesvorlagen" where their standing charges belong — and `stock` as
  //   "Porcentaje" (percentage) and "Andel" (a portion). The high-frequency finance words held:
  //   `account` was right in 12 of 12, `charge`, `credit`, `close`, `current` and `share` all
  //   0 wrong. So this list is not "every ambiguous word" but the ones where ordinary usage pulls
  //   the other way.
  //
  //   `post`. This app's Money-flow card calls one category's total for a period a POST, and
  //   `docs/help/money-in-and-out.md` defines it that way. Every translator read it as the
  //   social-media sense instead: French `publications`, Spanish `publicaciones`, Swedish
  //   `inlägg`, German `Beiträge` — measured 30 August 2026 across `moneyFlow.drawerTrigger` and
  //   `moneyFlow.drawerTitle`, so the drawer had been telling four locales how many PUBLICATIONS
  //   their income no longer covered. Two sibling strings escaped it (`answerLabelLargest`,
  //   `readingDominant`) because the word sat beside "spending" and the context carried them —
  //   which is the whole reason this has to be said rather than left to context.
  //
  // Neither instruction reaches the DeepL path, which takes no prompt. That is why
  // `check_brand_name.py` and `i18n-cyrillic-spelling.test.ts` exist behind this: an instruction
  // is a request, and a gate is the thing that holds.
  const system =
    `You are a professional UI localizer for a personal-finance web app. ` +
    `Translate each English string into ${lang}. Keep translations concise and ` +
    `natural for buttons, labels and short sentences. Preserve placeholders such ` +
    `as {amount}, {count}, {month} EXACTLY — never translate or reorder the text ` +
    `inside braces. Preserve any HTML tags. ` +
    `The app is called Balance: where "Balance" names the PRODUCT, keep it exactly as ` +
    `"Balance" — never translate, inflect or decline it. Where "balance" is the ordinary ` +
    `noun (a bank balance, a balance sheet), translate it normally — INCLUDING at the start of ` +
    `a short label, where the capital is only sentence case: "Balance date", "Balance check", ` +
    `"Balance after" are all the ordinary noun and must be translated ("Saldo-Datum", not ` +
    `"Balance-Datum"). It names the product only where a sentence has it DOING something ` +
    `("Balance never deletes transactions", "Balance uses Enable Banking"). ` +
    `A "bill" here is a recurring charge that falls due — a utility bill, a subscription — never ` +
    `a draft law: not "Gesetzesvorlage", "projet de loi", "proyecto de ley" or "lagförslag". ` +
    `A "stock" is a holding in a company (a share of stock), never inventory and never a ` +
    `percentage. ` +
    `On this app's chart labels, "dark" and "light" name PARTS OF A BAR — the dark head of a ` +
    `stem is the share paid out of income — never a colour theme or a dark mode. ` +
    `In this app a "post" is an accounting line item — one spending category's total for a ` +
    `period. Never the social-media sense: not "publication", "publicación", "inlägg" or ` +
    `"Beitrag". Use your language's ordinary word for a spending item or expense entry. ` +
    `Write in ${lang} only — never in a related language that shares its script. ` +
    // The register, where the owner has decided one (#829). `de.json` stood at 213 formal values
    // against 90 informal because nothing ever asked: English has no T-V distinction, so the
    // translator picks, and it picked differently on different days. The gate behind this
    // (i18n-address-form.test.ts) is what holds — an instruction is a request.
    (addressRegister(locale)
      ? `Address the reader informally throughout, as "${addressRegister(locale)}" — never the ` +
        `formal form, in any string, including buttons, hints and error messages. `
      : ``) +
    // MEASURED, 8 September 2026: German came back as `„Bereit zum Zuweisen"` — a typographic
    // opening quote closed with a straight ASCII one, which ends the JSON string three words
    // early. Both attempts produced it, so the run died on `de` and took nineteen other locales
    // with it. The English source has no quotes at all; German convention adds them round a UI
    // term. A translation does not need a quotation mark to be right, so the cheapest repair is
    // to ask for none.
    `Never write a double quote of any shape — straight, curly or German — inside a translated ` +
    `string, not around a button name, a term or anything else. Your reply must parse as JSON. ` +
    `Return ONLY a JSON object with the ` +
    `same numeric keys mapping to the translated strings.`;
  const out = [];
  // Twenty, not fifty: Romanian failed every attempt at forty strings with one dropped (#1928).
  const BATCH = 20;
  for (let i = 0; i < texts.length; i += BATCH) {
    const chunk = texts.slice(i, i + BATCH);
    const obj = {};
    chunk.forEach((t, j) => {
      obj[String(j)] = t;
    });
    let parsed = null;
    // THREE ATTEMPTS, AND THE RETRIES SAY WHY. Measured 8 September: `lt` failed twice in a row on
    // a run and then came back clean on the very next one — the reply is not deterministic, and two
    // identical asks are not two chances at a different answer. The retry now carries the
    // correction, and a third attempt costs one request against losing every locale after this one.
    for (let attempt = 0; attempt < 3 && !parsed; attempt++) {
      const ask =
        attempt === 0
          ? system
          : `${system} Your previous reply did not parse as JSON. The usual cause is a quotation ` +
            `mark inside a value. Send plain JSON, no code fence, no quotation marks inside any string.`;
      const raw = await llmChatJson(cfg, ask, JSON.stringify(obj));
      try {
        parsed = JSON.parse(stripCodeFence(raw));
      } catch {
        parsed = null;
      }
      // A reply that dropped or added a string is shifted, not partly right (`sameNumericKeys`).
      if (parsed && !sameNumericKeys(parsed, chunk.length)) parsed = null;
    }
    if (!parsed) {
      // NAME THE COMMONEST CAUSE. "non-JSON" sent the last reader to the network layer; it was a
      // stray `"` inside a translated string, three lines into an otherwise perfect object.
      throw new Error(
        `LLM returned non-JSON or a shifted batch for ${locale} — usually an unescaped double quote inside a ` +
          `translated string. Fill this locale by hand, or reword the English source.`,
      );
    }
    chunk.forEach((_, j) => {
      const v = parsed[String(j)];
      out.push(typeof v === "string" ? v : texts[i + j]);
    });
    if (i + BATCH < texts.length) await new Promise((r) => setTimeout(r, 300));
  }
  return out;
}

function regenerateIndex(locales) {
  const src = readFileSync(INDEX_FILE, "utf8");
  // Only the source/fallback locale is statically imported (needed for first
  // paint + fallback). Every other locale becomes a lazy import() in LOADERS so
  // the full dictionary set stays out of the initial bundle.
  const imports = `import ${SOURCE_LOCALE} from "./${SOURCE_LOCALE}.json";`;
  const map = locales
    .filter((l) => l !== SOURCE_LOCALE)
    .map((l) => `  ${l}: () => import("./${l}.json"),`)
    .join("\n");
  let next = src.replace(
    /(\/\/ i18n:messages:imports[^\n]*\n)[\s\S]*?(\n\/\/ \/i18n:messages:imports)/,
    `$1${imports}$2`,
  );
  next = next.replace(
    /(\/\/ i18n:messages:map[^\n]*\n)[\s\S]*?(\n\s*\/\/ \/i18n:messages:map)/,
    `$1${map}$2`,
  );
  if (next !== src) {
    writeFileSync(INDEX_FILE, next);
    return true;
  }
  return false;
}

// Locales whose primary script is not Latin. Everything else is Latin (with diacritics).
const CYRILLIC_LOCALES = new Set(["bg"]);
const GREEK_LOCALES = new Set(["el"]);

/**
 * Foreign-script glyphs spliced into a value — DeepL/LLM mojibake that passes the
 * key-presence check but renders as garbled text (e.g. Georgian letters inside a German
 * word, CJK inside Bulgarian, a Cyrillic homoglyph inside a Czech word). Latin, combining
 * marks, punctuation, currency and math/arrow/symbol blocks are allowed everywhere; Greek
 * only in Greek locales and Cyrillic only in Cyrillic locales.
 */
/** The sorted set of `{name}` placeholders in a value — a set, so a name used twice counts once. */
function placeholderSet(value) {
  return new Set([...String(value).matchAll(/\{(\w+)\}/g)].map((m) => m[1]).sort());
}

function foreignScriptChars(locale, str) {
  const bad = [];
  for (const ch of str) {
    const cp = ch.codePointAt(0);
    if (cp <= 0x024f) continue; // ASCII + Latin-1/Extended-A/B
    if (cp >= 0x0300 && cp <= 0x036f) continue; // combining diacritics
    if (cp >= 0x1e00 && cp <= 0x1eff) continue; // Latin Extended Additional
    if (cp >= 0x2000 && cp <= 0x206f) continue; // general punctuation (— … curly quotes)
    if (cp >= 0x20a0 && cp <= 0x20cf) continue; // currency symbols
    if (cp >= 0x2190 && cp <= 0x23ff) continue; // arrows + math + technical (→ ≈ ≥ −)
    if (cp >= 0x25a0 && cp <= 0x27bf) continue; // shapes + dingbats (• ✓ ✗)
    if (cp >= 0x2600 && cp <= 0x26ff) continue; // misc symbols
    if (cp === 0x00a0 || cp === 0x2122) continue; // NBSP, ™
    const isGreek = (cp >= 0x0370 && cp <= 0x03ff) || (cp >= 0x1f00 && cp <= 0x1fff);
    const isCyrillic = cp >= 0x0400 && cp <= 0x052f;
    if (isGreek && GREEK_LOCALES.has(locale)) continue;
    if (isCyrillic && CYRILLIC_LOCALES.has(locale)) continue;
    bad.push(`${ch} U+${cp.toString(16).toUpperCase().padStart(4, "0")}`);
  }
  return bad;
}

async function main() {
  const args = parseArgs(process.argv.slice(2));
  const allLocales = readAllLocales();
  const source = readJson(localePath(SOURCE_LOCALE));
  const sourceFlat = flatten(source);

  const targets = (args.locales ?? allLocales).filter((l) => l !== SOURCE_LOCALE);

  if (args.check) {
    let problems = 0;
    // Scan the source too, so a foreign glyph in en.json is caught as well.
    for (const locale of [SOURCE_LOCALE, ...targets]) {
      if (!existsSync(localePath(locale))) continue; // no file yet = ok (fallback)
      const targetFlat = flatten(readJson(localePath(locale)));
      let missing = [];
      let extra = [];
      if (locale !== SOURCE_LOCALE) {
        const merged = buildFromSource(source, readJson(localePath(locale)));
        missing = collectMissing(merged, sourceFlat);
        // Extra keys that don't exist in the source:
        extra = Object.keys(targetFlat).filter((k) => !(k in sourceFlat));
      }
      // Charset guard: foreign-script glyphs / homoglyph mojibake spliced into a value.
      const foreign = [];
      // PLACEHOLDER PARITY PER TRANSLATION (#1029). Until 19 September 2026 nothing automatic
      // compared the `{var}` SET of a translation with its English: `check-i18n-placeholders.mjs`
      // reads en.json against the TSX call sites and never opens a locale, and the glue check
      // only asks about the letter in front of one. A translation that dropped `{amount}` was
      // complete, well-formed and printed a sentence with no amount in it — and that is the
      // first thing a non-English reader would see. The sets must be equal, with ONE exception:
      // a SINGULAR (a key with a `_plural` sibling) may say "one account" without `{count}`,
      // because the count is one by definition — six hand-written or fluent singulars did
      // exactly that when this was measured (nl, fi). Repetition is not a difference: a
      // placeholder used twice interpolates twice.
      const placeholders = [];
      for (const [k, v] of Object.entries(targetFlat)) {
        if (typeof v !== "string") continue;
        const bad = foreignScriptChars(locale, v);
        if (bad.length) foreign.push(`${k}: ${bad.join(" ")}`);
        if (locale === SOURCE_LOCALE || typeof sourceFlat[k] !== "string") continue;
        const wanted = placeholderSet(sourceFlat[k]);
        const got = placeholderSet(v);
        if (`${k}_plural` in sourceFlat) {
          wanted.delete("count");
          got.delete("count");
        }
        if ([...wanted].join(",") !== [...got].join(",")) {
          placeholders.push(`${k}: en {${[...wanted].join(",")}} vs {${[...got].join(",")}}`);
        }
      }
      if (missing.length || extra.length || foreign.length || placeholders.length) {
        problems++;
        console.error(
          `✗ ${locale}: ${missing.length} missing, ${extra.length} extra, ${foreign.length} foreign-script, ${placeholders.length} placeholder-set`,
        );
        for (const k of missing.slice(0, 10)) console.error(`    missing: ${k}`);
        for (const k of extra.slice(0, 10)) console.error(`    extra: ${k}`);
        for (const f of foreign.slice(0, 10)) console.error(`    foreign-script: ${f}`);
        for (const f of placeholders.slice(0, 10)) console.error(`    placeholder-set: ${f}`);
      } else {
        console.log(`✓ ${locale}: complete`);
      }
    }
    if (problems) {
      console.error(`\n${problems} language(s) incomplete.`);
      process.exit(1);
    }
    // WHAT "COMPLETE" MEANS, SAID OUT LOUD (#637). This check tests key parity and script
    // ranges. It does NOT test whether a translation still says what today's English says — a
    // fluent translation of a sentence nobody writes any more is complete, well-formed and wrong,
    // and that is exactly how twenty locales kept the old wording of `accountsPanel.balanceHint`
    // through a green run: this line said "complete" and was read as "correct".
    //
    // The check that DOES measure it is `scripts/check_locale_source_drift.py`, and it reaches
    // only the keys on the provenance trail. Both numbers are computed rather than written down,
    // because a hard-coded reach is the same defect one level up.
    const trailKeys = Object.keys(readTrail().entries);
    const covered = trailKeys.filter((k) => k in sourceFlat).length;
    const total = Object.keys(sourceFlat).length;
    const pct = total ? ((covered / total) * 100).toFixed(1) : "0.0";
    console.log(
      "All loaded languages are complete — key parity, script ranges and placeholder sets.",
    );
    console.log(
      `NOT measured here: whether a translation still matches today's English. ` +
        `\`scripts/check_locale_source_drift.py\` measures that, over ${covered} of ${total} ` +
        `key(s) (${pct}%) — the ones on the provenance trail, which can only grow when a value is ` +
        `filled. \`scripts/check_en_source_moved.py\` covers the rest from the other side: it ` +
        `records what en.json SAID at the last reconciliation, so an English sentence that moves ` +
        `under its translations is named whether or not the key is on the trail (#637).`,
    );
    return;
  }

  const llmCfg = loadLlmConfig();
  // The provider and the model, never the key. A build log is a place a key must not reach.
  if (llmCfg) console.log(`(translating via ${describeTranslator(llmCfg)})`);
  if (!llmCfg) {
    console.log(
      "(no translator: set ASSISTANT_API_KEY_ANTHROPIC or ASSISTANT_API_KEY_OPENAI in " +
        "backend/.env, or LLM_TRANSLATE_PROVIDER + LLM_TRANSLATE_API_KEY — " +
        "will only report missing keys to fill by hand)",
    );
  }
  const writtenLocales = new Set([SOURCE_LOCALE]);
  // Read once, written once: several locales fill the same key from the same English source,
  // so the entry is identical whichever of them got there first.
  const trail = readTrail();
  let trailWrites = 0;
  // Pre-existing files count toward index regeneration regardless.
  for (const f of readdirSync(MESSAGES_DIR)) {
    const m = f.match(/^([a-z]{2})\.json$/);
    if (m) writtenLocales.add(m[1]);
  }

  for (const locale of targets) {
    const existing = existsSync(localePath(locale)) ? readJson(localePath(locale)) : {};
    const merged = buildFromSource(source, existing);
    const missing = collectMissing(merged, sourceFlat);

    // Hand-maintained locales (e.g. Dutch) are NEVER machine-translated. Don't overwrite
    // their file; just report which keys still need a native translation by hand so the
    // i18n:check gate can be satisfied with proper, human-quality copy.
    if (HAND_MAINTAINED_LOCALES.has(locale)) {
      if (missing.length) {
        console.log(
          `✎ ${locale} is hand-maintained (native) — NOT translated. ${missing.length} key(s) still need a manual translation:`,
        );
        for (const k of missing.slice(0, 100))
          console.log(`    ${k}  ⇐  ${JSON.stringify(sourceFlat[k])}`);
      } else {
        console.log(`✓ ${locale} is hand-maintained and complete.`);
      }
      continue;
    }

    if (missing.length === 0) {
      if (existsSync(localePath(locale))) {
        writeFileSync(localePath(locale), JSON.stringify(merged, null, 2) + "\n");
        writtenLocales.add(locale);
      }
      console.log(`✓ ${locale}: nothing to translate`);
      continue;
    }

    const sources = missing.map((k) => sourceFlat[k]);
    console.log(`→ ${locale}: ${missing.length} keys to translate…`);

    if (!llmCfg) {
      console.warn(`– ${locale}: ${missing.length} keys missing (no translator configured)`);
      continue;
    }
    const translations = await llmTranslate(sources, locale, llmCfg);

    /* ONE RETRY, THEN REFUSE. A translation that has eaten the space in front of a placeholder is
       not a worse wording, it is a sentence that reads as one long word — and it is invisible in
       every screenshot because nothing shows until a value is interpolated. Ask again for exactly
       those strings; whatever still comes back broken is NOT written, so the key stays missing and
       the completeness check says so out loud rather than shipping a corrupted sentence. */
    let broken = brokenIndexes(sources, translations);
    if (broken.length) {
      console.warn(`  ${locale}: ${broken.length} translation(s) glued a placeholder — retrying`);
      try {
        const retryOut = await llmTranslate(
          broken.map((i) => sources[i]),
          locale,
          llmCfg,
        );
        broken.forEach((idx, j) => {
          translations[idx] = retryOut[j];
        });
      } catch (err) {
        console.warn(`  ${locale}: retry failed (${err.message})`);
      }
      broken = brokenIndexes(sources, translations);
    }
    const refused = new Set(broken);
    for (const i of broken) {
      console.error(`  ✗ ${locale}: ${missing[i]} still glues a placeholder — not written`);
      console.error(`      ${JSON.stringify(translations[i])}`);
    }

    /* THE SPELLING BRAKE (#683), in the same shape as the placeholder one above and for the same
       reason: this pipeline hands a translator one English sentence and a language name while the
       whole target file sits beside it unread. Two Bulgarian strings came back in RUSSIAN
       orthography that way, in a batch of one key, and every gate beside it was green (#566).

       Passing the file as context was measured and is cheap — but whether it helps could not be
       measured: the defect's base rate is about 0.2%, so twenty trials distinguish nothing. A brake
       that depends on how a model behaves today is not a brake. This one reads the file that is
       already open.

       TWO STRENGTHS, deliberately. A letter the language does not have is a fact about an
       alphabet, and the register this app addresses its reader in is a decision already made
       (#829) — both are REFUSED. A word one character from a word the file already uses several
       times is a question, not a verdict — it catches real misspellings and also fires on `uitgeven` beside
       `uitgaven` — so it is REPORTED and written. The gate behind it (i18n-cyrillic-spelling.test)
       is where that one is decided, with an allowlist a human can put reasons in. */
    const established = wordCounts(Object.values(flatten(merged)));
    const spellingCheck = (i) => {
      const value = translations[i];
      if (typeof value !== "string") return { certain: [], suspect: [] };
      return {
        certain: [...foreignLetters(value, locale), ...formalAddress(value, locale)],
        suspect: disagreesWithFile(value, established),
      };
    };
    let wrongForm = missing
      .map((_, i) => i)
      .filter((i) => !refused.has(i) && spellingCheck(i).certain.length > 0);
    if (wrongForm.length) {
      console.warn(
        `  ${locale}: ${wrongForm.length} translation(s) came back in a form ${locale} does not use — retrying`,
      );
      try {
        const retryOut = await llmTranslate(
          wrongForm.map((i) => sources[i]),
          locale,
          llmCfg,
        );
        wrongForm.forEach((idx, j) => {
          translations[idx] = retryOut[j];
        });
      } catch (err) {
        console.warn(`  ${locale}: spelling retry failed (${err.message})`);
      }
      wrongForm = wrongForm.filter((i) => spellingCheck(i).certain.length > 0);
    }
    for (const i of wrongForm) {
      refused.add(i);
      const what = spellingCheck(i)
        .certain.map((c) => `${c.hits.join(", ")} — ${c.what}`)
        .join("; ");
      console.error(
        `  ✗ ${locale}: ${missing[i]} is not ${locale} as this app writes it (${what}) — not written`,
      );
      console.error(`      ${JSON.stringify(translations[i])}`);
    }
    for (const i of missing.map((_, j) => j)) {
      if (refused.has(i)) continue;
      for (const s of spellingCheck(i).suspect) {
        console.warn(
          `  ⚠ ${locale}: ${missing[i]} writes "${s.rare}" where this file writes ` +
            `"${s.common}" ${s.commonCount}× — written, but read it`,
        );
      }
    }

    missing.forEach((k, i) => {
      if (refused.has(i)) return;
      setByPath(merged, k, translations[i]);
      // The hash of the SOURCE this value was filled from — not of the translation. What rots is
      // the English changing underneath a translation nobody re-ran.
      trail.entries[k] = sourceHash(sources[i]);
      trailWrites += 1;
    });
    writeFileSync(localePath(locale), JSON.stringify(merged, null, 2) + "\n");
    writtenLocales.add(locale);
    console.log(
      `✓ ${locale}: ${missing.length - refused.size} keys written (via ${llmCfg.provider})`,
    );
  }

  if (trailWrites > 0) {
    writeTrail(trail);
    console.log(`source-hashes.json: ${Object.keys(trail.entries).length} key(s) on the trail.`);
  }

  const ordered = allLocales.filter((l) => writtenLocales.has(l));
  if (regenerateIndex(ordered)) {
    console.log(`messages/index.ts geregenereerd (${ordered.length} talen).`);
  }
}

main().catch((err) => {
  console.error(err);
  process.exit(1);
});
