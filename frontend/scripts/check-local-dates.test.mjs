/**
 * The gate's halves, held on fixtures (#1834): a calendar day read through UTC is refused, as
 * before; so is the browser's calendar in a new place — `new Date()` read at once as a day, or a
 * parameter defaulting to it — while the places listed before the rule pass at their count, and a
 * count above what its file holds is refused, so the list only shrinks. Since #1992 also a
 * `new Date()` held in a name and read as a day further down, a month start of it, a date-fns
 * getter of it and `isToday`, everywhere but `lib/dates.ts`. Since #2108 also a `new Date()`
 * handed to the budget month's helpers or the salary cycle. Since #2118 also one held under a type,
 * in a typed memo or in state, and one handed to `isSameDay` or `toIsoDate`. Since #2157 the list is
 * empty: the last four files read the installation's day.
 */
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

import { describe, expect, it } from "vitest";

import { KNOWN, findingsOver, sitesIn } from "./check-local-dates.mjs";

const FRONTEND = join(dirname(fileURLToPath(import.meta.url)), "..");

describe("the local-dates gate", () => {
  it("finds the two shapes #1834 measured, and leaves the installation's day alone", () => {
    const source = [
      "export function daysUntil(value: string | Date, now: Date = new Date()): number {",
      "  new Date(valuedAt).toDateString() === new Date().toDateString()",
      "  const year = new Date().getFullYear();",
      "export function daysUntil(value: string | Date, now: Date = installationToday()): number {",
      "  valuedAt.slice(0, 10) === todayIso()",
      "  const started = new Date().getTime();",
      "  const at = new Date().toISOString();",
      "  const day = d.toISOString().slice(0, 10);",
    ].join("\n");
    expect(sitesIn(source).map((s) => [s.line, s.kind])).toEqual([
      [1, "browser"],
      [2, "browser"],
      [3, "browser"],
      [8, "utc"],
    ]);
  });

  it("finds the shapes #1992 measured on the phone and the cards, and leaves their fix alone", () => {
    const source = [
      "  const now = new Date();",
      "  return { year: now.getFullYear(), month: now.getMonth() };",
      "  const today = useMemo(() => new Date(), []);",
      "  const end = new Date(today.getFullYear(), today.getMonth() + 1, 0);",
      "  const started = new Date();",
      "  const ms = Date.now() - started.getTime();",
      "  return parsed ? startOfMonth(parsed) : startOfMonth(new Date());",
      "  getMonth(new Date()) === idx && getYear(new Date()) === viewYear",
      "  : isToday(d)",
      "  isToday,",
      "  const now = installationToday();",
      "  return startOfMonth(installationToday());",
      "  const monthKey = monthKeyOf(installationToday());",
      "  const month = monthKeyOf(new Date(year, m - 1, 1));",
    ].join("\n");
    expect(sitesIn(source).map((s) => [s.line, s.kind])).toEqual([
      [1, "browser"],
      [3, "browser"],
      [7, "browser"],
      [8, "browser"],
      [9, "browser"],
    ]);
  });

  it.each([
    ["read at once", "const month = new Date().getMonth();"],
    ["held in a name", "const now = new Date();\nconst day = now.getDate();"],
    ["held in a memo", "const today = useMemo(() => new Date(), []);\ntoday.getFullYear();"],
    ["a month start", "const first = startOfMonth(new Date());"],
    ["a date-fns getter", "const isNow = getMonth(new Date()) === idx;"],
    ["date-fns' isToday", "const lit = isToday(d);"],
    ["as a budget month (#2108)", "const monthKey = monthKeyOf(new Date());"],
    ["as a month's state (#2108)", 'if (monthState(monthKey, new Date()) !== "past") return;'],
    ["as a salary cycle (#2108)", "const cycle = currentCycle(anchor, new Date());"],
  ])("refuses the browser's day %s in a new place (#1992)", (_shape, source) => {
    const findings = findingsOver({ "src/new.tsx": source }, {});
    expect(findings.map((f) => [f.file, f.line, f.kind])).toEqual([["src/new.tsx", 1, "browser"]]);
  });

  it.each([
    ["held under a type", "const now: Date = new Date();\nreturn now.getFullYear();"],
    [
      "held in a typed memo",
      "const today = useMemo<Date>(() => new Date(), []);\ntoday.getMonth();",
    ],
    ["held in state", "const [today] = useState(() => new Date());\nreturn today.getDate();"],
    ["held in typed state", "const [now, setNow] = useState<Date>(new Date());\nnow.getDay();"],
    ["compared as a day", "const lit = isSameDay(parseISO(iso), new Date());"],
    ["written as a day", "const iso = toIsoDate(new Date());"],
    ["as a budget month", "const monthKey = monthKeyOf(new Date());"],
  ])("refuses the browser's day %s (#2118)", (_shape, source) => {
    const findings = findingsOver({ "src/new.tsx": source }, {});
    expect(findings.map((f) => [f.file, f.line, f.kind])).toEqual([["src/new.tsx", 1, "browser"]]);
  });

  it("leaves the installation's day alone in the shapes #2118 taught the gate", () => {
    const source = [
      "const now: Date = installationToday();",
      "return now.getFullYear();",
      "const [today] = useState(() => installationToday());",
      "return today.getDate();",
      "const lit = isSameDay(parseISO(iso), installationToday());",
      "const iso = toIsoDate(new Date(year, month, 1));",
      "const [started] = useState(() => new Date());",
      "const ms = Date.now() - started.getTime();",
    ].join("\n");
    expect(sitesIn(source)).toEqual([]);
  });

  it("follows a held name only to its next declaration", () => {
    const source = [
      "  const now = new Date();",
      "  const started = now.getTime();",
      "  const now = installationToday();",
      "  return now.getFullYear();",
    ].join("\n");
    expect(sitesIn(source)).toEqual([]);
  });

  it("leaves the one home of the installation's day alone", () => {
    const home = "const now = new Date();\nreturn now.getFullYear();";
    expect(findingsOver({ "src/lib/dates.ts": home }, {})).toEqual([]);
    expect(findingsOver({ "src/lib/elsewhere.ts": home }, {})).toHaveLength(1);
  });

  it("refuses a new place, passes a listed one at its count, and refuses a stale count", () => {
    const readsTheBrowser = "const year = new Date().getFullYear();";
    const files = {
      "src/new.tsx": readsTheBrowser,
      "src/listed.tsx": readsTheBrowser,
      "src/fixed.tsx": "const year = installationToday().getFullYear();",
    };
    const findings = findingsOver(files, { "src/listed.tsx": 1, "src/fixed.tsx": 1 });
    expect(findings.map((f) => [f.file, f.kind])).toEqual([
      ["src/new.tsx", "browser"],
      ["src/fixed.tsx", "stale"],
    ]);
    // One more in a listed file is a new place too.
    const twice = { "src/listed.tsx": `${readsTheBrowser}\n${readsTheBrowser}` };
    expect(findingsOver(twice, { "src/listed.tsx": 1 })).toHaveLength(2);
  });

  it("lists no file: the last four read the installation's day (#2157)", () => {
    const four = [
      "src/components/dashboard/card-states.tsx",
      "src/components/dashboard/error-state.tsx",
      "src/components/layout/activity-row.tsx",
      "src/components/layout/header.tsx",
    ];
    const files = Object.fromEntries(
      four.map((file) => [file, readFileSync(join(FRONTEND, file), "utf8")]),
    );
    expect(findingsOver(files, {})).toEqual([]);
    expect(KNOWN).toEqual({});
  });
});
