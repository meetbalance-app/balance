/**
 * A limitation cannot be declared without both halves (#550).
 *
 * The registry exists so that four figures the app knows are incomplete say so in ONE wording
 * rather than four — the failure mode being #532, where two budget surfaces came to disagree about
 * what 100% meant. A registry of ids is only worth having while every id resolves to a sentence a
 * reader can read and a page they can reach; the moment one does not, the surface prints a raw key
 * or links into the index, and the mechanism is worse than the four warnings it replaced.
 *
 * SO THIS IS THE HALF THAT KEEPS IT HONEST. It is not a test of the wording — nothing in this repo
 * can be — it is a test that both halves exist for every entry, and that they exist in every
 * language rather than only in English.
 *
 * NOT COVERED, said plainly: whether the sentence is TRUE of the figure it is shown beside, and
 * whether any surface actually shows it. The first is a judgement; the second is the connecting
 * step, which is deliberately separate.
 */
import { createElement } from "react";
import { describe, expect, it } from "vitest";

import catalogue from "@/lib/help/catalogue.json";
import content from "@/lib/help/content.json";
import { renderWithI18n, screen } from "@/test/render";
import { CardCaveat } from "./card-states";
import en from "@/lib/i18n/messages/en.json";
import nl from "@/lib/i18n/messages/nl.json";
import { KNOWN_LIMIT_BY_ID } from "./known-limits";

type Tree = { [key: string]: string | Tree };

function at(tree: Tree, path: string): string | undefined {
  let node: string | Tree | undefined = tree;
  for (const part of path.split(".")) {
    if (typeof node !== "object" || node === null) return undefined;
    node = node[part];
  }
  return typeof node === "string" ? node : undefined;
}

const ENTRIES = Object.entries(KNOWN_LIMIT_BY_ID);
const PAGE_IDS = new Set((catalogue as { pages: { id: string }[] }).pages.map((p) => p.id));

describe("every declared limitation", () => {
  it("declares at least the four that were measured", () => {
    // A registry that quietly emptied out would pass every assertion below. #550 measured three
    // instances and #554 is the fourth.
    expect(ENTRIES.length).toBeGreaterThanOrEqual(4);
  });

  it.each(ENTRIES)("%s has a sentence in English", (_id, limit) => {
    const sentence = at(en as unknown as Tree, limit.key);
    expect(sentence, `${limit.key} is in no locale`).toBeTruthy();
    // A clause, not a paragraph: it stands beside a figure.
    expect(sentence!.length).toBeLessThan(160);
  });

  it.each(ENTRIES)("%s has a sentence in Dutch", (_id, limit) => {
    // Dutch is hand-written in this repo, so it is checked by name rather than trusted to a
    // completeness gate that only counts keys.
    expect(at(nl as unknown as Tree, limit.key), `${limit.key} has no Dutch`).toBeTruthy();
  });

  it.each(ENTRIES)("%s points at a help page that exists", (_id, limit) => {
    expect(PAGE_IDS.has(limit.page), `${limit.page} is not in the catalogue`).toBe(true);
  });

  it.each(ENTRIES.filter(([, limit]) => limit.section))(
    "%s names a section its page has",
    (_id, limit) => {
      const page = (content as { pages: { id: string; headings: { id: string }[] }[] }).pages.find(
        (p) => p.id === limit.page,
      );
      expect(page?.headings.map((h) => h.id)).toContain(limit.section);
    },
  );

  it("sends the loan payment's clause to the paragraph on interest (#2109)", () => {
    // big-events opens on one-offs and a house purchase; the reason a loan payment lowers net
    // worth by the whole amount is its section on interest, so the link lands there.
    renderWithI18n(createElement(CardCaveat, { limit: "loanPaymentIsWholeAmount" }));
    expect(screen.getByRole("link").getAttribute("href")).toBe("/help?p=big-events#interest");
  });

  it("says the same thing once — no two entries share a sentence", () => {
    // Two ids resolving to one clause means two different limitations are being explained with one
    // sentence, which is the shared-form version of the defect this replaces.
    const keys = ENTRIES.map(([, limit]) => limit.key);
    expect(new Set(keys).size).toBe(keys.length);
  });
});
