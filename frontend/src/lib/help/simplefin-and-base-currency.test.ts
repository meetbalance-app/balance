/**
 * THE HELP CAUGHT UP WITH THE US AND CANADA (#1932), read from the corpus the app shows.
 *
 * SimpleFIN Bridge (#1795) is the bank route of the United States and Canada, and the base
 * currency (#1851) the one every total is in; the help's pages about banks, setting up and where
 * data goes did not name the first, and no page said what sets the second or that it locks. These
 * hold what a reader finds now: the section for readers outside Europe, the way to SimpleFIN
 * Bridge's own page from the first steps, the row that says what leaves the box for it, the
 * glossary's entry, and the page on trusting the dashboard's certificate on a phone.
 */
import { describe, expect, it } from "vitest";

import { helpPage, loadHelpTranslation, type HelpBlock, type HelpPage } from "@/lib/help";

type Span = Extract<HelpBlock, { type: "paragraph" }>["text"][number];

function blockSpans(block: HelpBlock): Span[] {
  switch (block.type) {
    case "heading":
    case "paragraph":
    case "quote":
      return block.text;
    case "list":
      return block.items.flat();
    case "table":
      return [...block.head.flat(), ...block.rows.flat(2)];
    case "callout":
      return block.blocks.flatMap(blockSpans);
    default:
      return [];
  }
}

const words = (spans: Span[]) => spans.map((span) => span.v).join("");

function page(id: string, locale: "en" | "de" = "en"): HelpPage {
  const found = helpPage(id, locale);
  if (!found) throw new Error(`no help page ${id}`);
  return found;
}

/** The blocks under one heading, up to the next heading of the same level or above. */
function section(of: HelpPage, id: string): HelpBlock[] {
  const start = of.blocks.findIndex((block) => block.type === "heading" && block.id === id);
  if (start < 0) throw new Error(`${of.id} has no heading #${id}`);
  const level = (of.blocks[start] as { level: number }).level;
  const end = of.blocks.findIndex(
    (block, index) => index > start && block.type === "heading" && block.level <= level,
  );
  return of.blocks.slice(start, end < 0 ? undefined : end);
}

const textOf = (blocks: HelpBlock[]) => words(blocks.flatMap(blockSpans));
const linksOf = (blocks: HelpBlock[]) =>
  blocks
    .flatMap(blockSpans)
    .flatMap((span) => (span.t === "link" ? [span.href.split("#")[0]] : []));

describe("Your banks, for a reader outside Europe", () => {
  it.each(["en", "de"] as const)(
    "has a section that names SimpleFIN Bridge, in %s",
    async (lang) => {
      await loadHelpTranslation("de");
      const blocks = section(page("banks-and-consent", lang), "not-in-europe");
      expect(textOf(blocks)).toMatch(/SimpleFIN Bridge/);
      expect(textOf(blocks)).toMatch(/Kanada|Canada/);
      // Its way in for the US and Canada, and the import for everywhere else.
      expect(linksOf(blocks)).toEqual(
        expect.arrayContaining(["/help?p=simplefin", "/help?p=importing"]),
      );
    },
  );
});

describe("Setting up", () => {
  it("sends a reader in the US and Canada to SimpleFIN Bridge's page", () => {
    const blocks = page("getting-started").blocks;
    expect(textOf(blocks)).toMatch(/SimpleFIN Bridge/);
    expect(linksOf(blocks)).toContain("/help?p=simplefin");
  });

  it("names the base currency beside the country, and links its glossary entry", () => {
    const blocks = section(page("getting-started"), "setting-region");
    expect(textOf(blocks)).toMatch(/Base currency/);
    const hrefs = blocks
      .flatMap(blockSpans)
      .flatMap((span) => (span.t === "link" ? [span.href] : []));
    expect(hrefs).toContain("/help?p=glossary#g-base-currency");
  });
});

describe("Signing in and staying safe, on what leaves this box", () => {
  it("lists SimpleFIN Bridge, what it is sent and that its access is kept encrypted", () => {
    const tables = section(page("security"), "setting-integrations").filter(
      (block): block is Extract<HelpBlock, { type: "table" }> => block.type === "table",
    );
    const row = tables
      .flatMap((table) => table.rows)
      .find((cells) => words(cells[0] ?? []) === "SimpleFIN Bridge");
    expect(row, "a row for SimpleFIN Bridge").toBeDefined();
    const leaves = words(row![2] ?? []);
    expect(leaves).toMatch(/setup token/);
    expect(leaves).toMatch(/encrypted/);
  });
});

describe("the glossary", () => {
  it("defines the base currency: what sets it, and that it is fixed once there is data", () => {
    const glossary = page("glossary");
    const heading = glossary.headings.find((entry) => entry.id === "g-base-currency");
    expect(heading?.text).toBe("Base currency");
    const definition = textOf(section(glossary, "g-base-currency"));
    expect(definition).toMatch(/country sets it/);
    expect(definition).toMatch(/fixed/);
  });
});

describe("Trust this dashboard on your phone", () => {
  it("is a page of its own, with the steps for an iPhone and for Android", () => {
    const trust = page("trust-on-your-phone");
    expect(trust.group).toBe("system");
    expect(trust.headings.map((entry) => entry.id)).toEqual(
      expect.arrayContaining(["iphone-and-ipad", "android"]),
    );
  });
});
