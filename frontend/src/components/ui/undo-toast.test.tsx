import { useState } from "react";
import userEvent from "@testing-library/user-event";
import { renderWithI18n as render, screen, waitFor } from "@/test/render";
import { describe, expect, it } from "vitest";
import { DialogShell } from "./dialog-shell";
import { useUndoToast } from "./undo-toast";

/**
 * THE BAR HAD NO TEST, WHICH IS WHY IT COULD BE DEAD FOR ITS WHOLE LIFE.
 *
 * `UndoToastProvider` read `DialogPortalContainerContext` inside itself — above every provider of
 * that context — so the in-dialog branch was unreachable and every bar rendered bottom-left of the
 * window, behind whatever panel raised it. Nothing failed, because nothing looked.
 *
 * What is pinned here is the DECISION, not the pixels: a bar raised from inside an open surface is
 * placed against that surface, and one raised with nothing open is not. jsdom has no layout, so the
 * measured numbers are meaningless — the presence of measured placement is not.
 */

const TOAST_MESSAGE = "20 transactions moved";
const OPEN_LABEL = "Open dialog";
const SHOW_LABEL = "Do the thing";

function ShowButton() {
  const showToast = useUndoToast();
  return (
    <button onClick={() => showToast({ message: TOAST_MESSAGE, onUndo: () => {} })}>
      {SHOW_LABEL}
    </button>
  );
}

function Harness({ withDialog }: { withDialog: boolean }) {
  const [open, setOpen] = useState(false);
  return (
    <div>
      <button onClick={() => setOpen(true)}>{OPEN_LABEL}</button>
      {withDialog && open ? (
        <DialogShell onClose={() => setOpen(false)} ariaLabel="Demo" panelClassName="p-4">
          <ShowButton />
        </DialogShell>
      ) : (
        <ShowButton />
      )}
    </div>
  );
}

describe("UndoToast placement", () => {
  it("places the bar against the panel when one is open", async () => {
    const user = userEvent.setup();
    render(<Harness withDialog />);

    await user.click(screen.getByRole("button", { name: OPEN_LABEL }));
    await screen.findByRole("dialog", { name: "Demo" });
    await user.click(screen.getByRole("button", { name: SHOW_LABEL }));

    const bar = await screen.findByRole("status");
    expect(bar).toHaveTextContent(TOAST_MESSAGE);
    await waitFor(() => {
      // Measured against the open surface: `left`/`bottom` are written as inline style, and the
      // window-corner class is gone. Before the fix this element carried `bottom-6 left-6` and no
      // inline placement at all, whatever was open.
      expect(bar.style.left).not.toBe("");
      expect(bar.style.bottom).not.toBe("");
    });
    expect(bar.className).not.toContain("left-6");
  });

  it("falls back to the window corner when nothing is open", async () => {
    const user = userEvent.setup();
    render(<Harness withDialog={false} />);

    await user.click(screen.getByRole("button", { name: SHOW_LABEL }));

    const bar = await screen.findByRole("status");
    expect(bar).toHaveTextContent(TOAST_MESSAGE);
    expect(bar.className).toContain("left-6");
    expect(bar.style.left).toBe("");
  });

  it("stays where it was raised when a dialog opens after it", async () => {
    /* MEASURED 3 SEPTEMBER 2026: a report was saved (bar with "Laat zien", eight seconds) and
       "Rapport verwijderen" chosen while it stood. The bar followed the TOP surface onto the
       confirmation dialog — over "Annuleren" and "Verwijderen". A bar belongs to the surface it was
       raised on, and the window corner is that surface here. */
    const user = userEvent.setup();
    render(<Harness withDialog />);

    await user.click(screen.getByRole("button", { name: SHOW_LABEL }));
    const bar = await screen.findByRole("status");
    expect(bar.className).toContain("left-6");

    await user.click(screen.getByRole("button", { name: OPEN_LABEL }));
    await screen.findByRole("dialog", { name: "Demo" });

    expect(screen.getByRole("status").className).toContain("left-6");
    expect(screen.getByRole("status").style.left).toBe("");
  });

  it("keeps the bar out from under every scrim", async () => {
    const user = userEvent.setup();
    render(<Harness withDialog={false} />);

    await user.click(screen.getByRole("button", { name: SHOW_LABEL }));

    // Not `z-[40]`, which is the layer SidePanel's blurred scrim sits on — equal z-index loses the
    // DOM-order tiebreak to a scrim that portals in later, and that was the reported symptom.
    const bar = await screen.findByRole("status");
    expect(bar.className).toContain("z-[var(--z-toast)]");
  });

  it("stands under the sheet when the caller asks for the centre, and counts THINGS when it merges", async () => {
    /* HER 4 SEPTEMBER RULING, both halves, on the one screen they are about. §5: "in de bouwer is
       er geen ORB en staat het vel in het midden" — the bar sits bottom-centre at 26px there, and
       bottom-left everywhere else, which the two tests above pin. §7: two deletions close together
       merge into one bar — and the number in it is BLOCKS, not bars. The weighted case is the one
       that would lie without `mergeCount`: three blocks and then one more is four, and a provider
       that counts bars says two. */
    /* Constants, like OPEN_LABEL above: the hardcoded-JSX rule is on in tests too, and it is
       right to be — a literal in JSX is a string the reader could see. */
    const THREE = "delete three";
    const ONE = "delete one";
    function BuilderDeletes() {
      const showToast = useUndoToast();
      const merged = (count: number) => `${count} blokken verwijderd`;
      return (
        <div>
          <button
            onClick={() =>
              showToast({
                message: "3 blokken verwijderd",
                mergeKey: "block-deleted",
                mergedMessage: merged,
                mergeCount: 3,
                place: "center",
              })
            }
          >
            {THREE}
          </button>
          <button
            onClick={() =>
              showToast({
                message: "Verwijderd",
                mergeKey: "block-deleted",
                mergedMessage: merged,
                place: "center",
              })
            }
          >
            {ONE}
          </button>
        </div>
      );
    }

    const user = userEvent.setup();
    render(<BuilderDeletes />);

    await user.click(screen.getByRole("button", { name: THREE }));
    const bar = await screen.findByRole("status");
    expect(bar.className, "the builder pill is centred, not in the corner").toContain("left-1/2");
    expect(bar.className).toContain("bottom-[26px]");
    expect(bar.className).not.toContain("left-6");

    await user.click(screen.getByRole("button", { name: ONE }));
    await waitFor(() => {
      expect(
        screen.getByRole("status"),
        "three blocks and then one is four blocks, not two bars",
      ).toHaveTextContent("4 blokken verwijderd");
    });
  });
});
