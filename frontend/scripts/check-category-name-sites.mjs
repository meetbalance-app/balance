#!/usr/bin/env node
/**
 * A category reaches a reader by name, in the reader's language — and nothing may add a fortieth
 * site that does not.
 *
 * WHY A GATE AND NOT A REVIEW. `useCategoryName(id, fallback)` resolves `categoryNames.<id>` and
 * every curated category has an entry in all 22 locale files. Thirty-nine render sites across
 * twenty-three files did not call it (#912), and a sweep found them only because a screenshot
 * showed English category names under a Dutch card title. They accumulated because nothing refused
 * the next one. This refuses the next one.
 *
 * WHAT IT MEASURES. Every reference to the API field `category_name` in `frontend/src`, outside
 * tests and type declarations. A reference is CLEAN when the resolver is visibly at work within a
 * few lines of it (`catName(`, `resolveName(`, `useCategoryName`) or when the value being written
 * is plainly not a database name — a literal, or a translated string from `t(`.
 *
 * Everything else is PARKED, per file, with a count. The list is a ratchet in the shape this repo
 * already uses (`check-eslint-deferrals.mjs`, `check_i18n_key_usage.py`): it fails on a NEW file,
 * on a count going UP, and on a count going DOWN without the list being updated in the same
 * commit. The last of those is the one that keeps it honest — a list that silently shrinks stops
 * being a measurement of anything.
 *
 * WHAT IT CANNOT SEE, stated because a gate that does not print its own reach reads as coverage:
 *   * A `.name` rendered off something this file does not ITERATE as categories. The second rule
 *     below covers `categories.map((c) => …{c.name})` — bound to the iteration, never to the word,
 *     because five of the ten surviving `{x.name}` renders measured on 8 September were income
 *     sources, investments, savings goals and account chips. What stays outside it: `alert.label`,
 *     a row handed in as a prop, and a category row with no id on it at all (the phone report's pie
 *     slices and the phone dashboard's budget rows), which is a data-shape question rather than a
 *     naming one.
 *   * The BACKEND half. Twelve sites in `services/reports.py`, `dashboard.py`,
 *     `dashboard_reports.py`, `dashboard_trends.py` and `assistant.py` render a category name with
 *     no locale in scope at all; that needs an export-side locale map, not a hook, and it is not
 *     covered here.
 *   * Whether the resolved name is CORRECT. This proves the glossary was consulted, nothing more.
 *
 * Run: node scripts/check-category-name-sites.mjs        (wired into the preflight)
 *      node scripts/check-category-name-sites.mjs --write  (rewrite the parked list deliberately)
 */

import { readFileSync, writeFileSync, readdirSync, statSync } from "node:fs";
import { dirname, join, relative } from "node:path";
import { fileURLToPath } from "node:url";

const __dirname = dirname(fileURLToPath(import.meta.url));
const ROOT = join(__dirname, "..");
const SRC = join(ROOT, "src");
const PARKED_FILE = join(__dirname, "category-name-sites.json");

const FIELD = "category_name";
/* THE SECOND SHAPE, and the reason it is narrow. A category also reaches a reader as `.name` on a
   `Category` row — `categories.map((c) => <Chip>{c.name}</Chip>)`. A rule on `.name` alone would
   fire on hundreds of innocent lines: measured on 8 September, five of the ten surviving raw
   `{x.name}` renders in this tree were income sources, investments, savings goals and account
   chips, not categories at all. So the rule is bound to the ITERATION rather than to the word: a
   `{x.name}` counts only when `x` was bound by a `.map()` over a collection whose own name says
   category. That is mechanical, it has no judgement in it, and it would have caught three of the
   five real sites this gate could not see. The other two carry no id to resolve against and are a
   data-shape question (#912). */
const MAP_BIND = /\.\s*map\(\s*\(?\s*(\w+)/;
/** The iteration is over categories when the word says so on the `.map(` line or just above it —
 *  `(categories ?? []).filter(…).map((category) =>` puts a chain between the two. */
const CATEGORY_WORD = /[Cc]ategor/;
const BIND_LOOKBACK = 2;
/** How far a `.map()` body may run before a `{x.name}` in it is someone else's `x`. */
const MAP_WINDOW = 30;
/** How far below a reference the resolver may sit and still be doing its job. */
const WINDOW = 4;
const RESOLVERS = ["catName(", "resolveName(", "useCategoryName"];
/** Written on, or directly above, a reference that is deliberately not a render. */
const MARKER = "category-name-ok:";

function walk(dir, out = []) {
  for (const entry of readdirSync(dir)) {
    const full = join(dir, entry);
    if (statSync(full).isDirectory()) {
      walk(full, out);
    } else if (/\.tsx?$/.test(entry) && !/\.test\.tsx?$/.test(entry)) {
      out.push(full);
    }
  }
  return out;
}

/** A line that only DECLARES the field, or writes something that is plainly not a database name. */
function isNotARender(line) {
  const s = line.trim();
  if (s.startsWith("//")) return true;
  /* TYPE DECLARATIONS ARE REMOVED, NOT USED TO SKIP THE LINE. The first version tested for
     `category_name: string` anywhere on the line and skipped the whole line, so a line carrying a
     type AND a render was invisible — which is how this gate's own first probe came back green on
     a file it could not see. Strip the declaration, then ask whether a reference survives. */
  const withoutTypes = s.replace(
    /category_name\??\s*:\s*(string|number|boolean)(\s*\|\s*(null|undefined))*/g,
    "",
  );
  if (!withoutTypes.includes(FIELD)) return true;
  // `category_name: ""` / `category_name: t("…")` — a row this file is building itself.
  if (/category_name\s*:\s*(""|''|`|t\()/.test(s)) return true;
  return false;
}

/**
 * Which lines sit inside a block comment.
 *
 * THE FIRST VERSION OF THIS FILE SKIPPED ONLY LINES STARTING WITH `*`, and the continuation lines
 * of a wrapped block comment do not. `figure-steps.ts` was parked on a sentence explaining the very
 * fix that had already landed there — a floor built out of prose, which would then have had to be
 * kept forever because it could never shrink.
 */
function commentLines(lines) {
  const inside = new Array(lines.length).fill(false);
  let open = false;
  for (let i = 0; i < lines.length; i++) {
    const line = lines[i];
    if (open) {
      inside[i] = true;
      if (line.includes("*/")) open = false;
      continue;
    }
    const start = line.indexOf("/*");
    if (start !== -1 && !line.includes("*/", start)) {
      open = true;
      // The opening line counts as comment only from `/*` onward; a field reference before it is
      // real code. Cheap and correct enough: flag it only when the field sits after the marker.
      inside[i] = line.indexOf(FIELD) > start;
    }
  }
  return inside;
}

function scan() {
  const found = {};
  for (const file of walk(SRC)) {
    const rel = relative(ROOT, file).replace(/\\/g, "/");
    if (rel.endsWith("src/lib/types.ts")) continue; // the API contract itself
    const lines = readFileSync(file, "utf8").split("\n");
    const inComment = commentLines(lines);
    const hits = [];
    for (let i = 0; i < lines.length; i++) {
      if (!lines[i].includes(FIELD)) continue;
      if (inComment[i] || isNotARender(lines[i])) continue;
      /* A DELIBERATE NON-SITE, marked where it lives. Parking one would put a line in the floor
         that can never come out, which turns the list from a measurement into a monument. The
         marker carries its reason on the same line, so the next reader does not have to trust it. */
      const above = lines.slice(Math.max(0, i - WINDOW), i + 1).join("\n");
      if (above.includes(MARKER)) continue;
      const near = lines.slice(Math.max(0, i - WINDOW), i + WINDOW + 1).join("\n");
      if (RESOLVERS.some((r) => near.includes(r))) continue;
      hits.push(i + 1);
    }
    /* THE SECOND PASS: a name rendered off a row the file is iterating as categories. Kept apart
       from the loop above so the first rule stays exactly what it was and this one can be read on
       its own. */
    for (let i = 0; i < lines.length; i++) {
      const bind = MAP_BIND.exec(lines[i]);
      if (!bind) continue;
      const context = lines.slice(Math.max(0, i - BIND_LOOKBACK), i + 1).join("\n");
      if (!CATEGORY_WORD.test(context)) continue;
      const varName = bind[1];
      const render = new RegExp(`\\{\\s*${varName}\\.name\\s*\\}`);
      for (let j = i; j < Math.min(lines.length, i + MAP_WINDOW); j++) {
        if (inComment[j] || !render.test(lines[j])) continue;
        const near = lines.slice(Math.max(0, j - WINDOW), j + WINDOW + 1).join("\n");
        if (RESOLVERS.some((r) => near.includes(r))) continue;
        if (
          lines
            .slice(Math.max(0, j - WINDOW), j + 1)
            .join("\n")
            .includes(MARKER)
        )
          continue;
        if (!hits.includes(j + 1)) hits.push(j + 1);
      }
    }
    hits.sort((a, b) => a - b);
    if (hits.length) found[rel] = hits;
  }
  return found;
}

const found = scan();
const total = Object.values(found).reduce((a, b) => a + b.length, 0);

if (process.argv.includes("--write")) {
  const parked = Object.fromEntries(
    Object.entries(found)
      .sort(([a], [b]) => a.localeCompare(b))
      .map(([f, lines]) => [f, lines.length]),
  );
  writeFileSync(
    PARKED_FILE,
    `${JSON.stringify({ _note: "Sites still rendering a raw category_name. This list only ever SHRINKS — see check-category-name-sites.mjs.", parked }, null, 2)}\n`,
  );
  console.log(`[category-names] wrote ${Object.keys(parked).length} file(s), ${total} site(s).`);
  process.exit(0);
}

let parked = {};
try {
  parked = JSON.parse(readFileSync(PARKED_FILE, "utf8")).parked ?? {};
} catch {
  console.error(`[category-names] FAILED — cannot read ${relative(ROOT, PARKED_FILE)}.`);
  process.exit(1);
}

const problems = [];
for (const [file, lines] of Object.entries(found)) {
  const allowed = parked[file];
  if (allowed === undefined) {
    problems.push(
      `NEW FILE ${file} renders ${lines.length} raw ${FIELD} (lines ${lines.join(", ")}).\n` +
        `    Resolve it with useCategoryName(id, fallback) — see components/dashboard/category-trend-card.tsx.`,
    );
  } else if (lines.length > allowed) {
    problems.push(
      `${file} went from ${allowed} to ${lines.length} raw ${FIELD} (lines ${lines.join(", ")}).`,
    );
  } else if (lines.length < allowed) {
    problems.push(
      `${file} is down to ${lines.length} from ${allowed} — good. Run --write and commit the list, ` +
        `so the floor moves with the work instead of drifting behind it.`,
    );
  }
}
for (const file of Object.keys(parked)) {
  if (!(file in found)) {
    problems.push(`${file} has no raw ${FIELD} left. Run --write and commit the list.`);
  }
}

const parkedTotal = Object.values(parked).reduce((a, b) => a + b, 0);
console.log(
  `[category-names] ${total} raw ${FIELD} site(s) in ${Object.keys(found).length} file(s); ` +
    `parked floor is ${parkedTotal}.`,
);
console.log(
  "[category-names] NOT MEASURED: a `.name` rendered off anything the file does not ITERATE as " +
    "categories (alert.label, a row passed in as a prop), a category row that carries no id to " +
    "resolve against, " +
    "the twelve backend sites with no locale in scope, and whether a resolved name is right.",
);

if (problems.length) {
  console.error("[category-names] FAILED:");
  for (const p of problems) console.error(`  - ${p}`);
  process.exit(1);
}
console.log("[category-names] OK");
