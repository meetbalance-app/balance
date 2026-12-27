/**
 * The PWA manifest is static per build, so it stays in the repo's source language (#444).
 *
 * It shipped `"lang": "nl"` and three Dutch shortcut names to every reader, whatever locale the
 * app ran in — a manifest cannot read the runtime locale, so the only honest choice is English.
 */
import { describe, it, expect } from "vitest";
import { readFileSync } from "node:fs";
import { join } from "node:path";

const manifest = JSON.parse(
  readFileSync(join(process.cwd(), "public/manifest.webmanifest"), "utf8"),
) as { lang: string; shortcuts: { name: string; short_name?: string; url: string }[] };

describe("the PWA manifest ships one language, and it is the source language", () => {
  it("declares English", () => {
    expect(manifest.lang).toBe("en");
  });
  it("names its shortcuts in English", () => {
    expect(manifest.shortcuts.map((s) => s.name)).toEqual(["Transactions", "Insights", "Settings"]);
  });
  /* AN INSTALLED SHORTCUT OUTLIVES THE PAGE IT NAMED. Reports became Insights (her brief of 25
     September 2026); a shortcut left on /reports would reach it through a redirect on every tap. */
  it("opens the pages as they are called now", () => {
    expect(manifest.shortcuts.map((s) => s.url)).toEqual([
      "/transactions",
      "/insights",
      "/settings",
    ]);
  });
});
