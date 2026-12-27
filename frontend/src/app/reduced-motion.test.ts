import { readFileSync } from "node:fs";
import { join } from "node:path";

import { describe, expect, it } from "vitest";

/**
 * TOETS T8 — `prefers-reduced-motion` switches every transition off (her `beweging.md`).
 *
 * A source test, the shape of `print-css-invariants.test.ts`: jsdom evaluates no media query,
 * and the rule is a blanket in `globals.css` — one `@media (prefers-reduced-motion: reduce)`
 * block that puts every transition and animation on 1ms with `!important`, because a component
 * that names its own duration in a utility class beats a polite rule every time. What this pins:
 * the blanket exists, covers `*`, `*::before` and `*::after`, carries `!important` on each of its
 * declarations, and ends the named loops at their final frame (`animation: none`); every other
 * animation runs once for 1ms under the same blanket, which is her mechanism.
 */
const CSS_SOURCE = readFileSync(join(process.cwd(), "src/app/globals.css"), "utf8");
/* A comment is not a rule: the notes around the blanket quote its own declarations. */
const CSS = CSS_SOURCE.replace(/\/\*[\s\S]*?\*\//g, "");

/** The body of every `@media (prefers-reduced-motion: reduce)` block, braces balanced. */
function reducedMotionBlocks(css: string): string[] {
  const blocks: string[] = [];
  const re = /@media\s*\(\s*prefers-reduced-motion\s*:\s*reduce\s*\)\s*\{/g;
  for (const m of css.matchAll(re)) {
    let depth = 1;
    let i = m.index + m[0].length;
    const start = i;
    while (i < css.length && depth > 0) {
      if (css[i] === "{") depth++;
      else if (css[i] === "}") depth--;
      i++;
    }
    blocks.push(css.slice(start, i - 1));
  }
  return blocks;
}

/** `selector { declarations }` pairs of one block body (one level deep is all the blanket has). */
function rulesOf(body: string): Array<{ selector: string; declarations: string }> {
  const out: Array<{ selector: string; declarations: string }> = [];
  for (const m of body.matchAll(/([^{}]+)\{([^{}]*)\}/g)) {
    out.push({ selector: m[1]!.trim(), declarations: m[2]!.trim() });
  }
  return out;
}

const BLOCKS = reducedMotionBlocks(CSS);
const RULES = BLOCKS.flatMap(rulesOf);
const BLANKET = RULES.find((r) => /^\*\s*,\s*\*::before\s*,\s*\*::after$/.test(r.selector));

describe("TOETS T8 — prefers-reduced-motion switches every transition off", () => {
  it("carries one blanket over every element and its pseudo-elements", () => {
    expect(BLOCKS.length, "the instrument: the media query exists").toBeGreaterThan(0);
    expect(BLANKET, "a `*, *::before, *::after` rule inside it").toBeDefined();
  });

  it("puts every transition and animation on 1ms, and says !important on each line", () => {
    const declarations = (BLANKET?.declarations ?? "")
      .split(";")
      .map((d) => d.trim())
      .filter(Boolean);
    const want: Record<string, RegExp> = {
      "transition-duration": /^transition-duration\s*:\s*1ms\s*!important$/,
      "transition-delay": /^transition-delay\s*:\s*0m?s\s*!important$/,
      "animation-duration": /^animation-duration\s*:\s*1ms\s*!important$/,
      "animation-iteration-count": /^animation-iteration-count\s*:\s*1\s*!important$/,
      "animation-delay": /^animation-delay\s*:\s*0m?s\s*!important$/,
    };
    for (const [name, shape] of Object.entries(want)) {
      const line = declarations.find((d) => d.startsWith(name));
      expect(line, `the blanket sets ${name}`).toBeDefined();
      expect(
        line,
        `${name} is 1ms/0/1 and !important — a utility class beats a polite rule`,
      ).toMatch(shape);
    }
  });

  it("ends every loop at its final frame instead of running it once", () => {
    /* A loop that ran 1ms once would freeze mid-blank; `animation: none` shows the final frame.
       The three named here are the loops the stylesheet declares (`infinite`, the shimmer). */
    const ended = new Set(
      RULES.filter((r) => /animation\s*:\s*none/.test(r.declarations)).flatMap((r) =>
        r.selector.split(",").map((s) => s.trim()),
      ),
    );
    for (const loop of [".skeleton", ".animate-drawer-in", ".animate-fade-up"]) {
      expect(ended.has(loop), `${loop} is ended with animation: none`).toBe(true);
    }
    /* A loop the blanket does not name still stops: `animation-iteration-count: 1` and the 1ms
       duration run it once and return the element to its base style — `.pulse-dot::after` is
       the case, and that is her rule's own mechanism, not a gap. */
  });
});
