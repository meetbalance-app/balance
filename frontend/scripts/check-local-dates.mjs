#!/usr/bin/env node
/**
 * check-local-dates — a CALENDAR date is read from the local clock, never through UTC.
 *
 * MEASURED, and it is the defect that came out from under her ruling of 13 August rather than
 * one anybody set out to find. `Date.prototype.toISOString()` converts to UTC before it prints,
 * so `.slice(0, 10)` and `.split("T")[0]` on its result give the UTC calendar day. In
 * Europe/Amsterdam that is the PREVIOUS day between midnight and 01:00 in winter and 02:00 in
 * summer — a two-hour window every night in which:
 *
 *     new Date(2026, 8, 1, 0, 30).toISOString().slice(0, 10)  ->  "2026-08-31"
 *
 * Eleven sites did it. What they produced in that window: a manual transaction opening with
 * yesterday already filled in, an asset valuation dated a day early, a receipt carrying the wrong
 * date in its own filename, a new report dated the day before with a range starting a month
 * early, and three twelve-month windows that quietly grew a month.
 *
 * WHY A GATE AND NOT A NOTE. The eleven were written by people who each had a Date in hand and
 * wanted the day off it, which is what `toISOString().slice(0, 10)` looks like it does. Nothing
 * in the expression says UTC. `toIsoDate` in `lib/utils.ts` has read the local date since it was
 * written, and the only thing standing between the two is knowing that.
 *
 * WHAT IT FLAGS: `toISOString()` immediately narrowed to a date — `.slice(0, 10)`,
 * `.slice(0,10)`, `.substring(0, 10)` or `.split("T")[0]`. A bare `toISOString()` is left alone:
 * a full UTC timestamp is the right thing for a log line, an `at:` field or a React key, and
 * three sites use it that way on purpose.
 *
 * WHAT IT CANNOT SEE, so a green run is not mistaken for a proof: a UTC date built in two
 * statements (`const iso = d.toISOString(); iso.slice(0, 10)`), and any date arithmetic done on
 * the server side of the wire. Both are outside a one-line regex, and neither has ever appeared
 * in this tree.
 *
 * AND NOT THE BROWSER'S CALENDAR EITHER (#1834). Since #1799 the day is the installation's, in its
 * own zone: a reader in another zone than the installation reads the browser's day a day off
 * around midnight. `daysUntil` took "today" from a parameter that defaulted to `new Date()`, and
 * the investments card asked `new Date().toDateString()` whether a valuation was today. So two
 * more shapes are flagged: `new Date()` read at once as a calendar day (`.toDateString()`,
 * `.getFullYear()`, `.getMonth()`, `.getDate()`, `.getDay()`), and a parameter whose default is
 * `new Date()`. The installation's day comes from `lib/dates`: `installationToday()`, `todayIso()`
 * and, for an instant, `instantIsoDate()`. The places that read the browser's calendar before this
 * rule were listed in `KNOWN` with their count per file: a new one is refused, and the list only
 * shrinks — a count above what a file holds is refused too, so the list says what is there. The
 * last four (the two stale lines, the activity list and the account menu's year) left it in #2157.
 *
 * AND THE SHAPES THE PHONE AND THE CARDS HAD (#1992). The period picker, the spending pulse and
 * the trend cards kept `new Date()` in a name (`const now = new Date();`, or a `useMemo` of it)
 * and read its year and month further down, and the date picker asked `startOfMonth(new Date())`
 * and date-fns' `isToday`, which compares with the browser's day. So a held `new Date()` is
 * followed by its name to its next declaration, and flagged on its own line when it is read as a
 * day before that; so are a date-fns month or day boundary or getter of `new Date()` and the
 * date-fns predicates against now. `lib/dates.ts` is exempt: it is where the installation's day is
 * made out of the browser's instant. Not seen: a held name passed on to a helper that reads the
 * day (`buildWindow(…, now)`), and a name followed by spelling rather than by scope.
 *
 * AND THE BUDGET MONTH AND THE SALARY CYCLE (#2108). The Budgets screen, its head, its line under
 * the board, its pill clause, the dashboard's Budgets card and the salary cycle handed a fresh
 * `new Date()` to `monthKeyOf`, `monthState`, `monthStanding` or `currentCycle`, each of which
 * reads the day off the date it is given; that hand-over is flagged too.
 *
 * AND THE SHAPES IT DID NOT READ (#2118). A held `new Date()` under a `: Date` annotation, in a
 * `useMemo<Date>` or in a `useState` (`const [now] = useState(() => new Date())`) went unseen, and so
 * did a fresh `new Date()` handed to date-fns' `isSameDay` or to `toIsoDate`; all are flagged now.
 */
import { readdirSync, readFileSync, statSync } from "node:fs";
import { join, relative } from "node:path";

const ROOT = "src";

/** `toISOString()` followed immediately by a narrowing to the calendar day. */
export const UTC_DATE =
  /\.toISOString\(\)\s*\.\s*(?:slice\(\s*0\s*,\s*10\s*\)|substring\(\s*0\s*,\s*10\s*\)|split\(\s*"T"\s*\)\s*\[\s*0\s*\])/;

/** The browser's clock read at once as a calendar day, or taken as a parameter's default (#1834). */
export const BROWSER_DAY = [
  /\bnew Date\(\)\s*\.\s*(?:toDateString|getFullYear|getMonth|getDate|getDay)\(/,
  /[(,]\s*\w+\s*(?::\s*Date\s*)?=\s*new Date\(\)\s*[,)]/,
  /(?<![.\w])(?:(?:startOf|endOf)\w+|getYear|getMonth|getDate|getDay)\(\s*new Date\(\)\s*[,)]/,
  /(?<![.\w])is(?:Today|Tomorrow|Yesterday|This(?:Week|Month|Quarter|Year))\(/,
  /(?<![.\w])(?:monthKeyOf|monthState|monthStanding|currentCycle|isSameDay|toIsoDate)\((?:[^()]|\([^()]*\))*\bnew Date\(\)\s*[,)]/,
];

/** `new Date()` kept in a name — `const now = new Date();` or a `useMemo` of it (#1992), typed
 *  or not, or the first name a `useState` of it hands back (#2118). */
const HELD =
  /\b(?:const|let|var)\s+(?:(\w+)\s*(?::\s*Date\s*)?|\[\s*(\w+)\s*(?:,\s*\w+\s*)?\])\s*=\s*(?:new Date\(\)\s*[;,]|useMemo(?:<Date>)?\(\s*\(\)\s*=>\s*new Date\(\)\s*,|useState(?:<Date>)?\(\s*(?:\(\)\s*=>\s*)?new Date\(\)\s*\))/;

/** The one home of the installation's day, which makes it out of the browser's instant. */
const HOME = "src/lib/dates.ts";

/** Where the browser's calendar was read before #1834, or in a shape #1992 taught the gate, per
 *  file: the list only shrinks, and since #2157 it is empty. */
export const KNOWN = {};

/** The lines of one source that read a calendar day through UTC, or off the browser's calendar. */
export function sitesIn(source) {
  const sites = [];
  const lines = source.split("\n");
  lines.forEach((text, i) => {
    if (UTC_DATE.test(text)) sites.push({ line: i + 1, kind: "utc", text: text.trim() });
    else if (BROWSER_DAY.some((rx) => rx.test(text)) || heldAsDay(lines, i))
      sites.push({ line: i + 1, kind: "browser", text: text.trim() });
  });
  return sites;
}

/** Whether line `i` keeps `new Date()` in a name a later line reads as a day before the name is
 *  declared again. */
function heldAsDay(lines, i) {
  const held = HELD.exec(lines[i]);
  const name = held?.[1] ?? held?.[2];
  if (!name) return false;
  const declared = new RegExp(String.raw`\b(?:const|let|var)\s+${name}\b`);
  const read = new RegExp(
    String.raw`\b${name}\s*\.\s*(?:toDateString|getFullYear|getMonth|getDate|getDay)\(`,
  );
  for (const text of lines.slice(i + 1)) {
    if (declared.test(text)) return false;
    if (read.test(text)) return true;
  }
  return false;
}

/**
 * Every finding over `files` (repo-relative path -> source): each UTC day, each browser day in a
 * file `known` does not list or beyond its count, and each `known` count above what its file holds.
 */
export function findingsOver(files, known = KNOWN) {
  const findings = [];
  const browser = {};
  for (const [file, source] of Object.entries(files)) {
    for (const site of sitesIn(source)) {
      if (site.kind === "utc") findings.push({ file, ...site });
      else if (file !== HOME) (browser[file] ??= []).push(site);
    }
  }
  for (const [file, sites] of Object.entries(browser)) {
    if (sites.length > (known[file] ?? 0))
      findings.push(...sites.map((site) => ({ file, ...site })));
  }
  for (const [file, count] of Object.entries(known)) {
    const held = browser[file]?.length ?? 0;
    if (held < count) {
      findings.push({
        file,
        line: 0,
        kind: "stale",
        text: `KNOWN says ${count}, the file holds ${held}: lower it to ${held}`,
      });
    }
  }
  return findings;
}

function walk(dir, out = []) {
  for (const entry of readdirSync(dir)) {
    const full = join(dir, entry);
    if (statSync(full).isDirectory()) {
      if (entry === "node_modules" || entry === ".next") continue;
      walk(full, out);
    } else if (/\.tsx?$/.test(entry) && !/\.test\.tsx?$/.test(entry)) {
      out.push(full);
    }
  }
  return out;
}

function main() {
  const files = Object.fromEntries(
    walk(ROOT).map((file) => [relative(".", file), readFileSync(file, "utf8")]),
  );
  const findings = findingsOver(files);

  if (findings.length) {
    console.error(
      `[local-dates] ${findings.length} calendar date(s) read through UTC or off the browser's calendar:`,
    );
    for (const f of findings) console.error(`  - ${f.file}:${f.line}\n      ${f.text}`);
    console.error(
      "\nFix: `toIsoDate(d)` from lib/utils — it builds the string from the local year, month and\n" +
        "day, which is the date the reader is looking at. For a window of whole months use\n" +
        "`lastWholeMonths(n)`, which is the board's one definition of that span.\n" +
        "A full `toISOString()` with no slice is fine and is not flagged: a UTC timestamp is the\n" +
        "right thing for a log line or an `at:` field.\n" +
        "Today is the INSTALLATION'S day (#1834): `installationToday()` or `todayIso()` from\n" +
        "lib/dates, and `instantIsoDate(moment)` for the day of an instant — never `new Date()`\n" +
        "read as a day, held in a name or not, nor a parameter that defaults to it (#1992: nor\n" +
        "`startOfMonth(new Date())`; `isSameDay(d, installationToday())` for date-fns' `isToday`;\n" +
        "#2108: nor `monthKeyOf(new Date())`, `monthState(key, new Date())` and their siblings).",
    );
    process.exit(1);
  }

  console.log(
    `[local-dates] ${Object.keys(files).length} file(s); no calendar date is read through UTC, and` +
      ` no new place reads the browser's calendar (${Object.keys(KNOWN).length} file(s) listed)`,
  );
  console.log(
    "  NOT CHECKED, so a green run is not read as more than it is: a UTC date assembled across\n" +
      "  two statements, a `new Date()` held in a name and handed to a helper that reads the day,\n" +
      "  a name followed by its spelling rather than its scope, and anything the server computes.",
  );
}

if (process.argv[1] && /check-local-dates\.mjs$/.test(process.argv[1])) main();
