#!/usr/bin/env node
/**
 * An E2E test may not promise more patience than its own timeout allows.
 *
 * WHY THIS EXISTS. `auth-2fa.spec.ts` wraps its two login steps in `toPass()` retries budgeted at
 * 15s and 40s, with 3s clicks inside them — 65 seconds of stated patience inside the 30-second
 * test timeout `playwright.config.ts` sets. The retries past the half-minute mark were therefore a
 * promise the runner could not keep: the test passed whenever it did not need its budget, and was
 * cut off mid-retry whenever it did. Measured on 7 September 2026 — four green preflight runs and
 * then a red one, on identical code, which reads as flake and is arithmetic. `passkey.spec.ts` had
 * the same shape: two ceremonies at 30s each, in a 30s test.
 *
 * A LONGER TIMEOUT IS NOT THE RULE. The rule is that the two numbers must agree. Either the waits
 * come down or the test says how long it actually needs — `test.setTimeout(n)` for one test,
 * `test.describe.configure({ timeout: n })` for a group. What this refuses is the third case,
 * where nobody has done the sum.
 *
 * HOW IT MEASURES. Per test body: every `timeout: <n>` literal, summed, PLUS the literals inside
 * every file-local helper the body calls. That is deliberately crude in one direction and honest
 * about it — nested waits inside a `toPass` are counted alongside the wrapper rather than inside
 * it, so the figure is an UPPER bound on what the test can ask for. A test whose upper bound fits
 * is certainly fine; one that does not has not been reasoned about.
 *
 * THE HELPERS ARE COUNTED BECAUSE THE FIRST VERSION MISSED THEM, and missed them in the two files
 * it was written from. It attributed waits only to the text between one `test(` match and the
 * next, so a wait reached through a helper declared above the first test belonged to no test at
 * all. Measured on the tree of 7 September 2026, an hour after it shipped: it reported OK while
 * three of twenty-four tests broke the rule it states — `help.spec.ts` asked ~160s against a real
 * 120s (its `follow()` helper holds 45s+5s and the test calls it three times), and both
 * `passkey.spec.ts` tests asked 120s against 90s (`enrolPasskey()` holds 30s+30s). A gate that
 * reports OK over the very defect it was built for is worse than no gate: it is believed.
 *
 * It also read `test.setTimeout` only from inside a test body. `help.spec.ts` puts its 120s at
 * DESCRIBE level, above the first test, so the budget was read as the 30s suite default — the gate
 * was wrong about both sides of the comparison at once.
 *
 * NOT MEASURED: waits with no explicit timeout (they take Playwright's `expect` default),
 * `page.waitForTimeout`, anything computed rather than written as a literal, a helper that calls
 * another helper (one level only), and a helper imported from another file. This reads two kinds
 * of file with a regex; it does not run anything.
 */

import { readFileSync, readdirSync } from "node:fs";
import { join } from "node:path";

const E2E_DIR = "e2e";
const CONFIG = "playwright.config.ts";

/** The suite-wide per-test timeout, read from the config rather than repeated here. */
function suiteTimeout() {
  const text = readFileSync(CONFIG, "utf8");
  // The top-level `timeout:` — the first one, before any `webServer`/`use` block reassigns it.
  const m = text.match(/^\s{2}timeout:\s*([\d_]+)/m);
  if (!m) {
    console.error(`[e2e-budget] cannot find a top-level \`timeout:\` in ${CONFIG}`);
    process.exit(1);
  }
  return Number(m[1].replace(/_/g, ""));
}

/** Split a spec into `test("name", …)` bodies, plus the describe-level overrides above them. */
function testsIn(text) {
  const out = [];
  // Both quote styles. A parametrised test names itself with a template literal, and the first
  // version of this file matched only double quotes — so `budgets-overflow.spec.ts` had two tests
  // with the same defect and only one of them was reported.
  const starts = [...text.matchAll(/\btest\(\s*(?:"([^"]+)"|`([^`]+)`)/g)];
  for (let i = 0; i < starts.length; i++) {
    const from = starts[i].index;
    const to = i + 1 < starts.length ? starts[i + 1].index : text.length;
    out.push({ name: starts[i][1] ?? starts[i][2], body: text.slice(from, to) });
  }
  return out;
}

function sumTimeouts(body) {
  return [...body.matchAll(/timeout:\s*([\d_]+)/g)]
    .map((m) => Number(m[1].replace(/_/g, "")))
    .reduce((a, b) => a + b, 0);
}

/** Every `async function name(...) { ... }` declared at file level, with the waits inside it.
 *
 *  Brace-counted rather than regex-matched to the end, because a helper body routinely contains
 *  both braces and template literals. One level deep: a helper that calls another helper is not
 *  followed, and the docstring says so. */
function fileHelpers(text) {
  const out = new Map();
  for (const m of text.matchAll(/^(?:async\s+)?function\s+([A-Za-z_$][\w$]*)\s*\(/gm)) {
    const open = text.indexOf("{", m.index + m[0].length - 1);
    if (open === -1) continue;
    let depth = 0;
    let end = text.length;
    for (let i = open; i < text.length; i++) {
      if (text[i] === "{") depth++;
      else if (text[i] === "}") {
        depth--;
        if (depth === 0) {
          end = i + 1;
          break;
        }
      }
    }
    out.set(m[1], sumTimeouts(text.slice(open, end)));
  }
  return out;
}

/** What a body asks for once the helpers it calls are counted too. */
function askedWith(body, helpers) {
  let total = sumTimeouts(body);
  for (const [name, cost] of helpers) {
    if (cost === 0) continue;
    const calls = body.match(new RegExp(`\\b${name}\\s*\\(`, "g"));
    if (calls) total += cost * calls.length;
  }
  return total;
}

function ownTimeout(body, wholeFile, beforeFirstTest) {
  const own = body.match(/test\.setTimeout\(\s*([\d_]+)/);
  if (own) return Number(own[1].replace(/_/g, ""));
  /* A `test.setTimeout` at DESCRIBE level — above the first test, inside the describe callback —
     applies to every test in that describe. Reading only inside a body made help.spec.ts's 120s
     invisible and compared its waits against the 30s default instead. */
  const atDescribe = beforeFirstTest.match(/test\.setTimeout\(\s*([\d_]+)/);
  if (atDescribe) return Number(atDescribe[1].replace(/_/g, ""));
  const grouped = wholeFile.match(/test\.describe\.configure\(\{[^}]*timeout:\s*([\d_]+)/);
  if (grouped) return Number(grouped[1].replace(/_/g, ""));
  return null;
}

const limit = suiteTimeout();
const offenders = [];
let checked = 0;

for (const file of readdirSync(E2E_DIR).filter((f) => f.endsWith(".spec.ts"))) {
  const path = join(E2E_DIR, file);
  const text = readFileSync(path, "utf8");
  const helpers = fileHelpers(text);
  const firstTest = text.search(/\btest\(\s*(?:"|`)/);
  const beforeFirstTest = firstTest === -1 ? "" : text.slice(0, firstTest);
  for (const { name, body } of testsIn(text)) {
    checked++;
    // `test.setTimeout(n)` and `describe.configure` are declarations, not waits.
    const stripped = body.replace(/test\.(setTimeout|describe\.configure)\([^)]*\)/g, "");
    const asked = askedWith(stripped, helpers);
    const budget = ownTimeout(body, text, beforeFirstTest) ?? limit;
    if (asked > budget) offenders.push({ path, name, asked, budget });
  }
}

if (offenders.length) {
  console.error(
    "[e2e-budget] FAILED — a test asks for more waiting than it is allowed to have:\n" +
      offenders
        .map(
          (o) =>
            `  - ${o.path}\n      "${o.name}"\n      asks for ${o.asked / 1000}s of waits, ` +
            `budget is ${o.budget / 1000}s`,
        )
        .join("\n") +
      "\n\n  Either bring the waits down, or say how long the test actually needs:\n" +
      "    test.setTimeout(90_000);                        // one test\n" +
      "    test.describe.configure({ timeout: 90_000 });   // a group\n" +
      "  A test that cannot reach its own retry budget passes when it does not need it and\n" +
      "  fails when it does, which reads as flake and is arithmetic.",
  );
  process.exit(1);
}

console.log(
  `[e2e-budget] OK — ${checked} test(s); none asks for more waiting than its timeout allows ` +
    `(suite default ${limit / 1000}s).`,
);
console.log(
  "[e2e-budget] NOT measured: waits with no explicit timeout, page.waitForTimeout, and any " +
    "timeout that is computed rather than written as a literal.",
);
