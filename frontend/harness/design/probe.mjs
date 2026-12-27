/**
 * The probe: one function that reads a rendered page and returns everything a comparison can be
 * made from — on the reference and on the app, in the same shape.
 *
 * This exists because the older `measure.mjs` answers a narrow question well and a broad one not
 * at all. It reads a hand-picked list of properties on a hand-picked list of elements above a
 * y-cap, so anything outside that list came back "clean" without ever having been looked at. A
 * report that says clean without saying what it covered is worth nothing, and this file is the
 * fix for that: it measures a documented set and NAMES what it could not measure.
 *
 * WHAT IT READS, and why each one is here rather than assumed:
 *
 *  - box            x/y/w/h, so a part can be located and its size compared
 *  - type           font-size, weight, family, line-height, letter-spacing, text-transform
 *  - colour         colour, background, border (all four sides), box-shadow, opacity
 *  - shape          border-radius, padding, gap
 *  - GAP TO SIBLING the vertical and horizontal distance to the previous painted sibling. Space
 *                   BETWEEN parts is invisible to any per-element probe, and it is where a
 *                   card's rhythm actually lives — two cards can pass every element check and
 *                   still read differently because the air between them is 4px out.
 *  - icon geometry  viewBox, drawn size, stroke width and linecap, plus the path data itself,
 *                   normalised. Two icons of the same size and colour can be different DRAWINGS,
 *                   and nothing else in the probe would notice.
 *  - text           the element's own text, trimmed — never used for matching (see surfaces),
 *                   only for reporting, so a difference can be read without opening the page
 *
 * WHAT IT CANNOT READ, stated so it never silently becomes "clean":
 *
 *  - a `::before` / `::after` has no box to measure, so its POSITION cannot be read. Everything
 *    else about it can: `getComputedStyle(el, "::before")` gives content, size, inset, ground,
 *    border and radius, and those are what a divider or a rule is made of. They are read and
 *    compared; only their painted rectangle is out of reach.
 *  - a colour that comes out of a gradient or an image reads as its computed string; the probe
 *    does not decompose it.
 *  - anything below a lazily-mounted boundary that has not mounted yet. The runner waits, but a
 *    part that never mounts is UNMEASURABLE, not equal.
 */

/** Serialised in the page: keep it self-contained, no imports, no closures over Node values. */
export const PAGE_PROBE = () => {
  const r1 = (n) => Math.round(n * 10) / 10;
  const nn = (v) => (v == null || v === "" || v === "none" || v === "normal" ? null : v);
  /** A border of width 0 is NOT a border, whatever colour the cascade left on it. Comparing the
   *  raw shorthand made 152 absent borders differ from each other by their inherited colour. */
  const border = (w, style, color) =>
    parseFloat(w) === 0 || style === "none" || /rgba?\([^)]*,\s*0\s*\)$/.test(color)
      ? null
      : `${w} ${style} ${color}`;

  /**
   * A gradient of ONE colour is a flat fill, and belongs in `bg` where the ground test can see it.
   *
   * Recorded as a `bgImage` it counted as paint unconditionally, because `paints()` only knows to
   * ask "is this the same as the ground under it" about `bg`. That is how a 1400x55 header wrapper
   * painting a flat rectangle two RGB units from the page beneath it became the loudest finding on
   * the whole board. Same failure as the transactions toolbar in the note on `paints()` — a
   * rectangle nobody can see, scored by its size.
   */
  /** The ground an element paints, counting a flat gradient as the ground it is. */
  const groundOf = (cs) => {
    if (cs.backgroundColor !== "rgba(0, 0, 0, 0)") return cs.backgroundColor;
    const flat = flatFill(cs.backgroundImage);
    return flat && flat !== "rgba(0, 0, 0, 0)" ? flat : null;
  };
  const flatFill = (img) => {
    if (!img || img === "none" || !/^linear-gradient\(/.test(img)) return null;
    const stops = [...img.matchAll(/(rgba?\([^)]*\))(?:\s+(-?[\d.]+px|-?[\d.]+%))?/g)].map((m) => ({
      colour: m[1],
      at: m[2] ?? null,
    }));
    if (!stops.length) return null;
    // All one colour: flat, whatever the positions.
    if (stops.every((s) => s.colour === stops[0].colour)) return stops[0].colour;
    /* All at the SAME position: the gradient covers no distance, so the last stop paints
       everywhere. This is the shape `env(safe-area-inset-top, 0px)` collapses to on a screen with
       no notch — three stops at 0px, and only the last one is on the glass. */
    if (stops.every((s) => s.at != null && s.at === stops[0].at))
      return stops[stops.length - 1].colour;
    return null;
  };

  /** Normalise a path so two drawings can be compared without floating-point noise. */
  const normPath = (d) =>
    (d || "")
      .replace(/([0-9]*\.[0-9]{2,})/g, (m) => String(Math.round(parseFloat(m) * 10) / 10))
      .replace(/\s+/g, " ")
      .trim();

  const iconOf = (el) => {
    const svg = el.tagName === "svg" ? el : null;
    if (!svg) return null;
    const paths = [...svg.querySelectorAll("path, rect, circle, line, polyline, polygon")].map(
      (p) => {
        const t = p.tagName.toLowerCase();
        if (t === "path") return "P" + normPath(p.getAttribute("d"));
        if (t === "circle")
          return `C${p.getAttribute("cx")},${p.getAttribute("cy")},${p.getAttribute("r")}`;
        if (t === "rect")
          return `R${p.getAttribute("x")},${p.getAttribute("y")},${p.getAttribute("width")},${p.getAttribute("height")}`;
        if (t === "line")
          return `L${p.getAttribute("x1")},${p.getAttribute("y1")},${p.getAttribute("x2")},${p.getAttribute("y2")}`;
        return t.toUpperCase() + (p.getAttribute("points") || "");
      },
    );
    const cs = getComputedStyle(svg);
    return {
      viewBox: svg.getAttribute("viewBox"),
      w: svg.getAttribute("width") ?? r1(svg.getBoundingClientRect().width),
      h: svg.getAttribute("height") ?? r1(svg.getBoundingClientRect().height),
      strokeWidth: svg.getAttribute("stroke-width") ?? nn(cs.strokeWidth),
      strokeLinecap: svg.getAttribute("stroke-linecap") ?? nn(cs.strokeLinecap),
      stroke: nn(cs.stroke),
      fill: nn(cs.fill),
      shapes: paths,
    };
  };

  /**
   * What a `::before` / `::after` paints, minus where it paints it.
   *
   * The KPI band's four cell dividers ARE pseudo-elements, and so is every inset rule of that
   * shape in this codebase — so a probe that cannot see them is blind to a whole technique
   * rather than to a detail. There is no `getBoundingClientRect` for a pseudo, but its computed
   * style is fully readable, and a 1px rule is entirely described by its width, its ground and
   * its two insets.
   *
   * `content: none` means the pseudo does not exist; `content: ""` means it does and is empty,
   * which is exactly how a rule is drawn. The two must not be conflated.
   */
  const pseudo = (el, which) => {
    const cs = getComputedStyle(el, which);
    if (!cs || cs.content === "none" || cs.content === "normal") return null;
    return {
      content: cs.content === '""' ? "" : cs.content,
      w: nn(cs.width),
      h: nn(cs.height),
      bg: groundOf(cs),
      position: nn(cs.position),
      inset: [cs.top, cs.right, cs.bottom, cs.left]
        .map((v) => (v === "auto" ? "auto" : v))
        .join(" "),
      radius: nn(cs.borderRadius),
      border: border(cs.borderTopWidth, cs.borderTopStyle, cs.borderTopColor),
      opacity: cs.opacity === "1" ? null : cs.opacity,
      transform: nn(cs.transform),
    };
  };

  const out = [];
  let index = 0;

  const walk = (el, path, prevPainted) => {
    const cs = getComputedStyle(el);
    if (cs.display === "none" || cs.visibility === "hidden") return prevPainted;
    const r = el.getBoundingClientRect();
    const painted = r.width > 0 || r.height > 0;

    let own = "";
    for (const n of el.childNodes) if (n.nodeType === 3) own += n.nodeValue;
    own = own.replace(/\s+/g, " ").trim();

    if (painted) {
      const gap = prevPainted
        ? {
            // Distance from the previous painted sibling's box to this one. Negative means
            // they overlap, which is itself a finding.
            top: r1(r.top - prevPainted.bottom),
            left: r1(r.left - prevPainted.right),
          }
        : null;
      out.push({
        i: index++,
        path,
        tag: el.tagName.toLowerCase(),
        text: own.slice(0, 80),
        x: r1(r.x),
        y: r1(r.y),
        w: r1(r.width),
        h: r1(r.height),
        gap,
        fs: nn(cs.fontSize),
        fw: nn(cs.fontWeight),
        ff: (cs.fontFamily || "").split(",")[0].replace(/["']/g, "") || null,
        lh: nn(cs.lineHeight),
        ls: nn(cs.letterSpacing),
        tt: nn(cs.textTransform),
        color: nn(cs.color),
        bg: groundOf(cs),
        // A single-colour gradient went to `bg` above; it is a ground, not an image.
        bgImage: flatFill(cs.backgroundImage) ? null : nn(cs.backgroundImage),
        radius: nn(cs.borderRadius),
        pad: nn(cs.padding),
        gapStyle: nn(cs.gap),
        borderTop: border(cs.borderTopWidth, cs.borderTopStyle, cs.borderTopColor),
        borderBottom: border(cs.borderBottomWidth, cs.borderBottomStyle, cs.borderBottomColor),
        borderLeft: border(cs.borderLeftWidth, cs.borderLeftStyle, cs.borderLeftColor),
        borderRight: border(cs.borderRightWidth, cs.borderRightStyle, cs.borderRightColor),
        shadow: nn(cs.boxShadow),
        opacity: cs.opacity === "1" ? null : cs.opacity,
        icon: iconOf(el),
        before: pseudo(el, "::before"),
        after: pseudo(el, "::after"),
      });
    }

    let prev = null;
    for (let k = 0; k < el.children.length; k++) {
      const c = el.children[k];
      prev = walk(c, `${path}>${c.tagName.toLowerCase()}[${k}]`, prev);
    }
    return painted ? r : prevPainted;
  };

  walk(document.body, "body", null);
  return out;
};

/**
 * BOTH READS IN ONE LAYOUT SNAPSHOT.
 *
 * `PAGE_PROBE` and `PAGE_CARDS` used to be two separate `page.evaluate` calls, and the page is
 * free to move between them — a font settling, an animation finishing, a lazy block arriving.
 * Measured, it did: the card list put Begrotingen's box 20px above where the element walk found
 * it, so every position inside that card came out 20px wrong, and "our title sits 20px lower than
 * hers" was an artefact of reading the two at different moments. It survived three separate
 * diagnostics because both numbers were internally consistent.
 *
 * One evaluate, one layout, one coordinate system. The two functions are handed over as source
 * and rebuilt in the page, which is the only way to keep them as the single definition of what a
 * row and a card are while still running them together.
 */
export async function probeAndCards(page, PAGE_CARDS) {
  await page.waitForTimeout(200);
  return page.evaluate(
    ([probeSrc, cardsSrc]) => {
      const probe = new Function("return " + probeSrc)();
      const cards = new Function("return " + cardsSrc)();
      return { rows: probe(), cards: cards() };
    },
    [PAGE_PROBE.toString(), PAGE_CARDS.toString()],
  );
}
