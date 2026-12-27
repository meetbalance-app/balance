import { useState } from "react";
import userEvent from "@testing-library/user-event";
import { renderWithI18n as render, screen, waitFor } from "@/test/render";
import { describe, expect, it } from "vitest";
import { DialogShell } from "./dialog-shell";

const OPEN_DIALOG_LABEL = "Open dialog";
const DEMO_DIALOG_LABEL = "Demo dialog";
const FIRST_ACTION_LABEL = "First action";
const SECOND_ACTION_LABEL = "Second action";

function Harness() {
  const [open, setOpen] = useState(false);

  return (
    <div>
      <button onClick={() => setOpen(true)}>{OPEN_DIALOG_LABEL}</button>
      {open && (
        <DialogShell
          onClose={() => setOpen(false)}
          ariaLabel={DEMO_DIALOG_LABEL}
          panelClassName="bg-white p-4"
        >
          <button>{FIRST_ACTION_LABEL}</button>
          <button>{SECOND_ACTION_LABEL}</button>
        </DialogShell>
      )}
    </div>
  );
}

describe("DialogShell", () => {
  it("traps tab focus and restores focus on close", async () => {
    const user = userEvent.setup();
    render(<Harness />);

    const openButton = screen.getByRole("button", { name: OPEN_DIALOG_LABEL });
    await user.click(openButton);

    const dialog = await screen.findByRole("dialog", { name: DEMO_DIALOG_LABEL });
    expect(dialog).toBeInTheDocument();

    await waitFor(() => {
      expect(screen.getByRole("button", { name: FIRST_ACTION_LABEL })).toHaveFocus();
    });

    await user.tab();
    expect(screen.getByRole("button", { name: SECOND_ACTION_LABEL })).toHaveFocus();

    await user.tab();
    expect(screen.getByRole("button", { name: FIRST_ACTION_LABEL })).toHaveFocus();

    await user.keyboard("{Escape}");

    await waitFor(() => {
      expect(screen.queryByRole("dialog", { name: DEMO_DIALOG_LABEL })).not.toBeInTheDocument();
    });
    expect(openButton).toHaveFocus();
  });
});
