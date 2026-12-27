/**
 * The page head's contract — the two rules that are easiest to lose (deel 1).
 *
 * A HEAD WITH TWO THINGS ON THE RIGHT IS A TOOLBAR, and the brand bar above it already is one.
 * "One control or one status line, never both" is her rule, and it is the kind of rule that erodes
 * one caller at a time: nobody adds a second action deliberately, they add "just the count as
 * well". The type says `action?: React.ReactNode`, which happily accepts a fragment of two — so
 * the type cannot hold this and a test has to.
 *
 * THE EYEBROW CARRIES `label-micro` RATHER THAN ITS OWN SIZE, and it used to carry `label-group`.
 * Her first draft asked for 9.5px/.16em, which is neither class R28 knows; she took an existing
 * class instead of adding a fourth row, and picked the 9px one. She corrected that on 10 September
 * 2026 — a page head is the most permanent thing a screen has, and her duration test puts anything
 * permanent on 10.5. What this case is about did not change: the eyebrow carries a CLASS NAME and
 * never a hand-rolled copy of the same three values.
 */
import { describe, expect, it } from "vitest";

import { renderWithI18n } from "@/test/render";
import { PageHead } from "./page-head";

describe("PageHead", () => {
  it("gives the eyebrow R28's class rather than a hand-rolled size", () => {
    const { container, unmount } = renderWithI18n(<PageHead eyebrow="DAY 25 OF 31" title="Help" />);

    const eyebrow = container.querySelector(".label-micro");
    expect(
      eyebrow,
      "the eyebrow must carry `label-micro`, not its own px/tracking/weight",
    ).not.toBeNull();
    expect(
      container.querySelector(".label-group"),
      "9px was her deel-1 choice and she corrected it on 10 September; the eyebrow is 10.5 now",
    ).toBeNull();
    expect(eyebrow!.textContent).toBe("DAY 25 OF 31");
    // A hand-rolled copy is the shape the gate exists to catch: uppercase plus a small explicit
    // size and no class. If one ever appears here it will be on this element.
    expect(eyebrow!.className).not.toMatch(/text-\[\d/);
    unmount();
  });

  it("draws no eyebrow row when there is nothing to put in it", () => {
    const { container, unmount } = renderWithI18n(<PageHead title="Reports" />);
    expect(container.querySelector(".label-micro")).toBeNull();
    unmount();
  });

  it("keeps the action slot singular", () => {
    const { container, unmount } = renderWithI18n(
      <PageHead title="Reports" action={<button type="button">{"Period"}</button>} />,
    );
    // The head has exactly two columns: the title stack and the action. Anything that adds a
    // third place for a control has changed the rule rather than used the component.
    const columns = container.firstElementChild!.children;
    expect(columns.length, "title stack + one action, and nothing else").toBe(2);
    expect(columns[1]!.querySelectorAll("button").length).toBe(1);
    unmount();
  });

  it("drops the action column entirely when a page has no action", () => {
    const { container, unmount } = renderWithI18n(<PageHead title="Reports" />);
    // Not an empty div left standing: an empty flex child still takes the gap, which is what puts
    // a title 28px off the left line on the one page that has nothing on the right.
    expect(container.firstElementChild!.children.length).toBe(1);
    unmount();
  });
});
