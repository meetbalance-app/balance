#!/usr/bin/env node
/**
 * The parked React Compiler findings, held against the tree — and the list only ever shrinks.
 *
 * WHY THIS EXISTS. `eslint-config-next@16` switched on the React Compiler rule set and found 107
 * things across 60 files. Two easy answers were both wrong: turn the rules off (adopt a checker and
 * delete the half that speaks) or block the upgrade until 60 files are repaired. So the findings
 * are parked per file in `eslint.deferrals.mjs` — and a parked list with nothing watching it is a
 * list that goes stale, which is the failure this file exists to prevent.
 *
 * WHAT IT DOES. Runs ESLint with `ESLINT_NO_DEFERRALS=1`, which makes `eslint.config.mjs` leave the
 * parking blocks out, so the real findings come through. Then it compares them to the recorded list
 * in BOTH directions:
 *
 *   - fires but is not recorded        -> a new violation, and the gate fails
 *   - recorded count went UP           -> fails
 *   - recorded count went DOWN or gone -> fails, and the fix is to edit the list. A repair deletes
 *                                         its own line; that is what keeps the list honest rather
 *                                         than merely smaller.
 *
 * The third direction is the one people leave out, and it is the one that matters: without it a
 * fixed file keeps its exemption forever and the next regression in it is invisible.
 *
 * Runs standalone: cd frontend && node scripts/check-eslint-deferrals.mjs
 */
import { execFileSync } from "node:child_process";
import { DEFERRED } from "../eslint.deferrals.mjs";

const ROOT = new URL("..", import.meta.url).pathname;

function measure() {
  let raw;
  try {
    // ITS OWN CACHE, and a cache at all: this pass ran ESLint over `src` cold on every gate,
    // 43 s of a 43 s quick gate on 14 September 2026, while `npm run lint` beside it was cached.
    // A separate location, because the two run concurrently in the preflight and would race on
    // one cache file. The cache is keyed on file content and config, so a warm run is seconds.
    raw = execFileSync(
      "npx",
      [
        "eslint",
        "src",
        "--format",
        "json",
        "--concurrency",
        // The same override as `npm run lint`: CI sets it to `off` on a self-hosted slot (ci.yml).
        process.env.ESLINT_CONCURRENCY || "auto",
        "--cache",
        "--cache-location",
        "node_modules/.cache/eslint-deferrals/",
      ],
      {
        cwd: ROOT,
        env: { ...process.env, ESLINT_NO_DEFERRALS: "1" },
        encoding: "utf8",
        maxBuffer: 64 * 1024 * 1024,
      },
    );
  } catch (error) {
    // ESLint exits non-zero when it reports anything, which is the normal case here.
    raw = error.stdout;
    if (!raw) throw error;
  }
  const found = {};
  for (const file of JSON.parse(raw)) {
    const rel = file.filePath.replace(ROOT, "");
    for (const message of file.messages) {
      if (!message.ruleId) continue;
      found[message.ruleId] ??= {};
      found[message.ruleId][rel] = (found[message.ruleId][rel] ?? 0) + 1;
    }
  }
  return found;
}

const found = measure();
const problems = [];

for (const [rule, files] of Object.entries(found)) {
  for (const [file, count] of Object.entries(files)) {
    const recorded = DEFERRED[rule]?.[file];
    if (recorded === undefined) {
      problems.push(
        `NEW      ${rule}  ${file}  (${count}) — not recorded, and a new violation is a violation`,
      );
    } else if (count > recorded) {
      problems.push(`WORSE    ${rule}  ${file}  recorded ${recorded}, found ${count}`);
    }
  }
}

for (const [rule, files] of Object.entries(DEFERRED)) {
  for (const [file, recorded] of Object.entries(files)) {
    const count = found[rule]?.[file] ?? 0;
    if (count < recorded) {
      problems.push(
        `REPAIRED ${rule}  ${file}  recorded ${recorded}, found ${count} — ` +
          (count === 0 ? "delete this line" : `set it to ${count}`),
      );
    }
  }
}

const total = Object.values(DEFERRED).reduce(
  (sum, files) => sum + Object.values(files).reduce((a, b) => a + b, 0),
  0,
);
const fileCount = new Set(Object.values(DEFERRED).flatMap((f) => Object.keys(f))).size;

if (problems.length > 0) {
  console.error(`[eslint-deferrals] ${problems.length} problem(s):`);
  for (const line of problems.sort()) console.error(`  ${line}`);
  console.error(
    "\nThe list in eslint.deferrals.mjs only ever shrinks. A repair deletes its own line;" +
      "\nnever add one to make a run pass.",
  );
  process.exit(1);
}

console.log(
  `[eslint-deferrals] OK — ${total} parked finding(s) over ${fileCount} file(s) in ` +
    `${Object.keys(DEFERRED).length} rule(s), each still firing exactly as recorded.`,
);
