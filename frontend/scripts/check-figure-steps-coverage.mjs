#!/usr/bin/env node
/**
 * Every step the backend can emit resolves to a sentence, and never to the wrong one.
 *
 * WHY THIS EXISTS. `src/lib/figure-steps.ts` maps a trace step to an i18n message, and its only
 * test held a hand-written list of 31 pairs — so it compared the map against itself and agreed.
 * Measured on 7 September 2026 against the ops the backend actually constructs, five shapes were
 * wrong and the test named none of them:
 *
 *   · three `rounding_adjustment` shapes had no entry at all, and one of them
 *     (`budget_close.v1`) is on a panel a reader opens today — so a Dutch reader saw translated
 *     rows with an English "Rounding adjustment" underneath;
 *   · `income_total` and `expense_total`, which the degraded cashflow path emits, were swallowed
 *     by the `income_` / `expense_` PREFIX rules, which slice the suffix off as a CURRENCY CODE.
 *     The panel read "Sum of N TOTAL transactions, converted to euros" — a wrong sentence, which
 *     is worse than a missing one, and no fallback would ever have caught it.
 *
 * So a hand-kept list is not the mechanism. This derives the ops from the backend and asks the map
 * about each one.
 *
 * WHAT IT CHECKS, per op literal found in the backend:
 *   1. it resolves at all — through EXACT (under any spec version), ANY_FIGURE, or a PREFIXED rule;
 *   2. if it resolves ONLY through a currency-carrying prefix rule, the remainder really is a
 *      currency code (three letters). `income_total` is the case that made this rule.
 *
 * IT PAIRS EACH OP WITH ITS SPEC VERSION, which is the half that catches a MISSING entry rather
 * than a wrong one. `rounding_adjustment` was present under three spec versions and absent under
 * three others; a spec-agnostic check sees the name and agrees. So each `op=` site is walked up to
 * its enclosing `def`, the `spec_version=` that function passes is resolved through the module's
 * own constants, and the pair is looked up as EXACT — the same key the runtime uses.
 *
 * AN OP PASSED AS A CONSTANT IS READ TOO (#1995). The four withheld ops are built as
 * `op=OP_AMOUNT_UNREADABLE` from `schemas/figure_trace.py`, and a literal-only reader never saw
 * them: `amount_unreadable` reached the panel with no sentence while this check said OK. A name in
 * capitals is resolved through the backend's `NAME = "op"` constants, its own file first; a name
 * no constant resolves is a failure, not a silence.
 *
 * WHAT IT DOES NOT CHECK, so the green is not read as more than it is: it reads `op=` literals,
 * constants and f-strings whose prefix is a keyword argument in the same file; an op assembled any
 * other way (`op=step.op`) is invisible. A function that builds a trace whose `spec_version` comes
 * from a parameter rather than a module constant falls back to the spec-agnostic test. It says
 * nothing about whether the sentence reads well.
 *
 * `--backend <dir>` and `--map <file>` point it at another tree (the backend test plants one).
 */

import { readFileSync, readdirSync, statSync } from "node:fs";
import { join } from "node:path";

function arg(name, fallback) {
  const at = process.argv.indexOf(name);
  return at > 0 && process.argv[at + 1] ? process.argv[at + 1] : fallback;
}

const BACKEND = arg("--backend", "../backend/app");
const MAP = arg("--map", "src/lib/figure-steps.ts");

function walk(dir, out = []) {
  for (const name of readdirSync(dir)) {
    const p = join(dir, name);
    if (statSync(p).isDirectory()) walk(p, out);
    else if (p.endsWith(".py")) out.push(p);
  }
  return out;
}

/** `OP_NAME = "op"` constants: the string constants an `op=NAME` can resolve through. */
function opConstants(text) {
  const out = new Map();
  for (const m of text.matchAll(/^([A-Z][A-Z0-9_]*)\s*(?::[^=\n]*)?=\s*"([a-z][a-z0-9_]*)"/gm))
    out.set(m[1], m[2]);
  return out;
}

/** `SPEC = "name.v1"` constants, per file. */
function specConstants(text) {
  const out = new Map();
  for (const m of text.matchAll(/^([A-Z][A-Z0-9_]*)\s*=\s*"([a-z_]+\.v\d+)"/gm))
    out.set(m[1], m[2]);
  return out;
}

/** The spec version the function containing `lineNo` passes to its FigureTrace, if any. */
function specForLine(lines, lineNo, consts) {
  let start = 0;
  for (let i = lineNo; i >= 0; i--) {
    if (/^\s*(?:async\s+)?def\s/.test(lines[i] ?? "")) {
      start = i;
      break;
    }
  }
  let end = lines.length;
  for (let i = start + 1; i < lines.length; i++) {
    if (/^(?:async\s+)?def\s|^class\s/.test(lines[i] ?? "")) {
      end = i;
      break;
    }
  }
  const body = lines.slice(start, end).join("\n");
  const m =
    body.match(/spec_version=([A-Z][A-Z0-9_]*)/) ?? body.match(/spec_version="([a-z_]+\.v\d+)"/);
  if (!m) return null;
  return consts.get(m[1]) ?? (m[1].includes(".v") ? m[1] : null);
}

/** Every `op="literal"`, `op=OP_CONSTANT` and `op=f"{prefix}_literal"` the backend constructs. */
function backendOps() {
  const ops = new Map(); // op -> {where, specs:Set}
  const files = walk(BACKEND).map((file) => ({ file, text: readFileSync(file, "utf8") }));
  const everywhere = new Map();
  for (const { text } of files) for (const [k, v] of opConstants(text)) everywhere.set(k, v);
  for (const { file, text } of files) {
    const lines = text.split("\n");
    const consts = specConstants(text);
    const own = opConstants(text);
    lines.forEach((line, i) => {
      const record = (name) => {
        const prev = ops.get(name) ?? { where: `${file}:${i + 1}`, specs: new Set() };
        const spec = specForLine(lines, i, consts);
        if (spec) prev.specs.add(spec);
        ops.set(name, prev);
      };
      for (const m of line.matchAll(/\bop=(?:[A-Za-z_]\w*\.)?([A-Z][A-Z0-9_]*)\b/g)) {
        const value = own.get(m[1]) ?? everywhere.get(m[1]);
        if (value) record(value);
        else unreadable.push({ name: m[1], where: `${file}:${i + 1}` });
      }
      for (const m of line.matchAll(/\bop=(?:f?)["']([^"']+)["']/g)) {
        const op = m[1];
        if (!op.includes("{")) {
          record(op);
          continue;
        }
        /* An f-string with an interpolated prefix — `f"{op_prefix}_total"` in cashflow.py. The
           interesting ops are the EXPANSIONS, so the variable is resolved from its keyword
           arguments in the same file (`op_prefix="income"`). Dropping the braces and keeping the
           tail was the first attempt and it produced a phantom op called `_total`: a name nothing
           builds, reported as missing, while the two names that ARE built stayed invisible. */
        const varName = op.match(/^\{([A-Za-z_][\w]*)\}/)?.[1];
        const tail = op.replace(/^\{[^}]*\}/, "");
        if (!varName || !tail || tail.includes("{")) continue;
        const whole = lines.join("\n");
        const values = new Set(
          [...whole.matchAll(new RegExp(`\\b${varName}\\s*=\\s*"([a-z_]+)"`, "g"))].map(
            (v) => v[1],
          ),
        );
        for (const value of values) record(`${value}${tail}`);
      }
    });
  }
  return ops;
}

const src = readFileSync(MAP, "utf8");

/** Every EXACT key, both halves. */
const exactPairs = new Set(
  [...src.matchAll(/^\s*"([a-z_]+\.v\d+)\|([a-z_0-9]+)":\s*"/gm)].map((m) => `${m[1]}|${m[2]}`),
);
const exactOps = new Set([...exactPairs].map((k) => k.split("|")[1]));
/** `op: "message"` inside ANY_FIGURE. */
const anyFigure = new Set(
  [...src.matchAll(/^\s*([a-z_0-9]+):\s*"[A-Za-z]+",\s*$/gm)].map((m) => m[1]),
);
/** Each PREFIXED rule, and whether its tail is meant to be a currency code. */
const prefixes = [];
for (const m of src.matchAll(/prefix:\s*"([^"]+)"/g)) {
  const after = src.slice(m.index, m.index + 400);
  prefixes.push({ prefix: m[1], currency: /carries:\s*"currency"/.test(after) });
}

const unreadable = [];
const ops = backendOps();
const unresolved = [];
const miscarried = [];

const unpaired = [];

for (const [op, { where, specs }] of ops) {
  if (anyFigure.has(op)) continue;
  /* The pair, when the spec is known. This is what catches an op that IS mapped — under some
     other figure — and is missing under the one that builds it. */
  if (specs.size > 0) {
    const missing = [...specs].filter((s) => !exactPairs.has(`${s}|${op}`));
    const coveredByPrefix = prefixes.some(
      (r) => op.startsWith(r.prefix) && op.length > r.prefix.length,
    );
    if (missing.length && !coveredByPrefix) unpaired.push({ op, where, specs: missing });
  }
  if (exactOps.has(op)) continue;
  const rule = prefixes.find((r) => op.startsWith(r.prefix) && op.length > r.prefix.length);
  if (!rule) {
    unresolved.push({ op, where });
    continue;
  }
  if (rule.currency) {
    const tail = op.slice(rule.prefix.length);
    if (!/^[a-z]{3}$/.test(tail)) miscarried.push({ op, where, prefix: rule.prefix, tail });
  }
}

if (unpaired.length) {
  console.error(
    "[figure-steps] FAILED — the backend builds this step UNDER A SPEC VERSION the map does not " +
      "name, so the panel shows the raw English beneath rows that are translated:\n" +
      unpaired.map((u) => `  - ${u.specs.join(", ")}|${u.op}\n      ${u.where}`).join("\n") +
      "\n\n  Add the pair to EXACT in src/lib/figure-steps.ts. The op existing under ANOTHER spec\n" +
      "  is exactly the trap: the runtime looks up `spec|op`, not the op alone.",
  );
}

if (unreadable.length) {
  console.error(
    '[figure-steps] FAILED — the backend passes a step op as a constant no `NAME = "op"` ' +
      "defines, so this cannot say which sentence it needs:\n" +
      unreadable.map((u) => `  - ${u.name}\n      ${u.where}`).join("\n"),
  );
}

if (unreadable.length || unpaired.length || unresolved.length || miscarried.length) {
  if (unresolved.length) {
    console.error(
      "[figure-steps] FAILED — the backend builds a step this map cannot name, so the panel " +
        "shows the backend's raw English:\n" +
        unresolved.map((u) => `  - ${u.op}\n      ${u.where}`).join("\n"),
    );
  }
  if (miscarried.length) {
    console.error(
      (unresolved.length ? "\n" : "") +
        "[figure-steps] FAILED — a prefix rule that carries a CURRENCY matched an op whose tail " +
        "is not a currency code, so the sentence names a currency that does not exist:\n" +
        miscarried
          .map(
            (m) =>
              `  - ${m.op}\n      ${m.where}\n      matched prefix "${m.prefix}", ` +
              `leaving "${m.tail.toUpperCase()}" where a code belongs`,
          )
          .join("\n") +
        '\n\n  Add an EXACT `"<spec>.vN|' +
        miscarried[0].op +
        '": "<message>"` entry — EXACT is consulted\n  before the prefix rules, so naming it there is the whole fix.',
    );
  }
  process.exit(1);
}

console.log(
  `[figure-steps] OK — ${ops.size} step op(s) built by the backend, every one of them resolves ` +
    `to a message (${exactOps.size} exact, ${anyFigure.size} any-figure, ${prefixes.length} prefix rules).`,
);
console.log(
  "[figure-steps] NOT measured: an op assembled in a way this cannot read, a builder whose " +
    "spec_version comes from a parameter rather than a module constant, and whether the sentence " +
    "reads well.",
);
