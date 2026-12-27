import { useState } from "react";
import userEvent from "@testing-library/user-event";
import { renderWithI18n as render, screen, waitFor } from "@/test/render";
import { describe, expect, it } from "vitest";
import { SidePanel } from "./side-panel";
import { BottomSheet } from "@/components/mobile/mobile-ui";

/**
 * `aria-modal="true"` IS A PROMISE, and two of the three shells were not keeping it.
 *
 * `SidePanel` set the attribute, assigned `panelRef` and then never read it: no focus trap, no
 * initial focus, no restore. Tab walked out of an open panel into the page behind it — for a
 * screen-reader user, the exact opposite of what the attribute says. Five panels ran on it,
 * including the change-password panel. `BottomSheet` did not even claim to be a dialog: no role,
 * no `aria-modal`, no name, nothing focus-related.
 *
 * These tests are about the PROMISE, not about the pixels: focus goes in, stays in, and comes back.
 */

const OPEN = "Open";
const OUTSIDE = "outside button";
const FIRST = "first";
const LAST = "last";
const TITLE = "Panel title";

function PanelHarness({ closeOnOutside }: { closeOnOutside?: boolean }) {
  const [open, setOpen] = useState(false);
  return (
    <div>
      <button onClick={() => setOpen(true)}>{OPEN}</button>
      <button>{OUTSIDE}</button>
      <SidePanel
        open={open}
        onClose={() => setOpen(false)}
        title={TITLE}
        closeOnOutside={closeOnOutside}
      >
        <button>{FIRST}</button>
        <button>{LAST}</button>
      </SidePanel>
    </div>
  );
}

describe("SidePanel keeps the promise it makes", () => {
  it("moves focus into the panel when it opens", async () => {
    const user = userEvent.setup();
    render(<PanelHarness />);

    await user.click(screen.getByRole("button", { name: OPEN }));

    const panel = await screen.findByRole("dialog", { name: TITLE });
    await waitFor(() => expect(panel.contains(document.activeElement)).toBe(true));
  });

  it("keeps Tab inside the panel instead of walking out of it", async () => {
    const user = userEvent.setup();
    render(<PanelHarness />);
    await user.click(screen.getByRole("button", { name: OPEN }));
    const panel = await screen.findByRole("dialog", { name: TITLE });
    await waitFor(() => expect(panel.contains(document.activeElement)).toBe(true));

    // Enough presses to leave the panel several times over if nothing were holding them.
    for (let i = 0; i < 8; i++) {
      await user.tab();
      expect(panel.contains(document.activeElement)).toBe(true);
    }
  });

  it("wraps backwards too", async () => {
    const user = userEvent.setup();
    render(<PanelHarness />);
    await user.click(screen.getByRole("button", { name: OPEN }));
    const panel = await screen.findByRole("dialog", { name: TITLE });
    await waitFor(() => expect(panel.contains(document.activeElement)).toBe(true));

    for (let i = 0; i < 5; i++) {
      await user.tab({ shift: true });
      expect(panel.contains(document.activeElement)).toBe(true);
    }
  });

  it("gives the focus back to whatever opened it", async () => {
    const user = userEvent.setup();
    render(<PanelHarness />);
    const trigger = screen.getByRole("button", { name: OPEN });
    await user.click(trigger);
    await screen.findByRole("dialog", { name: TITLE });

    await user.keyboard("{Escape}");

    await waitFor(() => expect(screen.queryByRole("dialog", { name: TITLE })).toBeNull());
    await waitFor(() => expect(document.activeElement).toBe(trigger));
  });
});

describe("BottomSheet is a dialog now, not a stack of divs", () => {
  it("carries role, aria-modal and a name from its title", async () => {
    render(
      <BottomSheet open onClose={() => {}} title={TITLE}>
        <button>{FIRST}</button>
      </BottomSheet>,
    );

    const sheet = await screen.findByRole("dialog", { name: TITLE });
    expect(sheet.getAttribute("aria-modal")).toBe("true");
  });

  it("takes a name from ariaLabel when it shows no title", async () => {
    render(
      <BottomSheet open onClose={() => {}} ariaLabel={TITLE}>
        <button>{FIRST}</button>
      </BottomSheet>,
    );

    await screen.findByRole("dialog", { name: TITLE });
  });

  it("holds the focus like the other two shells", async () => {
    const user = userEvent.setup();
    render(
      <div>
        <button>{OUTSIDE}</button>
        <BottomSheet open onClose={() => {}} title={TITLE}>
          <button>{FIRST}</button>
          <button>{LAST}</button>
        </BottomSheet>
      </div>,
    );

    const sheet = await screen.findByRole("dialog", { name: TITLE });
    await waitFor(() => expect(sheet.contains(document.activeElement)).toBe(true));

    for (let i = 0; i < 6; i++) {
      await user.tab();
      expect(sheet.contains(document.activeElement)).toBe(true);
    }
  });
});
