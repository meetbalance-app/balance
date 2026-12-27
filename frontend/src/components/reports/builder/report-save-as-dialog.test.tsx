/**
 * Her two save dialogs stand on the 420 shell (§19: "alle vier getekend op de schil van 4b
 * (420px)"). Measured at 480 on 3 September 2026 — the size a dialog carrying a growing list
 * gets, which two fields are not.
 */
import { afterEach, beforeAll, describe, expect, it, vi } from "vitest";
import { screen } from "@testing-library/react";

import { renderWithI18n } from "@/test/render";
import { ReportSaveAsDialog } from "./report-save-as-dialog";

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

describe("the save-as dialogs", () => {
  it.each([
    ["report", "Save as new report", "Save as new"],
    ["template", "Save as template", "Save template"],
  ] as const)("%s: stands on 420 and carries her button word", (kind, title, submit) => {
    const view = renderWithI18n(
      <ReportSaveAsDialog
        open
        kind={kind}
        defaultName="Household cashflow"
        defaultDescription=""
        taken={[]}
        isSubmitting={false}
        onClose={vi.fn()}
        onSubmit={vi.fn()}
      />,
    );
    mounted.push(view);
    const dialog = screen.getByRole("dialog", { name: title });
    expect(dialog.className).toContain("sm:w-[420px]");
    expect(screen.getByRole("button", { name: submit })).toBeInTheDocument();
  });
});
