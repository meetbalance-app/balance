/**
 * Which of `CardDetail`'s three boxes a class lands on, and why that is worth a test.
 *
 * `className` deliberately lands two levels in, on the CONTENT, so that a border or a padding
 * cannot hold the collapsing track open — the component's own head measures what that used to
 * cost. That is right for everything that draws and wrong for exactly one class: `min-w-0`, which
 * is not about drawing but about whether this box may shrink inside its parent's flex row.
 *
 * The owner's ruling of 10 September 2026 moved four cards' reading lines inside `CardDetail`,
 * and on Veilig that line stands beside a 40px figure with `min-w-0 truncate` on it. Landing that
 * `min-w-0` on the content instead of on the item would leave the item at its automatic minimum
 * width — its own text — so a long sentence would push out of the card on a narrow screen. The
 * card's FULL state would have changed while its resting one was being changed, and nothing would
 * have said so. `itemClassName` is the answer, and this is the assertion that keeps it true.
 *
 * The third case is the one the whole component exists for: collapsed content leaves the reading
 * and tab order, which `inert` does in one attribute.
 */
import { beforeEach, describe, expect, it } from "vitest";

import { renderWithI18n, screen, fireEvent } from "@/test/render";
import { RestModeProvider } from "@/hooks/use-rest-mode";
import { RestModeSwitch } from "@/components/dashboard/rest-mode-switch";
import { CardDetail } from "@/components/ui/card-detail";
import { answerFetches, NO_ANSWER } from "@/test/network-brake";

// What its screens fetch beyond this file's mocks, answered by nothing, as in CI (#1907).
beforeEach(() => answerFetches({ "/api/v1/preferences/dashboard.rest": NO_ANSWER }));

/* Out of the JSX and into a constant: the house lint refuses hardcoded text in a tag, and it
   refuses it in a test too, which is right — a literal here is a string the suite reads back. */
const READING = "the reading line";

function render() {
  return renderWithI18n(
    <RestModeProvider>
      <RestModeSwitch />
      <CardDetail itemClassName="min-w-0" className="truncate text-text-muted">
        <span>{READING}</span>
      </CardDetail>
    </RestModeProvider>,
  );
}

/** The outer box — the caller's flex or grid item, and the one the track collapses. */
function itemBox(container: HTMLElement): HTMLElement {
  const el = container.querySelector<HTMLElement>("[data-detail-collapse]");
  if (!el) throw new Error("no collapse box rendered");
  return el;
}

describe("CardDetail's boxes", () => {
  it("puts itemClassName on the item and className on the content, never the other way round", () => {
    const { container, unmount } = render();
    const item = itemBox(container);

    expect(item.className, "the item may shrink inside its parent's row").toContain("min-w-0");
    expect(
      item.className,
      "and it carries none of the drawing, which would hold the track open",
    ).not.toContain("truncate");

    const content = screen.getByText(READING).parentElement;
    expect(content?.className, "the drawing sits on the content").toContain("truncate");
    expect(content?.className).toContain("text-text-muted");
    unmount();
  });

  it("takes its content out of the reading order once the board rests", () => {
    // The board rests by default since 13 September 2026, so the full state is chosen first —
    // stored the way the pill's "Everything" half stores it — and the test walks INTO rest.
    window.localStorage.setItem("balance.dashboard.rest", "0");
    const { container, unmount } = render();
    expect(itemBox(container).hasAttribute("inert"), "not while the board is full").toBe(false);

    fireEvent.click(screen.getByRole("button", { name: /zen/i }));

    expect(itemBox(container).hasAttribute("inert"), "and inert the moment it does").toBe(true);
    unmount();
  });

  it("carries no filter while the board is full, so a drawer inside hangs from its card", () => {
    // Any filter but `none` makes the layer the containing block of an absolutely placed child:
    // `blur-0` hung the recurring card's drawer from this layer, narrower than the card (27 Sep).
    window.localStorage.setItem("balance.dashboard.rest", "0");
    const { unmount } = render();
    const content = screen.getByText(READING).parentElement;
    expect(content?.className).toContain("filter-none");
    expect(content?.className).not.toContain("blur-0");
    unmount();
  });
});
