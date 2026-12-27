/**
 * Finding the SAME surface, and the same part of it, on two documents that share no markup.
 *
 * The reference is a hand-written prototype; the app is React. There is no selector that means
 * the same thing on both, and matching on text is how a comparison quietly resolves to the wrong
 * element and reports a confident table of nonsense. So parts are found STRUCTURALLY: a card is
 * a box with a serif title in its top-left, the answer is the largest type inside it, the
 * reading line is the first small text under the answer, the shape is the first band under that.
 * Those definitions hold on both documents without either needing test ids.
 *
 * A part that cannot be found is reported as ABSENT rather than skipped — the difference between
 * "the app does not draw this" and "the probe did not look" is the whole point of the exercise.
 */

/** In-page: the card boxes. Both sides mark a card, they just mark it differently. */
export const PAGE_CARDS = () => {
  const r1 = (n) => Math.round(n * 10) / 10;
  const nodes = [
    ...document.querySelectorAll("[data-kaart], section.card, div.card, article.card"),
  ];
  const seen = [];
  /**
   * The card, not the wrapper it happens to be nested in.
   *
   * `data-kaart` moved onto the masonry wrapper (R9's container queries hang off it) and this
   * selector reads that attribute FIRST, so nine of the sixteen cards were measured on a
   * `div.group/card` that has no ground, no padding, no radius and no shadow — while the real
   * `section.card` one level down carried her exact values. The audit reported it as eighty-one
   * differences, including "your card has no background", and none of them were there.
   *
   * The repair is the same question this harness keeps failing to ask: is this the same element
   * on both sides? An element that paints NOTHING of its own and contains a card-shaped child
   * filling the identical box is a wrapper, and the child is the card.
   */
  const unwrap = (el) => {
    const c = getComputedStyle(el);
    const paints =
      c.backgroundColor !== "rgba(0, 0, 0, 0)" ||
      c.boxShadow !== "none" ||
      parseFloat(c.borderTopWidth) > 0;
    if (paints) return el;
    const box = el.getBoundingClientRect();
    for (const kid of el.querySelectorAll("[data-kaart], section.card, div.card, article.card")) {
      const k = kid.getBoundingClientRect();
      if (
        Math.abs(k.x - box.x) <= 1 &&
        Math.abs(k.y - box.y) <= 1 &&
        Math.abs(k.width - box.width) <= 1 &&
        Math.abs(k.height - box.height) <= 1
      )
        return kid;
    }
    return el;
  };
  for (const raw of nodes) {
    const el = unwrap(raw);
    const cs = getComputedStyle(el);
    if (cs.display === "none" || cs.visibility === "hidden") continue;
    const r = el.getBoundingClientRect();
    if (r.width < 120 || r.height < 40) continue;
    // A card nested inside another card is a panel, not a card.
    if (
      seen.some(
        (s) =>
          r.x >= s.x - 1 && r.y >= s.y - 1 && r.right <= s.right + 1 && r.bottom <= s.bottom + 1,
      )
    )
      continue;
    /**
     * Its title — what NAMES the card, and pointedly NOT the biggest text near its top.
     *
     * Taking the biggest made the two KPI cards and the pulse bar report their own AMOUNT as
     * their title, so they paired with nothing and the run announced six missing cards that were
     * sitting in plain sight. A title is a serif heading or a tracked micro-label; a 40px figure
     * is neither.
     */
    let title = null;
    let best = Infinity;
    for (const t of el.querySelectorAll("*")) {
      const tr = t.getBoundingClientRect();
      if (tr.top - r.top > 60) continue;
      let own = "";
      for (const n of t.childNodes) if (n.nodeType === 3) own += n.nodeValue;
      own = own.replace(/\s+/g, " ").trim();
      if (!own) continue;
      // sr-only: a 1x1 clipped box. Her signal sentences live there, at 17px serif, and they
      // read as titles to any rule that only looks at type.
      if (tr.width <= 2 || tr.height <= 2) continue;
      const cs2 = getComputedStyle(t);
      const fs = parseFloat(cs2.fontSize);
      const serifHeading = /newsreader|lora|serif/i.test(cs2.fontFamily) && fs >= 15 && fs < 26;
      const microLabel = cs2.textTransform === "uppercase" && parseFloat(cs2.letterSpacing) >= 0.5;
      if (!serifHeading && !microLabel) continue;
      // Top-most, then left-most. On the four-cell band four micro-labels sit on one line, and
      // a tie broken by DOM order gave the reference "Kosten" and the app "Inkomen" — one card,
      // two names, and the pairing lost it.
      // Top rounded to a 6px band FIRST: four labels on one visual line differed by a pixel
      // between the two documents, and a raw top made that pixel outrank the reading order.
      const score = Math.round(tr.top / 6) * 100000 + Math.round(tr.left);
      if (title === null || score < best) {
        best = score;
        title = own;
      }
    }
    seen.push({
      title,
      titleTop: best || null,
      x: r1(r.x),
      y: r1(r.y),
      right: r1(r.right),
      bottom: r1(r.bottom),
      w: r1(r.width),
      h: r1(r.height),
      pad: getComputedStyle(el).padding,
      gap: getComputedStyle(el).gap,
      radius: getComputedStyle(el).borderRadius,
      bg: getComputedStyle(el).backgroundColor,
      border: `${getComputedStyle(el).borderTopWidth} ${getComputedStyle(el).borderTopStyle} ${getComputedStyle(el).borderTopColor}`,
      shadow: getComputedStyle(el).boxShadow === "none" ? null : getComputedStyle(el).boxShadow,
    });
  }
  return seen;
};

/** Rows of the probe that fall inside a card's box. */
/**
 * Everything ABOVE the first card — the strip the audit was blind to by construction.
 *
 * Its own note called this "the next gap", and looking at the two renders side by side it is the
 * gap that matters most: the header carries the brand, the period chip, the theme controls, the
 * language switch and the avatar, and it is the first thing anyone sees. Nothing in it was ever
 * compared, so a heavier ring on the period chip or a control she does not draw at all cost the
 * report nothing.
 *
 * Bounded at the first card's top rather than by a selector: neither document marks a "header" in
 * a way the other would recognise, and the one structural fact that holds on both is that this
 * strip sits above everything that is a card. Same reasoning as the rest of this file.
 */
export function rowsAboveCards(rows, cards) {
  if (!cards.length) return [];
  const firstTop = Math.min(...cards.map((c) => c.y));
  return rows.filter((r) => r.y + r.h <= firstTop + 1 && r.w > 4 && r.h > 4);
}

export function rowsInside(rows, card) {
  return rows.filter(
    (r) =>
      // NOT the card itself. `footer` looks for "the last box with a rule above it", and a card
      // has a border on all four sides — so on every card without a real footer the search fell
      // through to the card, and reported the card's own padding, radius and shadow as a footer
      // that differed from hers in nine ways. Sixty invented findings from one missing guard.
      !(
        Math.abs(r.x - card.x) < 0.6 &&
        Math.abs(r.y - card.y) < 0.6 &&
        Math.abs(r.w - card.w) < 0.6
      ) &&
      r.x >= card.x - 1 &&
      r.y >= card.y - 1 &&
      r.x + r.w <= card.right + 1 &&
      r.y + r.h <= card.bottom + 1,
  );
}

/**
 * `partsOf` and `COMPARED` USED TO LIVE HERE and are deliberately gone.
 *
 * They named seven parts of a card — tile, title, subtitle, answer, reading, shape, footer — and
 * compared fifteen properties on each. Measured, that reached 85 of 1631 painted elements, so
 * every "no open findings" this harness produced was a statement about the seven rather than
 * about the card. `pair.mjs` replaces them: every element inside a paired card is matched on
 * position, kind and type size, and everything that does not match is reported as unpaired.
 *
 * What survives here is what still has no equivalent: finding the CARDS themselves, and the box
 * test that says which elements are inside one.
 */
