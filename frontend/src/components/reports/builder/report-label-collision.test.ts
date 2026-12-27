/**
 * Two things on one screen may not share a name.
 *
 * FOUND BY DOING THE ERRAND, not by reading. A harness making a report clicked the block called
 * `Overzicht` and landed on the reports tab called `Overzicht` — the builder was gone and the
 * report with it. The harness's locator was at fault, and what it tripped over was not: the
 * reports page shows five tabs and thirteen block buttons at the same time, and in Dutch two of
 * them read exactly the same word. One of the two navigates away from the other.
 *
 * A reader has no `data-add-widget` to disambiguate with. They have the word.
 *
 * MEASURED ACROSS ALL 22 LOCALES, because a collision can exist in one language and not another
 * and nothing about the English would show it: `nl` (`Overzicht`) and `lv` (`Pārskats`) collided,
 * the other twenty did not. Both were the `statement` block against the `overview` tab, and in
 * both the block's own DESCRIPTION already carried the right word — "winst- en verliesrekening",
 * "ienākumu pārskats". Her §20 calls that block a `resultaatstaat` in as many words.
 *
 * THE TABS ARE GONE, THE RULE IS NOT. Insights replaced the Reports page (the designer's brief of
 * 25 September 2026) and the builder has an address of its own, where the tab row's place is taken
 * by one link that leads away from it: back to Insights, in the word the chrome row uses for that
 * page (`header.insights`). That word is the one a block could now be mistaken for.
 */
import { readFileSync, readdirSync } from "node:fs";
import { join } from "node:path";

import { describe, expect, it } from "vitest";

const MESSAGES = join(process.cwd(), "src/lib/i18n/messages");

type Tree = Record<string, unknown>;

function at(tree: Tree, dotted: string): Tree | undefined {
  let node: unknown = tree;
  for (const part of dotted.split(".")) {
    if (typeof node !== "object" || node === null) return undefined;
    node = (node as Tree)[part];
  }
  return typeof node === "object" && node !== null ? (node as Tree) : undefined;
}

describe("the report builder's screen", () => {
  it("never gives a block the name of the link that leaves it, in any language", () => {
    const offenders: string[] = [];
    const locales = readdirSync(MESSAGES).filter((file) => file.endsWith(".json"));
    let measured = 0;

    for (const file of locales) {
      const tree = JSON.parse(readFileSync(join(MESSAGES, file), "utf8")) as Tree;
      const away = at(tree, "header")?.insights;
      const types = at(tree, "reports.builderUi.widgetType") ?? {};
      if (typeof away !== "string") continue;
      measured += 1;

      for (const [key, node] of Object.entries(types)) {
        const label = (node as Tree | undefined)?.label;
        if (typeof label !== "string") continue;
        if (label.trim().toLowerCase() === away.trim().toLowerCase()) {
          offenders.push(`${file}: block "${key}" and the way back are both «${label}»`);
        }
      }
    }

    /* NOT ON NOTHING: a dictionary without the word would compare no block against anything. */
    expect(locales.length, "the dictionaries were not found").toBeGreaterThan(0);
    expect(measured, "every language names the way back").toBe(locales.length);

    expect(offenders, "a reader picks by the word, and both words are on screen at once").toEqual(
      [],
    );
  });
});
