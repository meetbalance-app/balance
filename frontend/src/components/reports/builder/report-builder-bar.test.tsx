/**
 * The bar is her opdracht 8, and TOETS group 4b asks a question that measuring sizes cannot answer:
 * **is every part that belongs in the resting screen actually there?**
 *
 * That group exists because three of her decisions had been written in the spec, drawn in a sister
 * file and named in the build order, and were simply absent from the screen — a class of defect no
 * measurement of what IS drawn can find. So these assert presence, order and absence-with-a-reason.
 */
import { describe, expect, it, vi } from "vitest";
import userEvent from "@testing-library/user-event";
import { screen, within } from "@testing-library/react";

import { renderWithI18n } from "@/test/render";

import { ReportBuilderBar } from "./report-builder-bar";

/* Not JSX text: the lint policy forbids literal copy in a component, and a fixture is a
   component. The strings are what the two slots are asserted on, so they are named. */
const SAVE_LINE = "Saved · 14:12";
const PERIOD_LABEL = "August 2026";

function renderBar(overrides: Partial<Parameters<typeof ReportBuilderBar>[0]> = {}) {
  return renderWithI18n(
    <ReportBuilderBar
      saveState={<span data-save-state="saved">{SAVE_LINE}</span>}
      periodControl={<button type="button">{PERIOD_LABEL}</button>}
      onDownloadPdf={vi.fn()}
      isDownloadingPdf={false}
      onDownloadXlsx={vi.fn()}
      isDownloadingXlsx={false}
      onShare={vi.fn()}
      onRecurring={vi.fn()}
      onArchive={vi.fn()}
      onSaveAsNewReport={vi.fn()}
      onSaveAsTemplate={vi.fn()}
      onDeleteReport={vi.fn()}
      isSystemReport={false}
      onUpdate={vi.fn()}
      isUpdating={false}
      exportsDisabled={false}
      {...overrides}
    />,
  );
}

describe("the report bar", () => {
  it("draws two groups with a rule between them, and the save state before both", () => {
    const { container } = renderBar();

    const bar = container.querySelector("[data-report-bar]");
    expect(bar).not.toBeNull();

    /* ORDER IS THE ASSERTION, not the mere presence of four nodes: her grouping only says
       anything if the save state comes first and the rule sits between the two groups. */
    const order = Array.from(bar!.children).map((node) =>
      node.getAttribute("data-report-bar-savestate") !== null
        ? "savestate"
        : node.getAttribute("data-report-bar-divider") !== null
          ? "divider"
          : node.getAttribute("data-report-bar-group"),
    );
    expect(order).toEqual(["savestate", "data", "divider", "actions"]);

    expect(within(bar as HTMLElement).getByText(SAVE_LINE)).toBeInTheDocument();
  });

  it("puts one export in the bar and the rest behind the ···, in her order", async () => {
    const user = userEvent.setup();
    renderBar();

    // The bar itself carries PDF and Update — and not Share or Excel.
    expect(screen.getByRole("button", { name: "PDF" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Update" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Share" })).toBeNull();

    await user.click(screen.getByRole("button", { name: "More" }));

    const items = screen
      .getAllByRole("menuitem")
      .map((node) => node.getAttribute("data-menu-item"));
    /* HER §10, ALL SIX AND IN HER ORDER: "Opslaan als sjabloon · Opslaan als nieuw rapport —
       Excel downloaden · Delen · Terugkerend versturen · Naar archief — en onderaan, gescheiden,
       Rapport verwijderen."

       `saveAsTemplate` used to be missing from this list, and the fixture is why it stayed
       missing: the slot and its label had existed since the bar was built, no caller passed the
       handler, and this test was written against a bar with no handler passed. Five items were
       asserted as complete. It is the exact defect A5 records — a thing that exists everywhere
       except where it is used — reproduced inside its own test. */
    expect(items).toEqual([
      "saveAsTemplate",
      "saveAsNewReport",
      "downloadExcel",
      "share",
      "recurring",
      "archive",
      "deleteReport",
    ]);
  });

  it("gives a Balance report the reason instead of a disabled delete row", async () => {
    const user = userEvent.setup();
    renderBar({ onDeleteReport: null, isSystemReport: true });

    await user.click(screen.getByRole("button", { name: "More" }));

    expect(screen.queryByTestId).toBeDefined();
    expect(
      screen.getAllByRole("menuitem").map((node) => node.getAttribute("data-menu-item")),
    ).not.toContain("deleteReport");
    expect(screen.getByText(/Balance standard report — it cannot be deleted/)).toBeInTheDocument();
  });

  it("says nothing about Balance on an unsaved draft of your own — no delete row, no sentence", async () => {
    /* Measured 13 September (status readers, §10 row 16): a blank start or the first keystroke on
       a preset is `source: "local"` and NOT one of Balance's own, and the sentence printed on the
       mere absence of a delete row. */
    const user = userEvent.setup();
    renderBar({ onDeleteReport: null, isSystemReport: false });

    await user.click(screen.getByRole("button", { name: "More" }));

    expect(
      screen.getAllByRole("menuitem").map((node) => node.getAttribute("data-menu-item")),
    ).not.toContain("deleteReport");
    expect(screen.queryByText(/Balance standard report — it cannot be deleted/)).toBeNull();
    expect(document.querySelector("[data-menu-system-notice]")).toBeNull();
  });

  it("closes the menu on the choice, so an action is never taken twice", async () => {
    const user = userEvent.setup();
    const onArchive = vi.fn();
    renderBar({ onArchive });

    await user.click(screen.getByRole("button", { name: "More" }));
    await user.click(screen.getByRole("menuitem", { name: "To archive" }));

    expect(onArchive).toHaveBeenCalledTimes(1);
    expect(screen.queryByRole("menu")).toBeNull();
  });
});
