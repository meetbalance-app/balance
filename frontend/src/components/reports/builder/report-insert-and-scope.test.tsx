/**
 * Two rulings that sat unread in her package for two days, and what they cost.
 *
 * `besluiten/ANTWOORD-plek-en-filter.md` is 27 lines. It was never once cited in this tree, and it
 * decides two things two comparison rounds had logged as "not designed" or "needs a decision":
 *
 *   §1 — "Is er een blok geselecteerd, dan landt het nieuwe blok er direct achter. (…) Is er niets
 *        geselecteerd, dan landt het aan het eind van de laatste pagina. (…) En je ziet het vóór de
 *        klik. Zweven over een blok in de bibliotheek tekent de invoeglijn op het papier, met
 *        'Hier komt het blok'."
 *   §2 — "Veertien sjablonen zonder onderscheid was een lijst, geen bibliotheek. Boven de lijst
 *        staan nu vier chips: Alles · Kasstroom · Vermogen · Uitgaven. (…) Filteren en zoeken zijn
 *        twee dingen: het filter beperkt waar je in kijkt, het zoekveld vindt binnen die
 *        verzameling."
 *
 * WHAT IS PINNED HERE IS THE RULE, NOT THE WORDS. The chip labels come out of `en.json` at runtime,
 * so she can rename all four without touching this file. What cannot change: the scope narrows
 * before the term does, a new block follows the selection, and the line the reader is shown stands
 * where the block will actually land — one function serves both, so they cannot drift apart.
 */
import { readFileSync } from "node:fs";
import { join } from "node:path";

import { beforeAll, describe, expect, it, vi } from "vitest";
import { act } from "react";

import { renderWithI18n } from "@/test/render";
import type { ReportTemplateConfig } from "@/lib/types";
import { LayoutGridCanvas } from "./layout-grid-canvas";
import { TemplateLibrary, type LibraryTemplateItem } from "./template-library";
import { footprintOf, insertionIndexOf } from "./report-paper";
import { REPORT_TEMPLATE_PRESETS, scopeOfConfig } from "./template-presets";

beforeAll(() => {
  if (typeof globalThis.ResizeObserver === "undefined") {
    globalThis.ResizeObserver = class {
      observe() {}
      unobserve() {}
      disconnect() {}
    } as unknown as typeof ResizeObserver;
  }
});

/** React 18 batches outside its own event path, so a bare `.click()` leaves the state one render
 *  behind — which reads as "the chip filtered nothing". */
async function click(el: Element | null | undefined, what: string) {
  if (!el) throw new Error(`no control to click: ${what}`);
  await act(async () => {
    (el as HTMLElement).click();
    await Promise.resolve();
  });
}

async function type(el: Element | null, value: string) {
  const setter = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, "value")?.set;
  await act(async () => {
    setter?.call(el, value);
    el?.dispatchEvent(new Event("input", { bubbles: true }));
    await Promise.resolve();
  });
}

function block(id: string, title: string) {
  return {
    id,
    type: "table" as const,
    datasource: { key: "cashflow_by_category", dimensions: [], metrics: [], filters: {} },
    style: { title },
  };
}

const THREE: ReportTemplateConfig = {
  layout: [
    { widgetId: "w1", x: 0, y: 0, w: 12, h: 4 },
    { widgetId: "w2", x: 0, y: 4, w: 12, h: 4 },
    { widgetId: "w3", x: 0, y: 8, w: 12, h: 4 },
  ],
  widgets: [block("w1", "First"), block("w2", "Second"), block("w3", "Third")],
};

describe("where a new block lands (§1)", () => {
  it("follows the selected block, and the last one when nothing is selected", () => {
    const ids = ["w1", "w2", "w3"];
    expect(insertionIndexOf(ids, "w1"), "directly behind the selection, not at the end").toBe(1);
    expect(insertionIndexOf(ids, "w2")).toBe(2);
    expect(insertionIndexOf(ids, null), "nothing selected: the end of the report").toBe(3);
    expect(insertionIndexOf([], null), "an empty report has one place").toBe(0);
  });

  it("survives a selection that is no longer there", () => {
    /* A block deleted while its id was still held would otherwise index to -1 and splice the new
       block in front of everything — the one position her rule never names. */
    expect(insertionIndexOf(["w1", "w2"], "gone")).toBe(2);
  });

  it("gives a full row to the three block kinds that always get one", () => {
    /* `spec/sjablonen-14.md`: "een geldstroom, een overzicht en een tabel krijgen altijd de volle
       rij". Everything used to arrive at half a row, which is where the flow map's 38px columns
       and their truncated labels came from. */
    for (const type of ["sankey", "statement", "table"]) {
      expect(footprintOf(type).w, `${type} takes the row`).toBe(12);
    }
    expect(footprintOf("kpi").w, "a key figure takes part of a row").toBeLessThan(12);
    expect(footprintOf("pie").w).toBeLessThan(12);
  });
});

describe("the insert line stands where the block will land (§1)", () => {
  function renderCanvas(selected: string | null, after: string | null) {
    return renderWithI18n(
      <LayoutGridCanvas
        config={THREE}
        selectedWidgetId={selected}
        insertPreview={{ after }}
        onSelect={vi.fn()}
        onReorder={vi.fn()}
        onDelete={vi.fn()}
      />,
    );
  }

  it("draws once, and immediately after the block it follows", () => {
    const view = renderCanvas("w2", "w2");
    const lines = document.querySelectorAll("[data-insert-line]");
    expect(lines.length, "one place, one line").toBe(1);

    const cards = Array.from(document.querySelectorAll("article"));
    const second = cards.find((card) => (card.textContent ?? "").includes("Second"));
    expect(second, "the fixture must put the block on the sheet").toBeTruthy();
    expect(
      second?.nextElementSibling?.hasAttribute("data-insert-line"),
      "the line follows the selected block and nothing between them",
    ).toBe(true);
    view.unmount();
  });

  it("is absent when nothing is being offered", () => {
    const view = renderWithI18n(
      <LayoutGridCanvas
        config={THREE}
        selectedWidgetId="w2"
        onSelect={vi.fn()}
        onReorder={vi.fn()}
        onDelete={vi.fn()}
      />,
    );
    expect(document.querySelectorAll("[data-insert-line]").length).toBe(0);
    view.unmount();
  });
});

describe("the library filters before it searches (§2)", () => {
  const ITEMS: LibraryTemplateItem[] = [
    { id: "a", name: "Household cashflow", description: "money flow", scope: "cashflow" },
    { id: "b", name: "Net worth statement", description: "assets", scope: "wealth" },
    { id: "c", name: "Merchant forensics", description: "counterparties", scope: "spending" },
    { id: "d", name: "Cashflow statement", description: "operating", scope: "cashflow" },
  ];

  function renderLibrary() {
    return renderWithI18n(
      <TemplateLibrary items={ITEMS} activeId="a" onSelect={vi.fn()} onStartBlank={vi.fn()} flat />,
    );
  }

  function rowNames() {
    return Array.from(document.querySelectorAll("article")).map((row) =>
      (row.querySelector("p")?.textContent ?? "").trim(),
    );
  }

  it("shows her four chips", () => {
    const view = renderLibrary();
    const chips = Array.from(document.querySelectorAll("[data-library-scope]"));
    expect(
      chips.map((chip) => chip.getAttribute("data-library-scope")),
      "all, then her three bereiken, in her order",
    ).toEqual(["all", "cashflow", "wealth", "spending"]);
    expect(chips[0]?.getAttribute("aria-pressed"), "Alles is the resting chip").toBe("true");
    view.unmount();
  });

  it("narrows the shelf to one scope, and says how many are on it", async () => {
    const view = renderLibrary();
    expect(rowNames().length, "all four before a chip is chosen").toBe(4);

    await click(document.querySelector('[data-library-scope="wealth"]'), "the Wealth chip");
    expect(rowNames()).toEqual(["Net worth statement"]);
    view.unmount();
  });

  it("searches inside the chosen scope, not across the whole shelf", async () => {
    /* HER SENTENCE IS THE ASSERTION: "het filter beperkt waar je in kijkt, het zoekveld vindt
       binnen die verzameling". Composed the other way round, "cashflow" under the Wealth chip
       would produce the two rows this order produces none of — so the assertion below distinguishes
       the two compositions rather than merely observing that something was filtered. */
    const view = renderLibrary();
    await type(document.querySelector("input"), "cashflow");
    expect(rowNames(), "the term alone finds two").toEqual([
      "Household cashflow",
      "Cashflow statement",
    ]);

    await click(document.querySelector('[data-library-scope="wealth"]'), "the Wealth chip");
    expect(rowNames(), "no cashflow report is on the wealth shelf").toEqual([]);
    view.unmount();
  });

  it('says "nothing found" only when the blocks found nothing either (her §8)', async () => {
    /* "Bij nul treffers in beide" — one hit in the block list is a result, and a line above it
       saying nothing was found contradicts the button under it. Measured 13 September: the line
       read the template count alone. */
    const view = renderWithI18n(
      <TemplateLibrary
        items={ITEMS}
        activeId="a"
        onSelect={vi.fn()}
        onStartBlank={vi.fn()}
        blockMatches={1}
        flat
      />,
    );
    await type(document.querySelector("input"), "radar");
    expect(rowNames(), "no template answers the term").toEqual([]);
    expect(document.body.textContent, "a block answered, so the rail found something").not.toMatch(
      /Nothing found|Niets gevonden/,
    );
    view.unmount();

    const alone = renderWithI18n(
      <TemplateLibrary
        items={ITEMS}
        activeId="a"
        onSelect={vi.fn()}
        onStartBlank={vi.fn()}
        blockMatches={0}
        flat
      />,
    );
    await type(document.querySelector("input"), "radar");
    expect(document.body.textContent, "zero in both: her two lines").toMatch(
      /Nothing found|Niets gevonden/,
    );
    alone.unmount();
  });

  it("names the two that wait for data under the full shelf, and only there (her B3)", async () => {
    /* "Die regel is er niet om aardig te zijn: zonder hem wordt over drie maanden opnieuw
       gevraagd waarom er twaalf staan waar mijn tabel veertien zegt." Under a chip or a search
       the list is answering a question of its own, so the sentence stands down. */
    const view = renderWithI18n(
      <TemplateLibrary
        items={ITEMS.map((item) => ({ ...item, builtin: true }))}
        activeId="a"
        onSelect={vi.fn()}
        onStartBlank={vi.fn()}
        flat
      />,
    );
    const line = document.querySelector("[data-library-waiting]");
    expect(line?.textContent).toMatch(/Savings goals|Spaardoelen/);
    expect(line?.textContent).toMatch(/Tax overview|Belastingoverzicht/);

    await click(document.querySelector('[data-library-scope="wealth"]'), "the Wealth chip");
    expect(document.querySelector("[data-library-waiting]")).toBeNull();
    await click(document.querySelector('[data-library-scope="all"]'), "the All chip");
    await type(document.querySelector("input"), "cashflow");
    expect(document.querySelector("[data-library-waiting]")).toBeNull();
    view.unmount();
  });
});

describe("every shipped template answers a chip", () => {
  it("carries a scope derived from what it reads", () => {
    /* NOT a hand-written table: a saved report has to answer the same chips, and only a derivation
       covers one. The distribution this returns is deliberately NOT tuned to hers — she splits her
       fourteen 5/4/5; the twelve of hers that can be built land 7/2/3, and that gap is the two
       that wait for data (her B3) rather than the rule being wrong. */
    const scopes = REPORT_TEMPLATE_PRESETS.map((preset) => scopeOfConfig(preset.config));
    expect(scopes.length).toBe(12);
    expect(new Set(scopes).size, "all three bereiken are represented").toBe(3);
    expect(scopes.every((scope) => ["cashflow", "wealth", "spending"].includes(scope))).toBe(true);
  });
});

describe("her dragging state (§11): the line says where it lands", () => {
  /* Her `dragging` tweak draws two things ours drew neither of: on the sheet, the SAME 2px
   * focus-ring rule the add preview uses, labelled "Hier neerzetten"; and beside the page chips a
   * dashed pill in the focus ring, "Laat hier los om naar een andere pagina te verhuizen".
   *
   * dnd-kit already shifted the cards, which says "something is moving" and never "it lands here" —
   * and it said nothing at all about the chip row, so eight small numbers sat there with no reason
   * for a dragged block to visit them.
   *
   * ONE COMPONENT, TWO SENTENCES: a second insert line would be a second chance for the two rules
   * to drift apart, so the assertion is that there is only one. */
  const SOURCE = readFileSync(join(__dirname, "layout-grid-canvas.tsx"), "utf8");

  it("keeps one insert line and gives it her second word", () => {
    expect(SOURCE.match(/function InsertLine/g) ?? []).toHaveLength(1);
    expect(SOURCE).toContain("reports.builderUi.paper.dropHere");
    expect(SOURCE).toContain("reports.builderUi.paper.insertHere");
  });

  it("draws it from the drag as well as from the add preview", () => {
    expect(SOURCE).toContain("onDragOver");
    expect(SOURCE).toContain("dropAfter === widget.id");
  });

  it("tells the chip row what it is for while something is in the air", () => {
    expect(SOURCE).toContain("data-drop-hint");
    expect(SOURCE).toContain("border-dashed border-focus-ring");
  });
});

describe("a page chip can be dragged to reorder the pages (§21)", () => {
  /* HER SENTENCE: "Verslepen ordent, met dezelfde invoeglijn als bij blokken, verticaal. Bij
     loslaten hernummert alles in één keer."

     THE KEYBOARD ROUTE ALREADY WORKED — `cmd-←/→` on a focused chip has moved the page since the
     row was built, which is her own "wie geen muis gebruikt hoeft niet te slepen". What was
     missing was the mouse, and the shape of that gap matters: the capability was there and only
     one of the two ways in existed, so nothing was broken and half the readers could not use it. */
  const SOURCE = readFileSync(join(__dirname, "layout-grid-canvas.tsx"), "utf8");

  it("makes every chip a drag handle without taking the button away", () => {
    const view = renderWithI18n(
      <LayoutGridCanvas
        config={THREE}
        selectedWidgetId={null}
        onSelect={vi.fn()}
        onReorder={vi.fn()}
        onDelete={vi.fn()}
        onMovePage={vi.fn()}
      />,
    );
    const chips = document.querySelectorAll("[data-page-chip-sortable]");
    expect(chips.length, "one sortable wrapper per page").toBeGreaterThan(0);
    for (const chip of Array.from(chips)) {
      expect(
        chip.querySelector("[data-page-chip]"),
        "the chip stays a button, so it still takes focus and answers cmd-arrows",
      ).toBeTruthy();
    }
    view.unmount();
  });

  it("converts the chip's page number to the index movePage takes", () => {
    /* THE OFF-BY-ONE THIS GUARDS. Chips carry human page numbers and `movePage` takes indices; the
       keyboard route already subtracts one, and a drag that forgot to would move a page one
       further than it was dropped — a change that looks like it worked. */
    expect(SOURCE).toContain("onMovePage?.(from - 1, to - 1)");
    expect(SOURCE).toContain("onMovePage?.(page.number - 1, page.number - 2)");
  });

  it("uses a horizontal strategy, because the row is a row", () => {
    expect(SOURCE).toContain("horizontalListSortingStrategy");
  });
});
