/**
 * The note on the printed page — the half of her §22 that a guarded file had to learn.
 *
 * "Mee in de PDF waar hij staat", and "leeg drukt niet". Both are claims about the document that
 * leaves the house, so both are measured against the real renderer rather than against the canvas
 * component that mirrors it.
 */
import { beforeAll, describe, expect, it } from "vitest";

import { renderWithI18n } from "@/test/render";
import type { ReportTemplateConfig } from "@/lib/types";

import { ReportPrintDocument } from "./report-print-document";

beforeAll(() => {
  globalThis.ResizeObserver = class {
    observe() {}
    unobserve() {}
    disconnect() {}
  } as unknown as typeof ResizeObserver;
});

const SENTENCE = "De piek in juli is de jaarlijkse verzekeringspremie.";

function configWith(text: string, showHeading = false): ReportTemplateConfig {
  return {
    layout: [{ widgetId: "n1", x: 0, y: 0, w: 12, h: 2 }],
    widgets: [{ id: "n1", type: "note", style: { text, showHeading } }],
  } as unknown as ReportTemplateConfig;
}

function paper(config: ReportTemplateConfig) {
  return renderWithI18n(
    <ReportPrintDocument
      config={config}
      resolvedWidgets={[]}
      templateName="Household cashflow"
      templateDescription=""
      fromDate="2026-01-01"
      toDate="2026-01-31"
      generatedAt="2026-01-31T12:00:00Z"
    />,
  );
}

describe("a typed sentence on the printed page", () => {
  it("prints where it stands, without asking the planner anything", () => {
    /* `resolvedWidgets` is EMPTY on purpose: a note is never answered, so a renderer that needed an
       answer for it would draw the refusal instead of the sentence. */
    const { container } = paper(configWith(SENTENCE));
    const note = container.querySelector("[data-note-block]");
    expect(note?.textContent).toBe(SENTENCE);
  });

  it("prints nothing at all when it is empty — leeg drukt niet", () => {
    const { container } = paper(configWith("   "));
    expect(container.querySelector("[data-note-block]")).toBeNull();
    /* And it is ABSENT, not an empty box: nothing on the page carries the block's id either. */
    expect(container.querySelector('[data-widget-id="n1"] p')).toBeNull();
  });

  it("keeps the secondary ink with a heading as well as without one", () => {
    /* HER RULING OF 3 SEPTEMBER (`ANTWOORD-eigen-pakket-3-september.md` §A6): "De toelichting
       blijft --c-text-secondary, ook met kop" — with a heading the block is an ordinary block for
       its rule, its spacing and its title, but not for the ink of its text. A note that turned
       primary the moment it got a heading read as a computed paragraph. */
    const plain = paper(configWith(SENTENCE));
    expect(plain.container.querySelector("[data-note-block]")?.className).toContain(
      "text-text-secondary",
    );
    plain.unmount();

    const headed = paper(configWith(SENTENCE, true));
    const headedClass = headed.container.querySelector("[data-note-block]")?.className ?? "";
    expect(headedClass).toContain("text-text-secondary");
    expect(headedClass).not.toContain("text-text-primary");
  });

  it("never carries the amount face, which is what would make a typed figure look computed", () => {
    const { container } = paper(configWith("Dat kwam neer op € 1.284,00."));
    const note = container.querySelector("[data-note-block]");
    /* NOT `?.className ?? ""` — an absent element would then satisfy both expectations below and
       report that the amount face is missing from a block that is missing. */
    expect(note, "the note has to be on the page before its face means anything").not.toBeNull();
    expect(note!.className).not.toContain("num");
    expect(note!.className).not.toContain("tabular");
  });
});
