/**
 * The dialog a comparison report called non-existent.
 *
 * "De PDF-dialoog van §13 bestaat niet" went into a round-one report with her drawing recorded as
 * silent on the subject. She draws it in full — 420 by 439, four choices and a closing note —
 * behind her own PDF button, in a branch that only opens on a click. That was the fourth time not
 * opening her file cost something, and the reason this project now counts three tiers of state.
 *
 * WHAT THIS PINS is that each of her four controls reaches something. The labels come out of
 * `en.json`, so she can rewrite every word without touching this file.
 */
import { beforeAll, describe, expect, it, vi } from "vitest";
import { act } from "react";

import { renderWithI18n } from "@/test/render";
import { ReportExportDialog, type ReportExportOptions } from "./report-export-dialog";

beforeAll(() => {
  if (typeof globalThis.ResizeObserver === "undefined") {
    globalThis.ResizeObserver = class {
      observe() {}
      unobserve() {}
      disconnect() {}
    } as unknown as typeof ResizeObserver;
  }
});

const DEFAULTS: ReportExportOptions = {
  fileName: "Balance — Household cashflow — 2026-08-01–2026-08-31",
  paper: "a4",
  cover: true,
  scope: "all",
};

async function click(el: Element | null, what: string) {
  if (!el) throw new Error(`no control to click: ${what}`);
  await act(async () => {
    (el as HTMLElement).click();
    await Promise.resolve();
  });
}

function renderDialog(
  onSave: (options: ReportExportOptions) => void,
  defaults: ReportExportOptions = DEFAULTS,
  pageCount = 3,
  error: string | null = null,
) {
  return renderWithI18n(
    <ReportExportDialog
      defaults={defaults}
      pageCount={pageCount}
      isSaving={false}
      onCancel={vi.fn()}
      onSave={onSave}
      error={error}
    />,
  );
}

describe("her section 13 dialog", () => {
  it("stands the failure line UNDER the button row, as she draws it (§25)", () => {
    const view = renderDialog(vi.fn(), DEFAULTS, 3, "The PDF was not made.");
    const line = document.querySelector("[data-export-error]")!;
    const button = document.querySelector("[data-export-save]")!;
    expect(line.textContent).toBe("The PDF was not made.");
    expect(button.compareDocumentPosition(line) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    view.unmount();
  });

  it("offers all four of her choices", () => {
    const view = renderDialog(vi.fn());
    const chips = Array.from(document.querySelectorAll("[data-export-chip]")).map((chip) =>
      chip.getAttribute("data-export-chip"),
    );
    expect(chips).toEqual([
      "paper:a4",
      "paper:letter",
      "cover:on",
      "cover:off",
      "scope:all",
      "scope:page",
    ]);
    expect(
      document.querySelector('input[aria-label="File name"]'),
      "and the name is editable, which is the first thing she puts in it",
    ).toBeTruthy();
    view.unmount();
  });

  it("hands back what was chosen, not what it opened on", async () => {
    const saved: ReportExportOptions[] = [];
    const view = renderDialog((options) => saved.push(options));

    await click(document.querySelector('[data-export-chip="paper:letter"]'), "Letter");
    await click(document.querySelector('[data-export-chip="cover:off"]'), "leave the cover out");
    await click(document.querySelector('[data-export-chip="scope:page"]'), "this page only");
    await click(document.querySelector("[data-export-save]"), "Save");

    expect(saved).toEqual([{ ...DEFAULTS, paper: "letter", cover: false, scope: "page" }]);
    view.unmount();
  });

  it("refuses to save a report with no name", async () => {
    /* A blank name would reach the server, be slugged to nothing and land in the vault as a row
       with no label — which is the defect the export name exists to fix. */
    const view = renderDialog(vi.fn(), { ...DEFAULTS, fileName: "   " });
    const save = document.querySelector<HTMLButtonElement>("[data-export-save]");
    expect(save?.disabled).toBe(true);
    view.unmount();
  });
});

describe("her cover rule (from three pages)", () => {
  it("opens with the cover on for a three-page report", () => {
    const view = renderDialog(vi.fn(), { ...DEFAULTS, cover: true }, 3);
    expect(
      document.querySelector('[data-export-chip="cover:on"]')?.getAttribute("aria-pressed"),
    ).toBe("true");
    view.unmount();
  });

  it("says so rather than blocking when a short report keeps one", () => {
    /* HER WORDS: "het is nooit verplicht en nooit verboden". So a two-page report can still carry
       a cover; the sentence explains why it was not the default, and no control is greyed out —
       her own list of what must not exist names "een uitgeschakelde knop zonder uitleg". */
    const view = renderDialog(vi.fn(), { ...DEFAULTS, cover: true }, 2);
    const chip = document.querySelector<HTMLButtonElement>('[data-export-chip="cover:on"]');
    expect(chip?.disabled, "the chip is live on a short report too").toBeFalsy();
    expect(document.body.textContent).toContain("three pages");
    view.unmount();
  });
});
