#!/usr/bin/env node
/**
 * check-raw-error-text — the backend's own diagnostic never becomes the reader's sentence.
 *
 * WHAT WENT WRONG, twice. A failed PDF export put `err.message` on screen, and that message is
 * the renderer's diagnostic: "PDF renderer returned 500: page.waitForFunction: Timeout 12000ms
 * exceeded." — raw, English, in front of a Dutch reader, in all twenty-two locales (#445, #646).
 * The gate written for it, `report-builder-errors.test.ts`, read ONE LINE AT A TIME and watched
 * ONE of the two setters in the file. Five more sites four lines further down walked past it for
 * six weeks. #654 is that shape: not "we did not know", but "we applied it once".
 *
 * WHY THIS IS A SCRIPT AND NOT A SECOND VITEST FILE. The directory sweep in
 * `report-builder-errors.test.ts` stays where it is — it is a contract about one component, and
 * it lives beside it. This is the repo-wide sweep that test's own comment defers to, and every
 * other repo-wide read of the TSX in this project is a `scripts/check-*.mjs` in `design-check.mjs`:
 * `check-i18n-placeholders` (all TSX against en.json), `check-local-dates` ("11 did"),
 * `check-dates-stay-dates` ("8 did not"). They share the one thing a sweep needs and a unit test
 * does not: an allowlist with a reason per entry that is PRINTED on a green run and FAILS when it
 * goes stale. Copied from `check-i18n-placeholders.mjs` (the file walk, the findings/fix-sentence
 * shape, the "what it cannot see" tail) and `check-css-overrides.mjs` (ALLOWED with reasons, and
 * the stale-entry failure).
 *
 * WHAT IT ASKS. Not "does a line match a shape" — that is the question that failed. It asks
 * whether a RAW ERROR VALUE reaches a value the reader can see, however it is spelled and across
 * however many lines:
 *
 * WHAT THIS GATE CANNOT DECIDE, and learned the hard way. "A raw error reached the reader" is
 * not the same as "the reader was shown the wrong thing". Three of the first sixteen repairs made
 * against this gate were WRONG: the assistant's sentence, the bank's refusal reason, and the log
 * viewer's own content are all messages the product means to deliver, and two existing tests
 * caught two of them. So a finding here is a question, not a verdict — the answer is whether the
 * string is a DIAGNOSTIC or a REASON, and only a person reading the site can say which.
 *
 *   1 · SINKS ARE DISCOVERED, never named. Every `useState` setter in the file is a sink, because
 *       naming them by hand is exactly how `setSaveError` slipped past a check that named
 *       `setError`. State that is never rendered is not a defect but is not a reason to look away
 *       either: a raw error parked in unrendered state is dead code.
 *   2 · ERROR BINDINGS ARE DISCOVERED TOO — from `catch (x)`, `.catch((x) =>`, `onError: (x) =>`
 *       and `const { error } = useSomething()`. A name-based supplement (err/error/e/ex/cause)
 *       covers the parameters those four shapes cannot reach; it is counted and printed, not
 *       assumed.
 *   3 · CROSS-LINE BY CONSTRUCTION. The character classes that walk to the end of a statement
 *       include newlines, and one hop is followed: `const m = err.message;` then `setError(m)`,
 *       or then `{m}` in the markup.
 *   4 · JSX. `{err.message}`, `{String(err)}`, `{(error as Error).message}` — in a child slot or
 *       an attribute, either way.
 *   5 · RECORD FIELDS. `{ ...base, error: String(e) }` and `{ kind: "error", text: String(e) }`
 *       are how three of the sites spell it; a property named error/message/text/detail/reason
 *       whose value is a raw error is a finding wherever it is written.
 *
 * NOT COVERED, so a green run is not read as more than it is:
 *  - a raw error that travels through a helper in ANOTHER file (`errorMessage(err, t)` in
 *    login-form.tsx is such a helper and is correct; a wrong one would not be seen here);
 *  - more than one hop — `const a = err.message; const b = a; setError(b)`;
 *  - an error reaching the reader through the server (`app/render/… /route.ts` return a 500 whose
 *    BODY is `error.message`; that body is what the builder used to print, and no source read of
 *    the frontend can see the round trip);
 *  - whether the translated sentence that replaces the raw one is the RIGHT sentence. That is a
 *    reader's judgement, and `check-i18n-placeholders` covers only its placeholders.
 *  - backend-composed prose that is not an exception at all — `alert.message` on the phone header
 *    and in insights-pills is English in twenty-two locales for the same reason, and is #445's
 *    other half rather than this gate's business.
 *
 * Exit 1 on findings or on a stale allowlist entry, 0 on pass. stdlib only.
 */
import { readFileSync, readdirSync, statSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { dirname, join, relative } from "node:path";

const ROOT =
  process.env.RAW_ERROR_ROOT ?? join(dirname(fileURLToPath(import.meta.url)), "..", "src");

/**
 * Sites that show a diagnostic ON PURPOSE. Each needs a reason naming who the reader is and why
 * the internal string is the right one for them — not a blanket skip. Printed on every green run,
 * and an entry that no longer matches a site FAILS: an allowlist that cannot go stale is the only
 * kind worth having (`check-micro-label.mjs`).
 */
const ALLOWED = new Map([
  [
    "components/dashboard/assistant-chat-panel.tsx::hop:sentence",
    "The assistant's error text IS the product's message to the reader — \"You have reached the " +
      "daily limit of 50 questions. It resets at midnight.\" — not a renderer's stack trace. " +
      "#442 and #475 settled that it must reach them, and assistant-chat-panel.test.tsx:99 " +
      "asserts it. It caught the repair that removed it; this entry is why that repair was wrong.",
  ],
  [
    "components/mobile/mobile-header.tsx::sink:setSyncError",
    'A refused sync carries the BANK\'s own sentence ("Bank refused the request", "Consent ' +
      'expired"), which is the only thing telling the reader what to do about it. The row ' +
      "beside it prints `last_error` verbatim for the same reason, and the translated line is " +
      "the fallback for a failure with no reason at all. mobile-header.test.tsx:61 asserts it.",
  ],
  [
    "components/settings/sections/trusted-proxies.tsx::sink:setMsg",
    "A refused TRUSTED_PROXY_IPS carries the server's own sentence — which range, and why: " +
      "\"'0.0.0.0/0' would trust every address on the internet.\", \"'203.0.113.0/24' contains your " +
      'own address" — written for the reader in client_ip.normalise_trusted_proxies and read back ' +
      "through readErrorBody. A generic failure would hide the one thing that says what to change. " +
      'trusted-proxies.test.tsx asserts it ("prints the server\'s refusal as it arrived").',
  ],
  [
    "components/settings/sections/trusted-proxies.tsx::field:text",
    "The same site as the entry above, seen by rule 4 (the object literal setMsg is given): one " +
      "sentence, two rules, both hits are the backend's own reason for refusing a range.",
  ],
  [
    "components/help/provider-reason.tsx::hop:reason",
    "The ONE place a provider's refusal reaches the reader, and it is there by the owner's " +
      "ruling of 5 September 2026: the real error is always shown. It draws UNDER a translated " +
      "sentence, never instead of one, so the headline still says what happened in the reader's " +
      "own language and this quotes what the other system said about it. Without it, a rejected " +
      "signature, an unregistered redirect URL, a bank that is down and no route out of the house " +
      "all arrive as one identical red line — which is exactly what a tester met. Three records " +
      "already agreed it belongs: docs/help/errors.md promises `sync.provider_error` is " +
      "\"whatever your bank's provider said, passed through unchanged\", this file's own header " +
      'names "the bank\'s refusal reason" as one of three repairs that were WRONG to strip, and ' +
      "#654 swept it away only because a renderer's stack trace sat in the same catch. " +
      "provider-reason.test.tsx asserts both halves: the reason is shown, and nothing is drawn " +
      "for a failure that carries none.",
  ],
  [
    "components/dashboard/accounts/account-card.tsx::jsx:failure.message",
    "The sync loop's own words about ONE account (#716), drawn UNDER a translated sentence that " +
      'the kind picked — "bank link lapsed · link the bank again", "the bank did not answer this ' +
      'account" — never instead of one. The same shape and the same ruling as provider-reason.tsx ' +
      "above: `SyncStatus.account_errors` carries the provider's refusal (a 401 body, a session " +
      "code) or the loop's diagnosis, and a card that translated it away would leave the reader " +
      "with a headline and no way to tell a lapsed consent from a bank that is down. " +
      "sync-failed-line.test.tsx asserts both halves: the sentence, and the quotation under it.",
  ],
]);

/**
 * DEFERRED — sites that ARE the defect, held out of the failure list until the work behind them
 * is possible. Empty, and it earned that: the thirteen sites that lived here needed five keys
 * renamed and six written, 242 entries across 22 locale files. `nl` is hand-written and was
 * written by hand; the other twenty came through the translate fallback.
 *
 * If it fills again, every entry carries the number of sites it stands for, because the key is
 * per file and per sink rather than per line — so without a count a NEW offender using the same
 * setter in the same file would hide behind an entry written for an older one. That is the exact
 * hole this gate exists to close, and an allowlist is the easiest place to reopen it.
 */
const DEFERRED = new Map([]);

/**
 * Escape a captured identifier before it becomes part of a pattern.
 *
 * These names come out of source files this script reads, and `$` is both a legal JavaScript
 * identifier character and a regex anchor — so `$err` would have built a pattern that matches
 * something else entirely. CodeQL calls the unescaped form regex injection and it is right to:
 * a value from a file is data, whatever file it came from.
 */
const esc = (name) => name.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");

/** Blank a span but keep every newline, so line numbers survive the strip. */
const blank = (s) => s.replace(/[^\n]/g, " ");

function walkFiles(dir, out = []) {
  for (const name of readdirSync(dir)) {
    const p = join(dir, name);
    if (statSync(p).isDirectory()) {
      if (name === "node_modules" || name === "messages") continue;
      walkFiles(p, out);
    } else if (/\.tsx?$/.test(name) && !/\.test\.tsx?$/.test(name) && !/\.d\.ts$/.test(name)) {
      out.push(p);
    }
  }
  return out;
}

/** The identifiers this file binds an error to, discovered from the four shapes that bind one. */
function errorBindings(code) {
  const names = new Set();
  const patterns = [
    /\bcatch\s*\(\s*([A-Za-z_$][\w$]*)/g,
    /\.catch\s*\(\s*\(?\s*([A-Za-z_$][\w$]*)/g,
    /\bonError\s*:\s*\(?\s*([A-Za-z_$][\w$]*)/g,
    /(?:const|let)\s*\{[^}]*?\b(error)\b[^}]*?\}\s*=\s*use[A-Z]\w*\s*\(/g,
  ];
  for (const re of patterns) for (const m of code.matchAll(re)) names.add(m[1]);
  return names;
}

/** The supplement: parameter names that are an error by convention, where no binder was found. */
const CONVENTIONAL = ["err", "error", "e", "ex", "cause", "reason", "failure"];

/** Does this text read a raw error VALUE out of one of `names`? */
function rawErrorIn(text, names) {
  for (const n of names) {
    /* One escape, not two. This used to half-escape — only `$` — and then the full escaper was
       wrapped around the result, so a name containing a backslash was processed twice and
       neither pass was complete. CodeQL called it incomplete escaping and was right. */
    const q = n;
    if (new RegExp(`\\b${esc(q)}\\s*\\??\\s*\\.\\s*(?:message|detail)\\b`).test(text))
      return `${n}.message`;
    if (new RegExp(`\\(\\s*${esc(q)}\\s+as\\s+Error\\s*\\)\\s*\\.\\s*message`).test(text))
      return `(${n} as Error).message`;
    if (new RegExp(`\\bString\\s*\\(\\s*${esc(q)}\\s*\\)`).test(text)) return `String(${n})`;
    if (new RegExp(`\\$\\{\\s*${esc(q)}\\s*\\}`).test(text)) return "\\${" + n + "}";
  }
  return null;
}

/** Balanced-paren argument text for a call whose opening paren is at `open`. */
function argsAt(code, open) {
  let d = 1,
    i = open + 1;
  while (i < code.length && d > 0) {
    const c = code[i];
    if (c === "(") d++;
    else if (c === ")") d--;
    i++;
  }
  return { text: code.slice(open + 1, i - 1), end: i };
}

/** Balanced-brace container text starting at `open`. */
function braceAt(code, open, cap = 400) {
  let d = 1,
    i = open + 1;
  while (i < code.length && d > 0 && i - open < cap) {
    const c = code[i];
    if (c === "{") d++;
    else if (c === "}") d--;
    i++;
  }
  return d === 0 ? code.slice(open, i) : null;
}

const findings = [];
const hit = new Map();
let filesRead = 0,
  sinksFound = 0,
  conventionalOnly = 0;

for (const file of walkFiles(ROOT)) {
  const src = readFileSync(file, "utf8");
  const code = src
    .replace(/\/\*[\s\S]*?\*\//g, blank)
    .replace(/(^|[^:"'`\\])\/\/[^\n]*/g, (m, p1) => p1 + blank(m.slice(p1.length)));
  const rel = relative(ROOT, file).replace(/\\/g, "/");
  filesRead++;

  const offs = [];
  {
    let o = 0;
    for (const l of code.split("\n")) {
      offs.push(o);
      o += l.length + 1;
    }
  }
  const lineOf = (i) => {
    let lo = 0,
      hi = offs.length - 1;
    while (lo < hi) {
      const m = (lo + hi + 1) >> 1;
      if (offs[m] <= i) lo = m;
      else hi = m - 1;
    }
    return lo + 1;
  };

  const discovered = errorBindings(code);
  const names = new Set(discovered);
  for (const n of CONVENTIONAL)
    if (!names.has(n)) {
      names.add(n);
    }
  if (discovered.size === 0 && /\b(?:err|error)\s*\??\.\s*message\b/.test(code)) conventionalOnly++;

  // 1 · SINKS — discovered, never named.
  const sinks = new Set(
    [
      ...code.matchAll(
        /(?:const|let)\s*\[\s*[\w$]+\s*,\s*(set[A-Za-z0-9_$]*)\s*\]\s*=\s*use(?:State|Reducer)\b/g,
      ),
    ].map((m) => m[1]),
  );
  sinksFound += sinks.size;

  // Bindings that HOLD a raw error, for the one-hop rule.
  /* A MULTIMAP, not a map. `detail` is bound four times in envelope-budgets.tsx and `text` twice
     in notification-channels.tsx; a map keyed by name keeps only the last, and the earlier three
     walk past — the same "one of two doors" the builder gate had. Nearest PRECEDING binding wins. */
  const holders = new Map();
  for (const m of code.matchAll(
    /* `[^;]` ALREADY matches a newline — a negated class is not `.` — so `(?:[^;]|\n)*?` was an
       ambiguous alternation, two ways to consume the same character, which is exponential
       backtracking on a long unterminated statement. CodeQL found it on `let $=` followed by many
       newlines. `[^;]*?` matches exactly the same language, in linear time. */
    /(?:const|let|var)\s+([A-Za-z_$][\w$]*)(?:\s*:\s*[^=;]+?)?\s*=\s*([^;]*?);/g,
  )) {
    const why = rawErrorIn(m[2], names);
    if (!why || m[2].length >= 400) continue;
    const list = holders.get(m[1]) ?? [];
    list.push({ line: lineOf(m.index), why, rhs: m[2].replace(/\s+/g, " ").trim() });
    holders.set(m[1], list);
  }
  const nearestHolder = (name, atLine) => {
    const list = holders.get(name);
    if (!list) return null;
    let best = null;
    for (const h of list) if (h.line <= atLine && (!best || h.line > best.line)) best = h;
    return best && atLine - best.line <= 12 ? best : null;
  };

  const record = (site, line, kind, expr) => {
    const key = `${rel}::${site}`;
    hit.set(key, (hit.get(key) ?? 0) + 1);
    if (ALLOWED.has(key) || DEFERRED.has(key)) return;
    findings.push({ rel, line, kind, site, expr: expr.replace(/\s+/g, " ").trim().slice(0, 170) });
  };

  // 2 · SETTER CALLS — direct, and one hop.
  for (const sink of sinks) {
    for (const m of code.matchAll(new RegExp(`\\b${esc(sink)}\\s*\\(`, "g"))) {
      const { text } = argsAt(code, m.index + m[0].length - 1);
      const why = rawErrorIn(text, names);
      if (why) {
        record(`sink:${sink}`, lineOf(m.index), "setter", `${sink}(… ${why} …)`);
        continue;
      }
      for (const held of holders.keys()) {
        if (!new RegExp(`\\b${esc(held)}\\b`).test(text)) continue;
        const info = nearestHolder(held, lineOf(m.index));
        if (!info) continue;
        record(
          `hop:${held}`,
          info.line,
          "one hop",
          `const ${held} = ${info.rhs}  →  ${sink}(… ${held} …)`,
        );
        break;
      }
    }
  }

  // 3 · JSX — a container that shows a raw error, or a binding that holds one.
  if (/\.tsx$/.test(file)) {
    for (const m of code.matchAll(/\{/g)) {
      const box = braceAt(code, m.index);
      if (!box) continue;
      if (/\b(?:const|let|var|return|if|for|while|switch|function)\b/.test(box)) continue;
      if (/\bconsole\s*\./.test(box)) continue;
      if (/\bset[A-Z][\w$]*\s*\(/.test(box)) continue;
      /* An OBJECT LITERAL is not a JSX container. `{ kind: "error", text: String(e) }` is an
         argument; rule 4 reads it as a record field, where it belongs, and reading it twice
         inflates the count that the fix list has to match. */
      if (/^\{\s*(?:\.\.\.|[A-Za-z_$][\w$]*\s*:|"[^"]*"\s*:)/.test(box)) continue;
      /* A statement body, not an expression: `{ items[i] = …; }` and `{ f(x); }` are arrow
         bodies that happen to sit inside JSX. */
      if (
        /[^=!<>]=[^=]/.test(box) ||
        /^\{\s*[A-Za-z_$][\w$.[\]]*\s*\([\s\S]*\)\s*;\s*\}$/.test(box.replace(/\s+/g, " "))
      )
        continue;
      const why = rawErrorIn(box, names);
      if (why) {
        record(`jsx:${why.replace(/^String\((.*)\)$/, "$1")}`, lineOf(m.index), "jsx", box);
        continue;
      }
      for (const held of holders.keys()) {
        if (!new RegExp(`^\\{\\s*${esc(held)}\\s*\\}$`).test(box.replace(/\s+/g, " ").trim()))
          continue;
        const info = nearestHolder(held, lineOf(m.index));
        if (!info) continue;
        record(
          `hop:${held}`,
          lineOf(m.index),
          "jsx one hop",
          `const ${held} = ${info.rhs}  →  {${held}}`,
        );
        break;
      }
    }
  }

  /* 4 · RECORD FIELDS — a property that exists to be shown, holding a raw error.
     `.tsx` only: `lib/telemetry.ts` builds `{ message: error.message }` for the backend's own
     error log, which is a payload and not a surface. */
  if (/\.tsx$/.test(file))
    for (const m of code.matchAll(
      /\b(error|message|text|detail|reason|title|label)\s*:\s*((?:[^,;{}]|\{[^{}]*\})*)/g,
    )) {
      const why = rawErrorIn(m[2], names);
      if (why) record(`field:${m[1]}`, lineOf(m.index), "record field", `${m[1]}: ${m[2]}`);
    }
}

const stale = [...ALLOWED.keys(), ...DEFERRED.keys()].filter((k) => !hit.has(k));
/* A DEFERRED entry stands for a KNOWN number of sites. The key is per file and per sink, so
   without this a new offender written under the same setter would be covered by an entry that
   was never about it. */
const grew = [...DEFERRED.entries()]
  .filter(([k, v]) => (hit.get(k) ?? 0) > v.sites)
  .map(([k, v]) => `${k}: ${hit.get(k)} site(s) now, ${v.sites} deferred`);
/* ONE FINDING PER SITE. The same `setMsg({ kind: "error", text: String(e) })` is a setter call,
   a record field and (before the object-literal guard) a container — three rules seeing one
   defect. A fix list has to be countable, so the rules are folded: same file, within three lines,
   strongest kind wins. */
const RANK = { setter: 0, "one hop": 1, jsx: 2, "jsx one hop": 3, "record field": 4 };
const unique = [];
for (const f of [...findings].sort(
  (a, b) => a.rel.localeCompare(b.rel) || a.line - b.line || RANK[a.kind] - RANK[b.kind],
)) {
  const near = unique.find((u) => u.rel === f.rel && Math.abs(u.line - f.line) <= 3);
  if (near) continue;
  unique.push(f);
}

if (stale.length) {
  console.error(`[raw-error-text] ${stale.length} allowlist entry(ies) no longer match a site:`);
  for (const s of stale) console.error(`  - ${s}`);
  console.error(
    "\nFix: the site moved or was repaired — remove the entry, or re-key it. A silent\nallowlist is how a rule regrows behind a green gate.",
  );
}
if (unique.length) {
  console.error(
    `[raw-error-text] ${unique.length} site(s) put a raw error in front of the reader:`,
  );
  for (const f of unique) console.error(`  - ${f.rel}:${f.line}  [${f.kind}]  ${f.expr}`);
  console.error(
    "\nFix, and it is the same three lines every time:\n" +
      '    console.error("<context>", err);\n' +
      '    setX(t("ns.someFailure"));\n' +
      "The reader gets the translated sentence; the diagnostic stays for whoever has to fix it.\n" +
      "If no key says it yet, add one to en.json, write the Dutch by hand (nl is hand-maintained),\n" +
      "and run i18n:translate for the other twenty. If the key already carries an {error}\n" +
      "placeholder, RENAME it (docs/rules/frontend.md: changing what a key MEANS renames the key)\n" +
      "so the twenty locales refill instead of keeping a translation of the old sentence.\n" +
      "A diagnostic shown on purpose needs an ALLOWED entry in this file with a reason.",
  );
}
if (grew.length) {
  console.error(
    `[raw-error-text] ${grew.length} deferred entry(ies) now cover MORE sites than they were written for:`,
  );
  for (const g of grew) console.error(`  - ${g}`);
  console.error(
    "\nFix: a new raw error was added behind a deferred one. Repair it, or raise the\ncount deliberately — never by accident.",
  );
}
if (stale.length || unique.length || grew.length) process.exit(1);

console.log(
  `[raw-error-text] ${filesRead} source file(s), ${sinksFound} discovered state sink(s); no raw ` +
    "error message reaches a rendered value",
);
if (ALLOWED.size) {
  console.log(`  ${ALLOWED.size} site(s) show a diagnostic ON PURPOSE, each with its reason:`);
  for (const [site, why] of ALLOWED) console.log(`    · ${site}\n        ${why}`);
}
if (DEFERRED.size) {
  const total = [...DEFERRED.values()].reduce((n, v) => n + v.sites, 0);
  console.log(
    `  NOT FIXED YET — ${total} site(s) across ${DEFERRED.size} entry(ies) still put a raw error\n` +
      "  in front of the reader. They are held here, not covered: each needs an i18n change that\n" +
      "  is not possible today, and every one is counted so a new offender cannot hide behind it.",
  );
  for (const [site, v] of DEFERRED) console.log(`    · ${site} (${v.sites})\n        ${v.why}`);
}
console.log(
  `  ${conventionalOnly} file(s) were read through the CONVENTIONAL name list (err/error/e/…)\n` +
    "  rather than a discovered catch/onError binder — counted, not assumed clean.\n" +
    "  NOT COVERED, deliberately: a raw error routed through a helper in another file; more than\n" +
    "  one hop; the server routes under app/render/…, whose 500 BODY is error.message and reaches\n" +
    "  the reader through a round trip no source read can follow; and whether the translated\n" +
    "  sentence that replaced the raw one is the RIGHT sentence.\n" +
    "  The two crash boundaries, app/error.tsx and app/global-error.tsx, render no error text at\n" +
    "  all since #1786 (the console gets it); src/app/error-screens.test.tsx holds them to that.",
);
