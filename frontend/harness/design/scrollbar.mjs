/**
 * Give a headless page the scrollbar it does not have.
 *
 * WHY THIS EXISTS. Headless Chromium — and macOS by default — draws OVERLAY scrollbars, which
 * take no layout space at all. Windows, Linux and macOS with "always show scrollbars" draw
 * CLASSIC ones, which take 15-17px out of the scroll container's content box. Every alignment
 * measurement made on this box was therefore made in the friendlier of the two worlds, and it
 * missed a real 7.5px defect for a week: the brand bar centres its column in the whole window
 * while everything under it centres the same column inside the scroller, so a classic scrollbar
 * slid the page half a scrollbar left of the bar. The owner saw it on his screen; four rounds of
 * pixel measurement here reported 0.00px, and both were correct.
 *
 * IT REPRODUCES THE LAYOUT EFFECT, NOT THE WIDGET. No Chromium flag on this box brings the classic
 * scrollbar back (`--disable-features=OverlayScrollbar` and `--disable-blink-features=
 * OverlayScrollbars` were both measured: gutter stays 0). What matters for alignment is only that
 * the scroller's content box is narrower than its border box, and padding reproduces that exactly.
 *
 * IT HONOURS `scrollbar-gutter`, which is the whole point of being able to test the fix: `stable`
 * reserves the strip on one edge and `stable both-edges` on both, and the difference between those
 * two is the difference between a page that is still misaligned and one that is not.
 */

/** What a classic scrollbar costs. 15 on Linux/Chromium, 17 on Windows — the wider one is worse. */
export const CLASSIC_SCROLLBAR_PX = 15;

/**
 * Make the page lay out as if it had a classic scrollbar. Returns what it did, so a caller can
 * report the condition it measured under rather than assuming it.
 */
export async function withClassicScrollbar(page, px = CLASSIC_SCROLLBAR_PX) {
  return page.evaluate((width) => {
    const scroller =
      [...document.querySelectorAll("main, main *")].find(
        (el) =>
          el.scrollHeight > el.clientHeight + 4 &&
          ["auto", "scroll"].includes(getComputedStyle(el).overflowY),
      ) || document.querySelector("main");
    if (!scroller) return { applied: false, reason: "no scroller found" };

    const gutter = getComputedStyle(scroller).scrollbarGutter;
    const style = document.createElement("style");
    style.id = "harness-classic-scrollbar";
    // `auto` and `stable` both take the strip off the inline-end edge; only `both-edges` reserves
    // the opposite one as well.
    const bothEdges = gutter.includes("both-edges");
    style.textContent = `main { padding-right: ${width}px !important; ${
      bothEdges ? `padding-left: ${width}px !important;` : ""
    } }`;
    document.head.appendChild(style);
    return { applied: true, gutter, bothEdges, width };
  }, px);
}

/** Take it away again, for a before/after in one page. */
export async function withoutClassicScrollbar(page) {
  return page.evaluate(() => {
    document.getElementById("harness-classic-scrollbar")?.remove();
  });
}
