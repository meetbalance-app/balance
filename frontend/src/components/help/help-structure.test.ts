/**
 * What deel 2 rearranged, asserted where no render can reach it.
 *
 * THE START PAGE POINTS AT PAGES BY ID, and a wrong id renders NOTHING: the questions and the
 * route both skip an entry whose page cannot be found, because a broken row is worse than a
 * missing one on a surface a reader turns to when they are already stuck. That silence is exactly
 * why it is asserted here — rename a markdown file and the question about it disappears from the
 * top of the help with no error anywhere.
 *
 * FOUR GROUPS, EACH WITH A QUESTION. Five became four because the fifth said WHEN rather than
 * WHAT, and the tiles now carry the question the group answers rather than a list of their first
 * two articles. Both are one edit away from being undone by someone tidying.
 */
import { describe, expect, it } from "vitest";
import { readFileSync } from "node:fs";
import { join } from "node:path";

import { HELP_UI } from "@/components/help/help-ui";
import { HELP_GROUPS, helpPage } from "@/lib/help";
import { HELP_CATALOGUE } from "@/lib/help/catalogue";

const has = (id: string) => HELP_CATALOGUE.some((page) => page.id === id);

describe("the start page's own links", () => {
  it("asks five questions, and every one opens a page that exists", () => {
    expect(HELP_UI.questions).toHaveLength(5);
    for (const item of HELP_UI.questions) {
      expect(has(item.page), `no help page with id "${item.page}" for "${item.q}"`).toBe(true);
      expect(item.q.endsWith("?") || item.q.endsWith("."), "a question in the reader's words").toBe(
        true,
      );
    }
  });

  it("routes three steps, and every one opens a page that exists", () => {
    expect(HELP_UI.route).toHaveLength(3);
    for (const item of HELP_UI.route) {
      expect(has(item.page), `no help page with id "${item.page}" for step "${item.step}"`).toBe(
        true,
      );
    }
  });
});

describe("four groups, each with the question it answers", () => {
  it("is four, and 'Getting started' is not one of them", () => {
    expect(HELP_GROUPS).toHaveLength(4);
    expect(HELP_GROUPS.map((group) => group.id)).not.toContain("start");
  });

  it("gives every group a question rather than a list of its contents", () => {
    for (const group of HELP_GROUPS) {
      expect(group.line, `${group.id} has no line`).toBeTruthy();
      expect(group.line.endsWith("?"), `${group.id}'s line is not a question: ${group.line}`).toBe(
        true,
      );
    }
  });

  it("leaves no group empty — a tile counting zero promises nothing", () => {
    for (const group of HELP_GROUPS) {
      const count = HELP_CATALOGUE.filter((page) => page.group === group.id).length;
      expect(count, `${group.id} holds no pages`).toBeGreaterThan(0);
    }
  });
});

describe("three navigations, three places", () => {
  const src = readFileSync(join(process.cwd(), "src/components/help/help-screen.tsx"), "utf8")
    .replace(/\/\*[\s\S]*?\*\//g, "")
    .replace(/^\s*\/\/.*$/gm, "");

  it("keeps 'On this page' off the phone", () => {
    // Her rule: above a long page a second list before the text begins is a wall between the
    // reader and what they opened. It is `hidden` until `xl`, and `xl` rather than `lg` because
    // three columns at `lg` leave the article too narrow to read.
    const column = src.match(/aria-label=\{HELP_UI\.onThisPage\}[\s\S]{0,400}?className="([^"]*)"/);
    expect(column, "the On this page column must be findable").not.toBeNull();
    expect(column![1]).toMatch(/\bhidden\b/);
    expect(column![1]).toMatch(/\bxl:block\b/);
  });

  it("shows only the group you are in beside an article", () => {
    // `pagesInGroup(page.group, lang)` and not `HELP_GROUPS.map` — the whole index beside an
    // article is the second table of contents this rearrangement removed. (`lang` since #496: the
    // group is listed in the language the reader reads the help in; `cloud` since #2874: a hosted
    // reader's group has no self-hosting page.)
    expect(src).toContain("pagesInGroup(page.group, lang, cloud)");
  });
});

/**
 * The drawings. Her one non-negotiable is that they render INLINE — `var(--c-fig-…)` does not
 * resolve inside an `<img>`, so an image keeps the light palette in the dark theme.
 *
 * WHAT THESE HOLD, and it is deliberately not "the drawing looks right": that is a job for the
 * eye and for the design harness. What can rot silently is the JOIN — a corpus naming a drawing the
 * registry does not hold, a registry entry nothing draws, or the twelve colours going missing
 * from one theme while the other keeps them. Each of those is invisible on a screenshot of the
 * theme that still works.
 */
describe("the help drawings", () => {
  const figuresIndex = readFileSync(
    join(process.cwd(), "src/components/help/figures/index.ts"),
    "utf8",
  );
  // `.flatMap` over the group rather than `.map`, because `noUncheckedIndexedAccess` types a
  // capture group as `string | undefined` — and a `Set<string | undefined>` cannot be asked
  // whether it holds a `string`. Dropping the impossible case here keeps both sets one type.
  const registered = new Set(
    [...figuresIndex.matchAll(/^\s*"([a-z0-9-]+)":/gm)].flatMap((match) =>
      match[1] ? [match[1]] : [],
    ),
  );
  // Through `helpPage` rather than a new export: `lib/help` keeps its parsed pages private on
  // purpose, and a test is the last place that should widen a module's surface.
  const named = new Set(
    HELP_CATALOGUE.flatMap(
      (entry) =>
        helpPage(entry.id)?.blocks.flatMap((block) =>
          block.type === "figure" ? [block.id] : [],
        ) ?? [],
    ),
  );

  it("draws every figure the corpus names", () => {
    // The generator already refuses to WRITE an unknown id; this holds the other direction of the
    // same join, after generation, where a deleted component would otherwise render nothing.
    for (const id of named) {
      expect(registered.has(id), `":::figure ${id}" names no component`).toBe(true);
    }
  });

  it("names every figure it registers", () => {
    // A drawing nobody references is a drawing nobody will notice breaking. Not a style rule:
    // `knip` cannot see it either, because the registry does reference the component.
    for (const id of registered) {
      expect(named.has(id), `${id} is registered but no page names it`).toBe(true);
    }
  });

  it("carries the twelve figure colours in BOTH themes", () => {
    // Twelve values, twice. A drawing that follows the theme is the requirement; a token that
    // exists in `:root` and not in `.dark` fails only in the theme nobody screenshotted.
    const css = readFileSync(join(process.cwd(), "src/app/globals.css"), "utf8");
    const light = css.slice(css.indexOf(":root {"), css.indexOf(".dark {"));
    const dark = css.slice(css.indexOf(".dark {"));
    const names = [
      ...new Set([...css.matchAll(/--c-fig-[a-z-]+/g)].map((match) => match[0])),
    ].sort();
    expect(names, "her four inks, each with a -bg and a -line").toHaveLength(12);
    for (const name of names) {
      expect(light.includes(`${name}:`), `${name} missing from the light theme`).toBe(true);
      expect(dark.includes(`${name}:`), `${name} missing from the dark theme`).toBe(true);
    }
  });
});

/**
 * THE SMART MODEL'S SECTION HAS A WAY IN (#1315). Of the explicit anchors on *How Balance learns*,
 * `#the-smart-model` was the one nothing pointed at, so a reader of the four steps met "a model" and
 * no route to what it trains on. Read from the generated corpus, which is what the reader gets.
 */
describe("the smart model's section", () => {
  it("is linked from the page that walks the four steps and from the glossary", () => {
    for (const id of ["categories-and-rules", "glossary"]) {
      expect(
        JSON.stringify(helpPage(id)),
        `${id} has no link to how-balance-learns#the-smart-model`,
      ).toContain("/help?p=how-balance-learns#the-smart-model");
    }
  });
});
