/**
 * ONE KEY FOR THE SENTENCE ABOUT THE BANK CONNECTION (#1885), the designer's condition of 1 October
 * 2026 on country and time zone: the sentence stands on the welcome card, in the accounts panel, at
 * Enable Banking and on the phone, and all four must read it from one key so it cannot drift apart.
 * They do through one component, `BankRouteNotice`; this holds that shape: the four render it, and
 * no other file names the route keys.
 */
import { describe, expect, it } from "vitest";
import { readFileSync, readdirSync, statSync } from "node:fs";
import { join, relative } from "node:path";

const SRC = join(process.cwd(), "src");
const PLACES = [
  "components/dashboard/onboarding-card.tsx",
  "components/dashboard/accounts-panel.tsx",
  "components/settings/sections/enable-banking.tsx",
  "components/mobile/screens/mobile-settings.tsx",
];
const KEYS = ["connectBank.routeSimplefin", "connectBank.routeImportOnly"];

function sources(dir: string): string[] {
  return readdirSync(dir).flatMap((name) => {
    const path = join(dir, name);
    if (statSync(path).isDirectory()) return sources(path);
    return /\.tsx?$/.test(name) && !name.includes(".test.") ? [path] : [];
  });
}

describe("the sentence about the bank connection", () => {
  it.each(PLACES)("%s renders the one notice", (place) => {
    expect(readFileSync(join(SRC, place), "utf8")).toMatch(/<BankRouteNotice\b/);
  });

  it("is spelled in one file only", () => {
    const naming = sources(SRC)
      .filter((file) => KEYS.some((key) => readFileSync(file, "utf8").includes(key)))
      .map((file) => relative(SRC, file));
    expect(naming).toEqual(["components/bank-route-notice.tsx"]);
  });
});
