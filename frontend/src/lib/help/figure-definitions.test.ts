/**
 * What a figure means reaches the dashboard without the help articles (#1378).
 *
 * The panel behind a dashboard figure sits on seven dashboard cards, and it read `figureDefinition`
 * from `@/lib/help`, whose module imports `content.json` — every article of the help — for eighteen
 * short entries. What a route downloads is decided by its import lines, so the split is asserted on
 * those: SOURCE-READ, with comments stripped, so a note that names the old import cannot read as
 * the import being there.
 */
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";

import { figureDefinition } from "./figure-definitions";

// A MISSING FILE READS AS EMPTY rather than throwing: each assertion fails with its own sentence.
function raw(rel: string): string {
  try {
    return readFileSync(join(process.cwd(), "src", rel), "utf8");
  } catch {
    return "";
  }
}

function src(rel: string): string {
  const text = raw(rel);
  return text.replace(/\/\*[\s\S]*?\*\//g, "").replace(/^\s*\/\/.*$/gm, "");
}

function importsOf(text: string): string[] {
  return [...text.matchAll(/^import\b[^;]*?\bfrom\s+"([^"]+)"/gm)].flatMap((match) =>
    match[1] ? [match[1]] : [],
  );
}

// The modules that carry every article of the help.
const ARTICLE_MODULES = new Set(["@/lib/help", "@/lib/help/index", "@/lib/help/content.json"]);

describe("what a figure means", () => {
  it("reaches the figure panel without the module that carries the articles", () => {
    const imports = importsOf(src("components/dashboard/figure-explain.tsx"));
    expect(imports, "the panel reads the definitions from their own module").toContain(
      "@/lib/help/figure-definitions",
    );
    for (const spec of imports) {
      expect(ARTICLE_MODULES.has(spec), `${spec} brings every help article along`).toBe(false);
    }
  });

  it("is read from its own generated file, and the article corpus no longer carries it", () => {
    const imports = importsOf(src("lib/help/figure-definitions.ts"));
    expect(imports).toEqual(["./figure-definitions.json"]);
    const corpus = raw("lib/help/content.json");
    expect(corpus, "content.json is generated").not.toBe("");
    expect("figures" in JSON.parse(corpus), "the corpus still carries the definitions").toBe(false);
  });

  it("still gives a traced figure its sentence and its page", () => {
    const netWorth = figureDefinition("net_worth.v1");
    expect(netWorth?.definition).toBeTruthy();
    expect(netWorth?.page).toBeTruthy();
    expect(figureDefinition("no_such_figure.v1")).toBeNull();
    expect(figureDefinition(null)).toBeNull();
  });
});
