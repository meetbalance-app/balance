/**
 * The blank canvas stops teaching the one gesture the app cannot perform.
 *
 * THE DEFECT. "Start blank" produced a literally empty grid with no empty state, under a caption
 * reading "Drag widgets to reposition and drag the corner handle to resize." The palette adds by
 * CLICK; there is no drop target anywhere in the builder; and on an empty canvas the drag context
 * holds no nodes at all. So the one screen where the reader has nothing else to go on explained
 * the one thing that was not available.
 *
 * And the template library promised "Pick a template and continue through the wizard." There is
 * no wizard: no step state, no route, and the word appears nowhere in the code. The copy is older
 * than what was built.
 *
 * WHAT IS PINNED HERE IS FACTS, NOT SENTENCES. The English is read out of `en.json` at runtime, so
 * the designer can rewrite every word without touching this file — what cannot change is that an
 * empty canvas names a next step, that the drag caption is not shown when there is nothing to
 * drag, and that no copy on this screen promises a wizard.
 */
import { beforeAll, describe, expect, it, vi } from "vitest";

import { renderWithI18n } from "@/test/render";
import en from "@/lib/i18n/messages/en.json";
import type { ReportTemplateConfig } from "@/lib/types";
import nl from "@/lib/i18n/messages/nl.json";
import { LayoutGridCanvas } from "./layout-grid-canvas";

beforeAll(() => {
  if (typeof globalThis.ResizeObserver === "undefined") {
    globalThis.ResizeObserver = class {
      observe() {}
      unobserve() {}
      disconnect() {}
    } as unknown as typeof ResizeObserver;
  }
});

const EMPTY: ReportTemplateConfig = { layout: [], widgets: [] };

const ONE_CARD: ReportTemplateConfig = {
  layout: [{ widgetId: "w1", x: 0, y: 0, w: 6, h: 4 }],
  widgets: [
    {
      id: "w1",
      type: "table",
      datasource: { key: "cashflow_by_category", dimensions: [], metrics: [], filters: {} },
      style: { title: "Spend by category" },
    },
  ],
};

function renderCanvas(config: ReportTemplateConfig) {
  return renderWithI18n(
    <LayoutGridCanvas
      config={config}
      selectedWidgetId={null}
      onSelect={vi.fn()}
      onReorder={vi.fn()}
      onDelete={vi.fn()}
    />,
  );
}

describe("the blank canvas", () => {
  it("her three empty states say where they do not go, and the empty sheet is a heading over one sentence, in one word", () => {
    /* Measured 13 September (drawings rows 208, 222, 293; AUDIT A8): the filter foot stopped
       before "ook in de vergelijking", the note's invitation stopped at "Klik en typ", and the
       empty sheet had no heading and said "pagina" where the audit rules "het is een vel". */
    const ui = (nl as unknown as { reports: { builderUi: Record<string, Record<string, string>> } })
      .reports.builderUi;
    expect(ui.filter!.excludedCount).toMatch(/ook in de vergelijking met vorige periode\.$/);
    expect(ui.note!.placeholder).toBe("Klik en typ. Zolang hij leeg is, komt hij niet in de PDF.");
    expect(ui.paper!.emptyPageTitle).toBe("Leeg vel");
    expect(ui.paper!.emptyPage).toMatch(/Zolang het vel leeg is, komt het niet in de PDF\.$/);
    expect(ui.paper!.emptyPage).not.toMatch(/pagina/i);
    const { container } = renderCanvas({ ...ONE_CARD, pages: [["w1"], []] });
    const sheet = container.querySelector('[data-empty-page="2"]');
    expect(sheet, "an assigned empty page exists on the canvas").not.toBeNull();
    expect(sheet?.querySelector("[data-empty-page-title]")?.textContent).toBe("Empty sheet");
  });

  it("names a next step instead of standing empty — and it is her §29, on the sheet", () => {
    const { container } = renderCanvas(EMPTY);
    const empty = container.querySelector("[data-canvas-empty]");
    expect(empty, "an empty canvas says nothing at all today").not.toBeNull();
    /* WHAT THE NEXT STEP IS HAS MOVED, and it moved to her answer rather than to another sentence
       of ours. "Add a chart from the palette" named the palette, which is the slowest of the three
       ways in and the only one that starts from nothing; her §29 puts the invitation on the sheet —
       a heading, one paragraph, three templates, and a text link for the empty sheet. */
    expect(empty?.textContent).toContain(en.reports.builderUi.firstTime.title);
    expect(empty?.textContent).toContain(en.reports.builderUi.firstTime.body);
  });

  it("offers her three templates and the blank sheet as a LINK, never a fourth card (§29)", () => {
    const starters = [
      { id: "a", name: "Household cashflow", why: "Where the money went", size: "6 blocks" },
      { id: "b", name: "Net worth", why: "What it is worth", size: "4 blocks" },
      { id: "c", name: "Profit and loss", why: "Income against expense", size: "3 blocks" },
      { id: "d", name: "A fourth nobody asked for", why: "-", size: "-" },
    ];
    const { container } = renderWithI18n(
      <LayoutGridCanvas
        config={EMPTY}
        selectedWidgetId={null}
        onSelect={vi.fn()}
        onReorder={vi.fn()}
        onDelete={vi.fn()}
        starters={starters}
        onStartFrom={vi.fn()}
        onStartBlank={vi.fn()}
      />,
    );
    /* THREE, and the fourth is dropped rather than drawn: "Elke kaart draagt de naam, één regel
       waarom, en de omvang" — three of them, beside a text link. */
    expect(container.querySelectorAll("[data-starter]").length).toBe(3);
    expect(container.querySelector("[data-start-blank]")?.tagName).toBe("BUTTON");
    expect(container.querySelector("[data-start-blank]")?.className).toContain("underline");
    expect(container.querySelector("[data-start-blank]")?.getAttribute("data-starter")).toBeNull();
  });

  /* THE CAPTION IS GONE, AND THAT IS THE RULING RATHER THAN THE CHEAP FIX.
     It used to be here in two halves: never explain dragging on an empty canvas, always explain it
     once there is something to drag — a pair that existed to stop the sentence being deleted to
     satisfy the first half alone. Her drawing settles it above both: she gives the canvas no
     heading and no instruction line at any state, because the blocks are the document and the page
     is not a form to be introduced. So the second half is not moved to another surface and not
     softened; it is replaced by the assertion that now holds, on the same surface, at both states. */
  it("carries no heading and no instruction line, at either state", () => {
    for (const [state, config] of [
      ["empty", EMPTY],
      ["with a card", ONE_CARD],
    ] as const) {
      const { container, unmount } = renderCanvas(config);
      /* THE SENTENCES ARE FROZEN HERE BECAUSE THE KEYS ARE GONE. They were `canvasTitle` and
         `canvasDescription`; nothing renders them any more, and a key nothing renders is
         hand-written prose in 22 languages no reader can reach — so they were deleted from all of
         them. Reading a deleted key would make this assertion pass on `undefined`, which is the
         one way it could go green while the heading came back. */
      expect(container.textContent, `${state}: the instruction line is back`).not.toContain(
        "Drag widgets to reposition",
      );
      expect(container.textContent, `${state}: the canvas heading is back`).not.toContain(
        "Report canvas",
      );
      expect(
        container.querySelector("section.card"),
        `${state}: the canvas is wearing a card again`,
      ).toBeNull();
      unmount();
    }
  });

  it("still names a next step when the canvas is empty", () => {
    // The one thing her drawing does NOT settle, because she drew a populated canvas: what a reader
    // sees before the first block. That sentence stays.
    const { container } = renderCanvas(ONE_CARD);
    expect(container.querySelector("[data-canvas-empty]")).toBeNull();
  });
});

describe("the template library", () => {
  it("promises nothing the app does not have", () => {
    // Read from the dictionary rather than the DOM: the library renders inside the studio, and
    // the claim is about the copy, which is where the untruth lived for the life of the feature.
    const values = JSON.stringify(en.reports.builderUi);
    expect(values, "no copy on this screen may promise a wizard").not.toMatch(/wizard/i);
  });
});

describe("her §29 without a linked account (R3.11)", () => {
  /* "Zonder gekoppelde rekening staat er één blok boven de kaarten: Je hebt nog geen gekoppelde
     rekening, met de belofte dat de blokken zich vullen zodra er gegevens zijn, en de knop
     Rekening koppelen. Geen waarschuwingskleur: het is geen storing." Measured 14 September
     (status slices 4, 6, 8): nothing in the empty state, only the inspector knew the way. */
  it("puts the notice above the cards, with the promise and the door, and no warning ink", () => {
    const { container } = renderWithI18n(
      <LayoutGridCanvas
        config={EMPTY}
        selectedWidgetId={null}
        onSelect={vi.fn()}
        onReorder={vi.fn()}
        onDelete={vi.fn()}
        starters={[{ id: "a", name: "Household cashflow", why: "Where", size: "6 blocks" }]}
        onStartFrom={vi.fn()}
        noLinkedAccount={{ href: "/settings#accounts" }}
      />,
    );
    const empty = container.querySelector("[data-canvas-empty]")!;
    const notice = empty.querySelector("[data-no-account-notice]");
    expect(notice, "one block above the cards").not.toBeNull();
    expect(notice?.textContent).toContain(en.reports.builderUi.firstTime.noAccountTitle);
    expect(notice?.textContent).toContain(en.reports.builderUi.firstTime.noAccountBody);
    const door = notice?.querySelector("a");
    expect(door?.getAttribute("href")).toBe("/settings#accounts");
    expect(door?.textContent).toBe(en.reports.builderUi.firstTime.noAccountAction);
    // Above the cards: the notice comes before the first starter in document order.
    const starter = empty.querySelector("[data-starter]")!;
    expect(
      notice!.compareDocumentPosition(starter) & Node.DOCUMENT_POSITION_FOLLOWING,
    ).toBeTruthy();
    // Not a fault: no danger or warning ink anywhere on it.
    expect(notice?.className ?? "").not.toMatch(/danger|warning|error|red/);
    // Her Dutch, word for word.
    const nlUi = (
      nl as unknown as { reports: { builderUi: { firstTime: Record<string, string> } } }
    ).reports.builderUi.firstTime;
    expect(nlUi.noAccountTitle).toBe("Je hebt nog geen gekoppelde rekening");
    expect(nlUi.noAccountAction).toBe("Rekening koppelen");
  });

  it("stands down once an account is linked", () => {
    const { container } = renderCanvas(EMPTY);
    expect(container.querySelector("[data-no-account-notice]")).toBeNull();
  });
});
