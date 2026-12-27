/**
 * No screen decides a whole month from the ledger's first booking itself (#1744).
 *
 * A month counts only when the ledger reaches its 1st (#1538). The server applies that rule per
 * scope (`observed_months`, `GET /dashboard/first-whole-month`): the dashboard's figures on the
 * cashflow filter, the envelope board on its spend filters. Eight places on the client applied it
 * again, to `/transactions/date-range`, which counts every account: a hand-kept account with older
 * bookings made a month whole there that the figures beside it had seen only part of. Each wrote it
 * as "the first booking on or before the month's 1st", so that is what this looks for, in every
 * source file under `src` but the tests.
 *
 * NOT A MONTH, and so not looked for: the report head's compared window, which starts no earlier
 * than the first booking DAY (the planner's `data_from`), and the daily-spend cards, which count
 * the days from the cashflow's first booking day (#1975). Both ask for a day, not for a month.
 */
import { readdirSync, readFileSync, statSync } from "node:fs";
import { join, relative } from "node:path";
import { describe, expect, it } from "vitest";

const SRC = join(process.cwd(), "src");
/* The first booking, under the two names the copies gave it, set on or before something. */
const SELF_JUDGED = /\b(earliest|ledgerStart)\s*<=/;

function sources(dir: string): string[] {
  return readdirSync(dir).flatMap((name) => {
    const path = join(dir, name);
    if (statSync(path).isDirectory()) return sources(path);
    return /\.(ts|tsx)$/.test(name) && !/\.test\.(ts|tsx)$/.test(name) ? [path] : [];
  });
}

// Comments out first, so a sentence that describes the rule cannot read as applying it.
function code(path: string): string {
  return readFileSync(path, "utf8")
    .replace(/\/\*[\s\S]*?\*\//g, "")
    .replace(/^\s*\/\/.*$/gm, "");
}

describe("the whole month is the server's (#1744)", () => {
  it("no source file sets the first booking against a month's 1st", () => {
    const found = sources(SRC).flatMap((path) =>
      code(path)
        .split("\n")
        .filter((line) => SELF_JUDGED.test(line))
        .map((line) => `${relative(SRC, path)}: ${line.trim()}`),
    );
    expect(found).toEqual([]);
  });
});
