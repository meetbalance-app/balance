#!/usr/bin/env node
/**
 * check-i18n-placeholders — a message with a `{placeholder}` is never called without one.
 *
 * `npm run i18n:check` verifies that every locale HAS every key and that the characters are from
 * the right script. It does not look at the call sites, so a key that grows a placeholder while
 * one of its callers stays behind prints the placeholder itself — in all twenty-two languages.
 *
 * That is not hypothetical. `safeToSpend.committed` became "Vastgelegd voor {count} terugkerende
 * posten" for the desktop footer, the phone kept calling `t("safeToSpend.committed")`, and the
 * tile on the phone read "COMMITTED TO {COUNT} RECURRING CHARGE" until someone rendered the phone
 * and looked at it. Nothing failed: not the type-check, not the tests, not the i18n gate, not the
 * six design gates. The same class took `transactions.pageOf` once before.
 *
 * WHAT IT READS. Every `t("ns.key")` call in the TSX, against `en.json` — the source locale. If
 * the message carries `{name}` placeholders and the call passes no argument object, that is a
 * finding. Plural keys are checked through their base name, since `t("x", {count})` selects
 * `x_plural` by itself.
 *
 * IT ALSO READS `tr(t, "key", "fallback", vars)`, the local helper eight settings files define
 * to name an English sentence beside the key that should carry it. That helper hid the defect it
 * was meant to make visible: `tr` returns `t(key, vars)` whenever the key EXISTS, so the fallback
 * written at the call site is unreachable, and a key whose text has drifted from that sentence
 * prints its own placeholder instead. `settingsGovernance.bootstrapSuccess` said "Bootstrap
 * finished with {count} sample." while the call passed `{memory, recategorized}` — so the reader
 * got the four characters `{count}` and neither figure, in all twenty-two languages (#535).
 * Two shapes exist and both are read: `tr(t, key, fallback, vars)` and, where the helper closes
 * over `t` itself, `tr(key, fallback, vars)`.
 *
 * WHAT IT CANNOT SEE, so a green run is not read as more than it is: a key built at runtime
 * (`t(\`nav.${id}\`)`), a message whose argument is spread from a variable rather than written as
 * an object literal, and — for plain `t()` — a placeholder that IS passed but under the wrong
 * name. The `tr()` pass below does catch that last one, because its argument object is nearly
 * always a literal; the count of calls it could not read is printed rather than assumed away.
 */
import { readFileSync, readdirSync, statSync } from "node:fs";
import { join, relative } from "node:path";

const SOURCE = "src/lib/i18n/messages/en.json";
const ROOT = "src";

const messages = JSON.parse(readFileSync(SOURCE, "utf8"));
const flat = new Map();
(function walk(node, prefix) {
  for (const [k, v] of Object.entries(node)) {
    if (v && typeof v === "object") walk(v, `${prefix}${k}.`);
    else if (typeof v === "string") flat.set(`${prefix}${k}`, v);
  }
})(messages, "");

/** The placeholders a message needs, ignoring the plural suffix the runtime resolves itself. */
function placeholdersOf(key) {
  const direct = flat.get(key);
  const plural = flat.get(`${key}_plural`);
  const names = new Set();
  for (const text of [direct, plural]) {
    if (!text) continue;
    for (const m of text.matchAll(/\{(\w+)\}/g)) names.add(m[1]);
  }
  return names;
}

function walkFiles(dir, out = []) {
  for (const name of readdirSync(dir)) {
    const p = join(dir, name);
    if (statSync(p).isDirectory()) walkFiles(p, out);
    else if (/\.tsx?$/.test(name)) out.push(p);
  }
  return out;
}

const findings = [];
const drift = [];
let calls = 0;

for (const file of walkFiles(ROOT)) {
  const lines = readFileSync(file, "utf8").split("\n");
  lines.forEach((line, i) => {
    // `t("a.b")` — the closing paren immediately after the string means no argument object.
    for (const m of line.matchAll(/\bt\(\s*"([\w.]+)"\s*(\)|,)/g)) {
      calls++;
      if (m[2] === ",") continue; // an argument object follows
      const needed = placeholdersOf(m[1]);
      if (!needed.size) continue;
      findings.push({
        file: relative(".", file),
        line: i + 1,
        key: m[1],
        needs: [...needed].join(", "),
        text: (flat.get(m[1]) ?? flat.get(`${m[1]}_plural`) ?? "").slice(0, 60),
      });
    }
  });
}

/**
 * The source with its comments blanked — same length, same newlines, so every offset and line
 * number below still points where it did. A comment is not code, but the scanners here read
 * brackets and quotes by character, and a block comment that says "(`amount, transaction_count`;
 * `budget, actual, variance`)" beside an argument opened a template literal that never closed
 * and reported the two keys after it as missing (measured 13 September, `restNamed`).
 */
function stripComments(text) {
  let out = "";
  let quote = null;
  for (let i = 0; i < text.length; i++) {
    const c = text[i];
    if (quote) {
      out += c;
      if (c === "\\") {
        out += text[++i] ?? "";
        continue;
      }
      if (c === quote) quote = null;
      continue;
    }
    if (c === "/" && text[i + 1] === "*") {
      const end = text.indexOf("*/", i + 2);
      const stop = end === -1 ? text.length : end + 2;
      out += text.slice(i, stop).replace(/[^\n]/g, " ");
      i = stop - 1;
      continue;
    }
    if (c === "/" && text[i + 1] === "/") {
      const end = text.indexOf("\n", i);
      const stop = end === -1 ? text.length : end;
      out += " ".repeat(stop - i);
      i = stop - 1;
      continue;
    }
    if (c === '"' || c === "'" || c === "`") quote = c;
    out += c;
  }
  return out;
}

/** Split a call's arguments at depth 0, starting just after the opening paren. */
function splitArgs(text, start) {
  const out = [];
  let depth = 0;
  let cur = "";
  let quote = null;
  for (let i = start; i < text.length; i++) {
    const c = text[i];
    if (quote) {
      if (c === "\\") {
        cur += c + text[++i];
        continue;
      }
      if (c === quote) quote = null;
      cur += c;
      continue;
    }
    if (c === '"' || c === "'" || c === "`") {
      quote = c;
      cur += c;
      continue;
    }
    if ("([{".includes(c)) depth++;
    if (")]}".includes(c)) {
      if (c === ")" && depth === 0) {
        out.push(cur);
        return out;
      }
      depth--;
    }
    if (c === "," && depth === 0) {
      out.push(cur);
      cur = "";
      continue;
    }
    cur += c;
  }
  return out;
}

/** The contents of a double-quoted literal, or null when the argument is an expression. */
function stringLiteral(src) {
  const m = src.trim().match(/^"((?:[^"\\]|\\.)*)"$/);
  return m ? m[1].replace(/\\"/g, '"') : null;
}

/** The top-level keys of an object literal, or null when it is not one. */
function objectLiteralKeys(src) {
  const t = (src ?? "").trim();
  if (!t.startsWith("{")) return null;
  const keys = new Set();
  let depth = 0;
  let quote = null;
  for (let i = 0; i < t.length; i++) {
    const c = t[i];
    if (quote) {
      if (c === "\\") i++;
      else if (c === quote) quote = null;
      continue;
    }
    if (c === '"' || c === "'" || c === "`") {
      quote = c;
      continue;
    }
    if ("([{".includes(c)) {
      depth++;
      continue;
    }
    if (")]}".includes(c)) {
      depth--;
      continue;
    }
    if (depth === 1 && /[{,\s]/.test(t[i - 1] ?? "{")) {
      const m = t.slice(i).match(/^([A-Za-z_$][\w$]*)\s*[:,}]/);
      if (m) {
        keys.add(m[1]);
        i += m[1].length - 1;
      }
    }
  }
  return keys;
}

const placeholdersIn = (text) => new Set([...(text ?? "").matchAll(/\{(\w+)\}/g)].map((m) => m[1]));

let trCalls = 0;
let trUnreadable = 0;

for (const file of walkFiles(ROOT)) {
  const text = stripComments(readFileSync(file, "utf8"));
  for (const m of text.matchAll(/\btr\(/g)) {
    const args = splitArgs(text, m.index + 3);
    if (args.length < 2) continue;
    // Two shapes: the helper that takes `t` first, and the one that closes over it.
    const takesT = args[0].trim() === "t";
    const key = stringLiteral(args[takesT ? 1 : 0]);
    const fallback = stringLiteral(args[takesT ? 2 : 1]);
    const varsSrc = args[takesT ? 3 : 2];
    if (key === null) {
      trUnreadable++;
      continue;
    }
    trCalls++;
    // A key that is absent from en.json is a different defect (#443) and has its own check.
    if (!flat.has(key) && !flat.has(`${key}_plural`)) continue;
    const needed = placeholdersOf(key);
    const line = text.slice(0, m.index).split("\n").length;

    const given = varsSrc === undefined ? new Set() : objectLiteralKeys(varsSrc);
    if (given === null) {
      trUnreadable++;
    } else {
      const missing = [...needed].filter((n) => !given.has(n));
      if (missing.length) {
        findings.push({
          file: relative(".", file),
          line,
          key,
          needs: missing.join(", "),
          text: (flat.get(key) ?? "").slice(0, 60),
        });
      }
    }

    // The fallback is the English the caller MEANT. When its placeholders differ from the key's,
    // the two are different sentences and only one of them can be right.
    if (fallback !== null) {
      const theirs = placeholdersIn(fallback);
      const drifted =
        [...needed].some((n) => !theirs.has(n)) || [...theirs].some((n) => !needed.has(n));
      if (drifted) {
        drift.push({
          file: relative(".", file),
          line,
          key,
          en: flat.get(key) ?? "",
          fallback,
        });
      }
    }
  }
}

if (drift.length) {
  console.error(
    `[i18n-placeholders] ${drift.length} key(s) whose text and whose call site are different sentences:`,
  );
  for (const d of drift) {
    console.error(`  - ${d.file}:${d.line}  tr(…, "${d.key}", …)`);
    console.error(`      en.json:  "${d.en}"`);
    console.error(`      call site: "${d.fallback}"`);
  }
  console.error(
    "\nFix: `tr` returns the KEY's text whenever the key exists, so the sentence beside the call\n" +
      "is unreachable. Correct en.json to say what the caller means and retranslate that key, or\n" +
      "change the call to pass what the key asks for.",
  );
  process.exit(1);
}

if (findings.length) {
  console.error(`[i18n-placeholders] ${findings.length} call(s) that would print a placeholder:`);
  for (const f of findings) {
    console.error(`  - ${f.file}:${f.line}  t("${f.key}") needs {${f.needs}}`);
    console.error(`      en: "${f.text}"`);
  }
  console.error(
    '\nFix: pass the value — t("key", { name: value }) — or, if the caller genuinely has no\n' +
      "such value, the two callers want two keys. A placeholder that reaches the screen reaches\n" +
      "it in all twenty-two languages at once.",
  );
  process.exit(1);
}

console.log(
  `[i18n-placeholders] ${calls} t() and ${trCalls} tr() call(s) with a literal key; none drops a ` +
    `required placeholder, and no key disagrees with the sentence written beside it`,
);
console.log(
  `  ${trUnreadable} tr() call(s) could not be read (key or argument object built from an ` +
    "expression); those are outside this gate's reach and are counted rather than assumed clean.",
);
console.log(
  "  why this gate exists: i18n:check verifies that keys EXIST in every locale, not that their\n" +
    "  placeholders are filled at the call site. A key that grows one while a caller stays behind\n" +
    "  prints it verbatim, and nothing else in the gate set looks.",
);
