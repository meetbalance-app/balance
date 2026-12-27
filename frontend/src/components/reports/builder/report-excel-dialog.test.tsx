/**
 * "Excel downloaden" is a DIALOG (§19), and its failure has her §25 shape.
 *
 * MEASURED ON 3 SEPTEMBER 2026: the menu item started the download at once, and a failure was a
 * red line under the bar. She draws a 420 dialog with a file name, one choice, a note and a
 * Downloaden button (`bouwer bewaren.dc.html:152-161`), and its failure state with one line inside
 * it (`bouwer toetsenbord en fouten.dc.html:98-104`).
 */
import { afterEach, beforeAll, describe, expect, it, vi } from "vitest";
import userEvent from "@testing-library/user-event";
import { screen } from "@testing-library/react";

import { renderWithI18n } from "@/test/render";
import { ReportExcelDialog } from "./report-excel-dialog";

beforeAll(() => {
  globalThis.ResizeObserver = class {
    observe() {}
    unobserve() {}
    disconnect() {}
  } as unknown as typeof ResizeObserver;
});

const mounted: Array<{ unmount: () => void }> = [];
afterEach(() => {
  while (mounted.length) mounted.pop()?.unmount();
});

function open(overrides: Partial<Parameters<typeof ReportExcelDialog>[0]> = {}) {
  const onSave = vi.fn();
  const view = renderWithI18n(
    <ReportExcelDialog
      defaults={{ fileName: "Balance — Household cashflow", scope: "all" }}
      onCancel={vi.fn()}
      onSave={onSave}
      isSaving={false}
      {...overrides}
    />,
  );
  mounted.push(view);
  return { onSave };
}

describe("the Excel dialog", () => {
  it("stands on her 420 shell with a name, one choice about the contents, and her note", () => {
    open();
    const dialog = screen.getByRole("dialog", { name: "Download Excel" });
    expect(dialog.className).toContain("sm:w-[420px]");
    expect(screen.getByLabelText("File name")).toHaveValue("Balance — Household cashflow");
    expect(screen.getByRole("button", { name: "All blocks" })).toHaveAttribute(
      "aria-pressed",
      "true",
    );
    expect(screen.getByRole("button", { name: "Only the tables" })).toHaveAttribute(
      "aria-pressed",
      "false",
    );
    expect(dialog.textContent).toContain("One sheet per block");
  });

  it("hands back the trimmed name and the chosen scope", async () => {
    const user = userEvent.setup();
    const { onSave } = open();
    await user.click(screen.getByRole("button", { name: "Only the tables" }));
    const name = screen.getByLabelText("File name");
    await user.clear(name);
    await user.type(name, "  August  ");
    await user.click(screen.getByRole("button", { name: "Download" }));
    expect(onSave).toHaveBeenCalledWith({ fileName: "August", scope: "tables" });
  });

  it("keeps the dialog open on failure with one line that says what did not happen", () => {
    open({ error: "The file was not made. Try again." });
    expect(screen.getByRole("dialog", { name: "Download Excel" })).toBeInTheDocument();
    const line = screen.getByRole("alert");
    expect(line).toHaveAttribute("data-excel-error");
    expect(line.textContent).toBe("The file was not made. Try again.");
    // The button comes back as it was (§25): still there, still enabled.
    expect(screen.getByRole("button", { name: "Download" })).toBeEnabled();
  });

  it("stands the failure line UNDER the button row, as she draws it (§25)", () => {
    /* "eronder staat één regel" — her drawing puts the foot before the line in all three dialogs;
       ours stood the line above the foot until 13 September. The panel is a plain column, so DOM
       order is the order on screen. */
    open({ error: "The file was not made. Try again." });
    const line = screen.getByRole("alert");
    const button = screen.getByRole("button", { name: "Download" });
    expect(button.compareDocumentPosition(line) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  });
});
