import { useRef, useState } from "react";
import { createPortal } from "react-dom";
import userEvent from "@testing-library/user-event";
import { renderWithI18n as render, screen, waitFor } from "@/test/render";
import { describe, expect, it, vi } from "vitest";
import { DialogShell } from "./dialog-shell";
import { useDismissable } from "@/lib/use-dismissable";

/**
 * THE HOUSE RULE FOR CLOSING THINGS, pinned — owner's ruling of 16 August 2026.
 *
 * Three shells and about seventeen hand-rolled popovers each decided on their own when a floating
 * surface closes, and they disagreed on all of it: mousedown here, click there, five popovers with
 * no Escape at all, and a written rule in docs/rules/frontend.md that applied to one shell and was
 * broken at six of its fourteen call sites.
 *
 * The rule now:
 *   A · a surface you are only READING closes on a click beside it, and on Escape
 *   B · a surface holding a FORM or a SELECTION closes only through Cancel, the cross, or Escape —
 *       decided by what the surface holds, never by what has been typed into it so far
 *   C · Escape always closes, and only the overlay in FRONT answers it
 *
 * (C) is the one that was silently broken everywhere: dismiss handlers listen on `document`, which
 * knows nothing about depth, so a confirmation opened from inside a panel took both down at once.
 */

const OPEN = "Open";
const INNER = "Open inner";
const BODY = "outer body";
const INNER_BODY = "inner body";
const INSIDE = "inside";
const OUTSIDE = "outside";

function Harness({ closeOnBackdrop }: { closeOnBackdrop?: boolean }) {
  const [open, setOpen] = useState(false);
  return (
    <div>
      <button onClick={() => setOpen(true)}>{OPEN}</button>
      {open && (
        <DialogShell
          onClose={() => setOpen(false)}
          ariaLabel="Outer"
          closeOnBackdrop={closeOnBackdrop}
        >
          <p>{BODY}</p>
        </DialogShell>
      )}
    </div>
  );
}

function NestedHarness() {
  const [outer, setOuter] = useState(false);
  const [inner, setInner] = useState(false);
  return (
    <div>
      <button onClick={() => setOuter(true)}>{OPEN}</button>
      {outer && (
        <DialogShell onClose={() => setOuter(false)} ariaLabel="Outer">
          <button onClick={() => setInner(true)}>{INNER}</button>
          {inner && (
            <DialogShell onClose={() => setInner(false)} ariaLabel="Inner">
              <p>{INNER_BODY}</p>
            </DialogShell>
          )}
        </DialogShell>
      )}
    </div>
  );
}

describe("dismissal — category B, a form surface", () => {
  it("does NOT close on a click beside it", async () => {
    const user = userEvent.setup();
    render(<Harness closeOnBackdrop={false} />);
    await user.click(screen.getByRole("button", { name: OPEN }));
    const dialog = await screen.findByRole("dialog", { name: "Outer" });

    // The overlay is the dialog's parent; pressing on it is "beside the panel".
    await user.click(dialog.parentElement!);

    expect(screen.getByRole("dialog", { name: "Outer" })).toBeInTheDocument();
  });

  it("still closes on Escape — a key is deliberate where a stray click is not", async () => {
    const user = userEvent.setup();
    render(<Harness closeOnBackdrop={false} />);
    await user.click(screen.getByRole("button", { name: OPEN }));
    await screen.findByRole("dialog", { name: "Outer" });

    await user.keyboard("{Escape}");

    await waitFor(() => expect(screen.queryByRole("dialog", { name: "Outer" })).toBeNull());
  });
});

describe("dismissal — category A, a reading surface", () => {
  it("closes on a click beside it", async () => {
    const user = userEvent.setup();
    render(<Harness />);
    await user.click(screen.getByRole("button", { name: OPEN }));
    const dialog = await screen.findByRole("dialog", { name: "Outer" });

    await user.click(dialog.parentElement!);

    await waitFor(() => expect(screen.queryByRole("dialog", { name: "Outer" })).toBeNull());
  });
});

describe("dismissal — category C, only the overlay in front answers", () => {
  it("one Escape closes the inner dialog and leaves the outer one open", async () => {
    const user = userEvent.setup();
    render(<NestedHarness />);
    await user.click(screen.getByRole("button", { name: OPEN }));
    await user.click(await screen.findByRole("button", { name: INNER }));
    await screen.findByRole("dialog", { name: "Inner" });

    await user.keyboard("{Escape}");

    await waitFor(() => expect(screen.queryByRole("dialog", { name: "Inner" })).toBeNull());
    // Before the stack, this press closed both — the outer dialog's document listener had no way
    // to know something was standing on top of it.
    expect(screen.getByRole("dialog", { name: "Outer" })).toBeInTheDocument();
  });

  it("a second Escape then closes the one underneath", async () => {
    const user = userEvent.setup();
    render(<NestedHarness />);
    await user.click(screen.getByRole("button", { name: OPEN }));
    await user.click(await screen.findByRole("button", { name: INNER }));
    await screen.findByRole("dialog", { name: "Inner" });

    await user.keyboard("{Escape}");
    await waitFor(() => expect(screen.queryByRole("dialog", { name: "Inner" })).toBeNull());
    await user.keyboard("{Escape}");

    await waitFor(() => expect(screen.queryByRole("dialog", { name: "Outer" })).toBeNull());
  });
});

describe("useDismissable", () => {
  function Popover({ onClose, outside }: { onClose: () => void; outside?: boolean }) {
    const [ref, setRef] = useState<HTMLDivElement | null>(null);
    useDismissable({
      open: true,
      onClose,
      inside: [{ current: ref }],
      outside,
    });
    return (
      <div>
        <div ref={setRef} data-testid="popover">
          {INSIDE}
        </div>
        <button>{OUTSIDE}</button>
      </div>
    );
  }

  it("closes on a press outside, and not on a press within", async () => {
    const user = userEvent.setup();
    const onClose = vi.fn();
    render(<Popover onClose={onClose} />);

    await user.click(screen.getByTestId("popover"));
    expect(onClose).not.toHaveBeenCalled();

    await user.click(screen.getByRole("button", { name: OUTSIDE }));
    expect(onClose).toHaveBeenCalled();
  });

  it("closes on Escape — the half five popovers were missing", async () => {
    const user = userEvent.setup();
    const onClose = vi.fn();
    render(<Popover onClose={onClose} />);

    await user.keyboard("{Escape}");

    expect(onClose).toHaveBeenCalled();
  });

  it("leaves the pointer alone when outside dismissal is switched off", async () => {
    const user = userEvent.setup();
    const onClose = vi.fn();
    render(<Popover onClose={onClose} outside={false} />);

    await user.click(screen.getByRole("button", { name: OUTSIDE }));

    expect(onClose).not.toHaveBeenCalled();
  });
});

describe("dismissal — category C reaches the mouse too", () => {
  /**
   * A POPOVER THAT PORTALS ITS OWN POPOVER. The period picker's panel is portalled to the body and
   * so is the calendar of the `DateInput` standing in it, so the calendar is the panel's SIBLING in
   * the DOM, not its child. `contains()` therefore answers "outside" for a press on a day, the
   * panel closes, the calendar unmounts with it, and the click never reaches the day. Depth is the
   * missing fact, and the stack already knows it — it was only ever read for Escape.
   */
  function PortalledChildPopover({ onOuterClose }: { onOuterClose: () => void }) {
    // `useRef`, not a state ref, because that is what the real pair does: a ref is filled during
    // the commit that mounts the portal, so the effect that registers the surface sees it. A state
    // ref is written a render too late and the child would never reach the stack — the harness
    // would then agree with the bug.
    const outerRef = useRef<HTMLDivElement>(null);
    const innerRef = useRef<HTMLDivElement>(null);
    const [inner, setInner] = useState(false);
    useDismissable({ open: true, onClose: onOuterClose, inside: [outerRef] });
    useDismissable({ open: inner, onClose: () => setInner(false), inside: [innerRef] });
    return (
      <div>
        <div ref={outerRef} data-testid="outer-popover">
          <button onClick={() => setInner(true)}>{INNER}</button>
        </div>
        {inner &&
          createPortal(
            <div ref={innerRef}>
              <button>{INNER_BODY}</button>
            </div>,
            document.body,
          )}
        <button>{OUTSIDE}</button>
      </div>
    );
  }

  it("a press inside a portalled child popover leaves the popover underneath open", async () => {
    const user = userEvent.setup();
    const onOuterClose = vi.fn();
    render(<PortalledChildPopover onOuterClose={onOuterClose} />);
    await user.click(screen.getByRole("button", { name: INNER }));

    await user.click(await screen.findByRole("button", { name: INNER_BODY }));

    expect(onOuterClose).not.toHaveBeenCalled();
  });

  it("and the press outside both still closes the one underneath", async () => {
    const user = userEvent.setup();
    const onOuterClose = vi.fn();
    render(<PortalledChildPopover onOuterClose={onOuterClose} />);

    await user.click(screen.getByRole("button", { name: OUTSIDE }));

    expect(onOuterClose).toHaveBeenCalled();
  });
});
