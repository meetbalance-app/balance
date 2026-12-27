/**
 * Two rules from deel 1 that no rendered assertion can hold, and that erode one edit at a time.
 *
 * 1 · THE BRAND BAR'S AIR IS A RATIO, NOT TWO NUMBERS. 22px above the mark and 15px below it, and
 *     her reason is that above must be LARGER than below or the row reads as floating between the
 *     two bands rather than belonging to the top one. Neither number means anything alone, which
 *     is exactly why they drift: someone rounds the 15 up to 16 "to match the spacing", the ratio
 *     inverts by a pixel, and nothing anywhere says a rule just died. There is no spacing ladder
 *     in this codebase to catch it either — measured: none in tailwind.config.ts, none in the
 *     design-system doc, none in any gate.
 *
 * 1b · THE ROW HAS ONE ELEMENT LARGER THAN THE REST, AND IT IS THE AVATAR. Her revision of
 *     22 August took the Zen toggle from 32 to 24 so the ranking reads: large is for who you are,
 *     not for what is switched on. A single number in a className is all that holds it, and the
 *     rule dies silently the moment a second 32 appears in the row — nothing renders differently
 *     enough to notice.
 *
 * 2 · THE THREE PAGES SHARE ONE COLUMN. They used to be 1300 / 1024 / 1180 — three hardcoded
 *     numbers in three files, none of which knew about the other two. That was never a decision.
 *     The shared column is the app wrapper; a page that grows its own `max-w-` has quietly opted
 *     out again.
 *
 * THIS FILE READS SOURCE, and that is a weaker instrument than rendering — it cannot see a value
 * arriving through a variable or a shared component. It is used because the alternative is
 * nothing: both rules live in a className string on a component whose render needs the whole app
 * shell. Comments are stripped before matching, because a rule written in a comment above the
 * code would otherwise satisfy a test of the code.
 */
import { readFileSync } from "node:fs";
import { resolve } from "node:path";

import { describe, expect, it } from "vitest";

const src = (rel: string) =>
  readFileSync(resolve(__dirname, "..", "..", rel), "utf8")
    // Block and line comments out first: `// pb-[15px]` must not pass for `pb-[15px]`.
    .replace(/\/\*[\s\S]*?\*\//g, "")
    .replace(/^\s*\/\/.*$/gm, "");

describe("the brand bar's air", () => {
  const header = src("components/layout/header.tsx");

  /* THE BAR'S OWN ROW, not the first padding in a 700-line file. The first attempt matched
     `pt-[9px]` from a menu row three hundred lines away and failed against a correct bar — a
     measurement fault that reads exactly like a defect. The row is the one that carries the
     shared column's `max-w-[1300px] mx-auto`. */
  const bar = header.match(/className="([^"]*max-w-\[1300px\][^"]*)"/)?.[1] ?? "";

  it("has a row to measure at all", () => {
    expect(
      bar,
      "the brand bar's own row must be findable before its padding means anything",
    ).toContain("mx-auto");
  });

  it("is a pair, and the top is the larger of the two", () => {
    const top = bar.match(/\bpt-\[(\d+)px\]/);
    const bottom = bar.match(/\bpb-\[(\d+)px\]/);
    expect(top, "the brand bar sets its top padding explicitly").not.toBeNull();
    expect(bottom, "the brand bar sets its bottom padding explicitly").not.toBeNull();

    const above = Number(top![1]);
    const below = Number(bottom![1]);
    expect(above, "her figures: 22 above").toBe(22);
    expect(below, "her figures: 15 below").toBe(15);
    // The rule, stated separately from the two values so a future pair still has to obey it.
    expect(above, "the air above the mark must exceed the air below it").toBeGreaterThan(below);
  });

  it("has no rule under it and no height of its own", () => {
    // Her revision: the bands come apart on air alone. A border here is the old design.
    expect(header, "the brand bar draws no bottom border").not.toMatch(/border-b\s+border-border/);
    // A fixed height would let the ratio drift: padding would absorb any change symmetrically.
    expect(header, "the bar is sized by its padding, not by a height").not.toMatch(/\bh-14\b/);
  });
});

describe("the mark sits on the column's own line", () => {
  const header = src("components/layout/header.tsx");
  const lockup = src("components/ui/brand-lockup.tsx");
  const mark = src("components/ui/brand-mark.tsx");

  /**
   * MEASURED FROM THE PIXELS, not from the box. At 4x on the review instance a card's border
   * paints at 176.000 and the mark painted at 177.250 — its box was on the line and its ink was
   * not, because the mark's viewBox held two circles whose paint runs 5.5..54.5 of 60.
   *
   * IT USED TO BE A NEGATIVE MARGIN in the one caller that lined up against a column, and this
   * test asserted that the margin was DERIVED (`height x -5.5/78.5`) rather than written as
   * `-1.25px`. Her controle of 11 September ended that arrangement: our 0,390 turned out to be
   * the CSS gap, the 5,5 units of air were travelling with the mark on all eight lockups, and
   * only one of them ever undid it. The box is tight on both axes now, so there is nothing to
   * compensate for anywhere — and the assertion inverts with it.
   *
   * THE BOX IS CHECKED AGAINST THE SHAPE IT CLAIMS TO WRAP, not against a remembered string. The
   * circles and the stroke are read out of the same file and the four numbers are computed from
   * them, so a shape change that leaves the box behind is the failure this catches.
   */
  it("wraps its own ink on both axes, computed from the circles it draws", () => {
    const stroke = Number(mark.match(/strokeWidth=\{([\d.]+)\}/)?.[1]);
    const circles = [...mark.matchAll(/<circle cx="([\d.]+)" cy="([\d.]+)" r="([\d.]+)" \/>/g)].map(
      ([, cx, cy, r]) => ({ cx: Number(cx), cy: Number(cy), r: Number(r) }),
    );
    expect(circles, "the mark is two circles; the box below is computed from them").toHaveLength(2);
    expect(Number.isFinite(stroke), "the stroke width is what turns a path into ink").toBe(true);

    const half = stroke / 2;
    const minX = Math.min(...circles.map((c) => c.cx - c.r)) - half;
    const maxX = Math.max(...circles.map((c) => c.cx + c.r)) + half;
    const minY = Math.min(...circles.map((c) => c.cy - c.r)) - half;
    const maxY = Math.max(...circles.map((c) => c.cy + c.r)) + half;
    const wanted = `viewBox="${minX} ${minY} ${maxX - minX} ${maxY - minY}"`;

    expect(
      mark,
      `the box must be exactly ${wanted} — her rule is strak om de vorm, inclusief de
      halve streekbreedte, and a box wider than its ink is what made the gap read 0,39 while the
      reader saw 0,45`,
    ).toContain(wanted);
  });

  it("draws the counterweight in the brand dot's tan, and the big circle in the text colour", () => {
    expect(mark).toMatch(/<g className="stroke-brand-dot">\s*<circle cx="30" cy="23" r="11.5" \/>/);
    expect(mark).toMatch(/stroke="currentColor"/);
  });

  it("compensates for nothing, because there is nothing left to compensate for", () => {
    /* THE INVERSE OF THE OLD ASSERTION, and it is the half that can rot. A tight box makes every
       lockup flush by construction; a margin re-added on top of it would push the ink OFF the
       column in the other direction, and it would look deliberate because it used to be. */
    expect(
      lockup,
      "a tight box needs no negative margin — re-adding one moves the ink",
    ).not.toMatch(/marginLeft/);
    expect(lockup, "the mark is still sized from the computed height, never a literal").toMatch(
      /height: `\$\{markHeight\}px`/,
    );
    /* AND THE HEADER ASKS FOR A SIZE AND NOTHING ELSE. `flushLeft` left with the compensation it
       existed for; without this line the chrome row could grow a second measure again, which is
       the exact fault the lockup component was written to end. */
    expect(header, "the chrome row asks the lockup for one measure only").toMatch(
      /<BrandLockup size=\{25\} \/>/,
    );
  });
});

describe("the three pages share one column", () => {
  it("neither Insights nor Help caps its own width", () => {
    for (const file of [
      "components/insights/insights-page.tsx",
      "components/help/help-screen.tsx",
    ]) {
      const text = src(file);
      const own = text.match(/\bmax-w-(?:\[\d+px\]|\d?xl|screen-\w+)/);
      expect(
        own?.[0] ?? null,
        `${file} narrows itself to ${own?.[0]} — the shared column is the app wrapper`,
      ).toBeNull();
    }
  });
});

describe("the icon row's ranking", () => {
  const zen = src("components/dashboard/rest-mode-switch.tsx");
  const header = src("components/layout/header.tsx");

  it("gives the board's state two halves of one size, so the row cannot move", () => {
    /* HER PILL — 26 square per half on 9 September, 29 since her answer of 11 September, which
       took the chrome up one notch and the capsule with it. It read 24 in a single round box
       before either. The rule that mattered has not changed through any of that: ONE size for
       every button in the capsule, written once. A size that appears inside a state branch is a
       size that differs between the states, and the row shifts when the reader switches.
       THREE BUTTONS NOW, not two: her §1 puts the cards action in this capsule, and her execution
       note is that all three come from one size source. This assertion is that source. */
    const box = zen.match(/"grid h-\[(\d+)px\] w-\[(\d+)px\] flex-none place-items-center/);
    expect(box, "every button in the capsule sizes itself in one place").not.toBeNull();
    expect(Number(box![1]), "her figure: 29 tall").toBe(29);
    expect(Number(box![2]), "her figure: 29 wide").toBe(29);
    expect(
      zen,
      "no second box size anywhere in the control — the rule is 21 and is not a box",
    ).not.toMatch(/h-\[(?!29px|21px)\d+px\]/);
  });

  it("fills the half you are in, which reverses her own ruling of 25 August", () => {
    /* WORTH READING BEFORE CHANGING. This assertion used to demand the opposite, in her words:
       "a ring with a glow, and expressly NOT a fill — five flat fills were tried and none of them
       read as 'on'. A `bg-` here would be the whole revision quietly undone." That was true of a
       SINGLE toggle, where a fill has to mean "switched on"; in a pill of two halves it means
       "this one", which is a different job for the same ink. Her complete header draws it filled.

       So the ring and its glow are gone, and with them `#C2A25E` / `#8A6D3A` — the app's only
       hardcoded colour pair in a tsx source. That is the part this test now protects. */
    const branches = zen.match(/active\s*\?\s*"([^"]*)"\s*:\s*"([^"]*)"/);
    expect(branches, "the two halves pick their state in one ternary").not.toBeNull();
    const [, on, off] = branches!;

    expect(on, "the half you are in is filled").toMatch(/\bbg-chrome\b/);
    expect(on, "and its ink is the one that ground carries").toMatch(/\btext-on-chrome\b/);
    expect(off, "the other half carries no ground").toMatch(/\bbg-transparent\b/);
    expect(off, "and no ring either").not.toMatch(/\bborder-\[/);
    expect(zen, "no ring survives anywhere").not.toMatch(/\bshadow-\[/);
    expect(zen, "and no hardcoded colour").not.toMatch(/#[0-9a-fA-F]{6}/);
  });

  it("leaves the avatar as the largest element in the desktop row", () => {
    /* EVERY NUMBER HERE MOVED ON 11 SEPTEMBER and the RANKING is what the test is about, so it
       survived: the avatar is the largest thing in the row, and nothing else reaches it.
       Her table took the chrome one notch up — the box 24 -> 28, the avatar 32 -> 36, the row
       32 -> 40. The row's own height is deliberately not in the ranking: a row that is taller
       than its contents is what stops the avatar from setting that height by accident, which is
       the same reason the 32 was excused before.
       A 36-SQUARE, NOT EVERY 36. What the ranking is about is an ELEMENT as large as the avatar,
       and that is a square: both dimensions, in one className. */
    const squares = header.match(/h-\[36px\][^"]*w-\[36px\]|w-\[36px\][^"]*h-\[36px\]/g) ?? [];
    expect(
      squares.length,
      `one 36x36 element in this file and it is the avatar — found ${squares.length}`,
    ).toBe(1);
    const larger = header.match(/h-\[(?:29|[3-9]\d)px\]/g) ?? [];
    expect(
      larger.filter((size) => size !== "h-[36px]" && size !== "h-[40px]"),
      "nothing in the header may be larger than the avatar, and only the row may equal it",
    ).toEqual([]);
    // FOUR 28s, AND THE FOURTH IS THE ONE THE OLD VERSION OF THIS TEST NAMED. Three are the chrome
    // row's glyph boxes since her notch (24 -> 28); the fourth is the phone row's Help target,
    // which was already 28 and is the documented exception — the glyph shrinking to the desktop's
    // chip would take a tap target with it. Her notch made the two coincide, which is why they can
    // no longer be told apart by size and are counted together here.
    expect(
      header.match(/h-\[28px\]/g)?.length,
      "three 28px chrome boxes plus the phone row's 28px tap target",
    ).toBe(4);
    expect(header, "the rule is 25 — three short of the 28 box").toMatch(/h-\[25px\] w-px/);
  });

  it("keeps the capsule's glyph at 15 while the chrome row's is 18", () => {
    /* HER ACCEPTANCE SENTENCE 3, added on 11 September when the four that belong with this round
       finally arrived: *"De drie knoppen in de bordgroep zijn even groot op elk tandje, en hun
       teken blijft 15 terwijl de icoonrij op 18 staat."*

       IT IS THE PAIR THAT MATTERS, which is why both numbers are read rather than one asserted.
       They are two answers to the same question — how big is a glyph — and they differ on purpose:
       her 9 September ruling retired 15 for 16 for a glyph standing ALONE in a box, which is the
       chrome row and went to 18 with the notch; her 11 September answer names 15 for these three,
       which stand inside a capsule. A later hand "harmonising" them would be undoing a decision
       while believing it was tidying, and nothing renders differently enough to notice. */
    const capsule = [...zen.matchAll(/size=\{(\d+)\}/g)].map((m) => Number(m[1]));
    expect(capsule.length, "all three buttons in the capsule size their glyph").toBe(3);
    expect(
      new Set(capsule).size,
      `the capsule's glyphs are ${capsule.join("/")} — one size, always`,
    ).toBe(1);
    expect(capsule[0], "her figure for a glyph inside the capsule").toBe(15);

    const row = [...header.matchAll(/<Row[A-Za-z]+ size=\{(\d+)\}/g)].map((m) => Number(m[1]));
    expect(row.length, "the chrome row's own glyphs must be findable").toBeGreaterThan(1);
    expect(new Set(row).size, `the chrome row draws ${row.join("/")} — one size there too`).toBe(1);
    expect(row[0], "her figure for a glyph standing alone in the row").toBe(18);
    expect(
      capsule[0]! < row[0]!,
      "a glyph in a capsule is smaller than one standing alone — that is the whole distinction",
    ).toBe(true);
  });
});
