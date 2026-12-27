/**
 * A PRESS THAT DID NOT LAND ON THE PANEL MUST NOT BECOME A DRAG OF THE PANEL.
 *
 * THE DEFECT, measured on :3010 on 2 September. The inspector's `Gegevensbron` menu could not be
 * used with a mouse: sixteen items, not one of them choosable, and the menu still open after every
 * click — while the keyboard changed the value on the first try. The owner had reported the
 * symptom without the cause: "Keuzemenu's bij blokopties staan vol met opties die niet gekozen
 * kunnen worden."
 *
 * THE CAUSE. React routes events through the REACT tree, not the DOM tree. A `Select` renders its
 * list into `document.body` through a portal, but in React it is still a child of this panel — so
 * pressing an option fired the panel's `onPointerDown`, which took `setPointerCapture` on itself.
 * Every later pointer event then retargeted to the panel, the option never received its
 * `pointerup`, and Radix never committed the choice.
 *
 * The event log that named it:
 *
 *     pointerdown           reaches the option
 *     setPointerCapture by  div.z-30.rounded-card.border      <- the panel
 *     pointerup             target = the panel, not the option
 *
 * This test presses inside a portalled child and asserts the panel does not take the pointer.
 * `setPointerCapture` is the whole mechanism, so it is what is watched.
 */
import { createPortal } from "react-dom";
import { describe, expect, it, vi } from "vitest";
import { fireEvent } from "@testing-library/react";

import { renderWithI18n } from "@/test/render";

import { FloatingInspector } from "./floating-inspector";

/* NOT JSX TEXT: the lint policy forbids literal copy in a component, and a fixture is a component.
   The three strings are what the fixture is made of, so they are named. */
const OPTION_TEXT = "choice";
const PANEL_TEXT = "panel body";
const BLOCK_TEXT = "block";

/** A child of the panel in React, a child of `document.body` in the DOM — exactly a Select's list. */
function PortalledMenu() {
  return createPortal(
    /* `aria-selected` because a bare `role="option"` is an incomplete option — the same rule the
       real Select follows, and jsx-a11y is right to ask for it even in a fixture. */
    <div data-portalled role="option" aria-selected={false}>
      {OPTION_TEXT}
    </div>,
    document.body,
  );
}

function draw() {
  return renderWithI18n(
    <div>
      <div data-widget-id="w1">{BLOCK_TEXT}</div>
      <FloatingInspector anchorId="w1" stacked={false} moved={null} onMove={vi.fn()}>
        <div data-inside>{PANEL_TEXT}</div>
        <PortalledMenu />
      </FloatingInspector>
    </div>,
  );
}

/* jsdom has no pointer capture at all, so the spy IS the observation — and it has to exist before
   the component can call it. */
function watchCapture() {
  const calls: string[] = [];
  Element.prototype.setPointerCapture = function (this: Element) {
    calls.push(this.className || this.tagName);
  } as typeof Element.prototype.setPointerCapture;
  Element.prototype.releasePointerCapture = function () {} as never;
  Element.prototype.hasPointerCapture = function () {
    return false;
  } as never;
  return calls;
}

describe("the floating inspector and the menus it renders", () => {
  it("does not take the pointer when the press landed in a portalled child", () => {
    const calls = watchCapture();
    const view = draw();

    const option = document.querySelector("[data-portalled]")!;
    expect(option.parentElement, "the fixture must portal, or this proves nothing").toBe(
      document.body,
    );

    fireEvent.pointerDown(option, { pointerId: 1, clientX: 400, clientY: 300 });
    expect(calls, "a press on a portalled option is not a drag of the panel").toEqual([]);
    view.unmount();
  });

  it("still takes the pointer for a press on its own body, or it cannot be moved", () => {
    /* THE INVERSION. Without this the assertion above passes on a panel that never drags at all,
       which is a different design and not the one her §28 describes. */
    const calls = watchCapture();
    const view = draw();

    fireEvent.pointerDown(document.querySelector("[data-inside]")!, {
      pointerId: 1,
      clientX: 400,
      clientY: 300,
    });
    expect(calls.length, "a press on the panel itself still starts a drag").toBe(1);
    view.unmount();
  });
});
