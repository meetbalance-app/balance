/**
 * The property this gate's allowlist rests on: a key that a line cannot move (#510).
 *
 * `check-micro-label.mjs` keys its DEFERRED list on `file:line`. That broke twice in one week —
 * adding 42 lines above a deferred site made the gate report it as a stale entry AND as a fresh
 * violation, in the same run. This test is the reason the type-ladder list is keyed on the file,
 * the value and the class string instead: it inserts exactly that many lines and demands the same
 * answer.
 */
import { describe, expect, it } from "vitest";

import {
  BUILDER_LADDER,
  BUILDER_SURFACE,
  DEFERRED,
  INSIGHTS_LADDER,
  INSIGHTS_NET_WORTH_FILE,
  INSIGHTS_SURFACE,
  LADDER,
  PAGE_TITLE_FILE,
  PAGE_TITLE_PX,
  PAPER_STYLESHEET,
  QUESTIONS_PILL_FILE,
  ROUNDING,
  currencySizesIn,
  pageTitleSizesIn,
  roundTo,
  sitesIn,
} from "./check-type-ladder.mjs";

const SOURCE = [
  "export function Card() {",
  "  return (",
  '    <div className="rounded-card p-4">',
  '      <span className="text-[12.5px] text-text-muted">meta</span>',
  '      <span className="text-[13px] text-text-primary">on the ladder</span>',
  '      <span className="label-group text-[9px]">drawer label</span>',
  "    </div>",
  "  );",
  "}",
].join("\n");

describe("the type ladder", () => {
  it("reports a size that is on no rung, and only that one", () => {
    const found = sitesIn(SOURCE, "src/x.tsx");
    expect(found.map((f) => f.px)).toEqual([12.5]);
  });

  it("treats R28's two micro-label rungs as rungs", () => {
    expect(LADDER.has(9)).toBe(true);
    expect(LADDER.has(10.5)).toBe(true);
    expect(sitesIn('<b className="text-[9px]" />', "src/x.tsx")).toEqual([]);
    expect(sitesIn('<b className="text-[10.5px]" />', "src/x.tsx")).toEqual([]);
  });

  it("gives the builder her five extra rungs, and only the builder", () => {
    /* THE POINT OF THE SCOPE, in one comparison: the same source, two paths, two answers. Without
       this, "registered and scoped" is a sentence in a comment and the gate would say the same
       thing about a dashboard card. */
    const hers = '<b className="text-[12.5px]" /><b className="text-[47px]" />';
    expect(sitesIn(hers, `${BUILDER_SURFACE}/report-builder-bar.tsx`)).toEqual([]);
    expect(sitesIn(hers, "src/components/dashboard/accounts-panel.tsx").map((f) => f.px)).toEqual([
      12.5, 47,
    ]);

    /* THE EXTENSION REPLACES A RUNG AS WELL AS ADDING SOME, and this assertion used to forbid
       exactly that: it read "the extension is exactly five rungs, and it never removes one of
       ours". The designer answered the open 40-versus-47 question on 9 September — "daar staat
       geen 40, die is vervangen door 47 op het voorblad" — so the builder is not a superset and
       cannot be written as one. A builder surface has no `--fs-hero`: a dashboard answer does not
       exist on paper. */
    expect([...BUILDER_LADDER].filter((px) => !LADDER.has(px)).sort((a, b) => a - b)).toEqual([
      12.5, 14.5, 27, 47,
    ]);
    // BOTH page sizes are absent from hers, and for one reason: paper has no PageHead and no
    // dashboard answer. Her cover carries 47 where a screen carries 40; 34 has no counterpart at
    // all. Written as the measured difference rather than as "adds five", which is what let this
    // file assert a superset for ten days after she had said otherwise.
    expect([...LADDER].filter((px) => !BUILDER_LADDER.has(px)).sort((a, b) => a - b)).toEqual([
      34, 40,
    ]);
    expect(
      sitesIn('<b className="text-[40px]" />', `${BUILDER_SURFACE}/x.tsx`).map((f) => f.px),
    ).toEqual([40]);

    // And the sizes her own M6c forbids stay violations, in her directory too.
    expect(
      sitesIn(
        '<b className="text-[11px]" /><b className="text-[15px]" />',
        `${BUILDER_SURFACE}/report-builder-bar.tsx`,
      ).map((f) => f.px),
    ).toEqual([11, 15]);
  });

  it("gives Insights the four sizes of her brief, and only Insights", () => {
    /* Her brief of 25 September 2026 names 52 (the masthead sentence), 46 (a finding's figure) and
       32 (the masthead's figures) and puts the net-worth figure on 34. The same source, two paths,
       two answers — the builder's scope, one directory over. */
    const hers =
      '<b className="text-[52px]" /><b className="text-[46px]" /><b className="text-[32px]" />';
    expect(sitesIn(hers, `${INSIGHTS_SURFACE}/masthead.tsx`)).toEqual([]);
    expect(sitesIn(hers, "src/components/dashboard/kpi-hero.tsx").map((f) => f.px)).toEqual([
      52, 46, 32,
    ]);
    // A superset of the ten, where the builder's replaces a rung: nothing of ours is taken away.
    expect([...INSIGHTS_LADDER].filter((px) => !LADDER.has(px)).sort((a, b) => a - b)).toEqual([
      32, 46, 52,
    ]);
    expect([...LADDER].every((px) => INSIGHTS_LADDER.has(px))).toBe(true);
    // Everything else on the page still goes through her rounding table.
    expect(
      sitesIn(
        '<b className="text-[12.5px]" /><b className="text-[22px]" />',
        `${INSIGHTS_SURFACE}/years.tsx`,
      ).map((f) => f.px),
    ).toEqual([12.5, 22]);
  });

  it("lets 52 stand for the pill card's share, in the one file that draws it", () => {
    /* Her A2 of 5 October 2026: the share large at 52. Her explicit size, so it is registered
       rather than rounded, and for that file alone: 52 in any other dashboard file is refused. */
    const figure = '<span className="num text-[52px] leading-none" />';
    expect(sitesIn(figure, QUESTIONS_PILL_FILE)).toEqual([]);
    expect(sitesIn(figure, "src/components/dashboard/kpi-hero.tsx").map((f) => f.px)).toEqual([52]);
    // The leave is the size, not the file: another off-ladder size there is still caught.
    expect(sitesIn('<b className="text-[46px]" />', QUESTIONS_PILL_FILE).map((f) => f.px)).toEqual([
      46,
    ]);
  });

  it("lets 34 stand for the net-worth figure, in the one file that draws it", () => {
    const figure = '<span className="text-[34px]" />';
    expect(pageTitleSizesIn(figure, INSIGHTS_NET_WORTH_FILE)).toEqual([]);
    // The leave is that file's, not the directory's: the masthead may not borrow the page title.
    expect(pageTitleSizesIn(figure, `${INSIGHTS_SURFACE}/masthead.tsx`)).toHaveLength(1);
  });

  it("reads the mailed route's stylesheet: a `.ts` file's font-size in px or pt, on the builder's ladder", () => {
    /* The sweep read `.tsx` only until 13 September, and the stylesheet the scheduled send is
       printed with lives in a template literal in a `.ts` file: eleven off-ladder sizes, no gate. */
    const css = [
      '  @top-left { content: "x"; font-size: 8pt; }',
      ".cover-title { font-size: 47px; }",
      ".rpt-cover .bm-word { font-size: 16px; font-weight: 600; }",
      ".toc-list li { font-size: 16px; }",
    ].join("\n");
    const found = sitesIn(css, PAPER_STYLESHEET);
    expect(found.map((f) => [f.line, f.px])).toEqual([
      [1, 10.67], // 8pt is 10.67px, on no rung
      [4, 16], // 16 on a list row is not the wordmark
    ]);
    // The same text in a component file is not CSS and is not scanned this way.
    expect(sitesIn(css, "src/components/dashboard/some-card.tsx")).toEqual([]);
  });

  it("keys on the class string, not on the line — 42 lines above changes nothing", () => {
    const shifted = `${"// a comment\n".repeat(42)}${SOURCE}`;
    const before = sitesIn(SOURCE, "src/x.tsx");
    const after = sitesIn(shifted, "src/x.tsx");
    expect(after.map((f) => f.key)).toEqual(before.map((f) => f.key));
    // and the line DID move, so the test is measuring what it claims to
    expect(after[0].line).toBe(before[0].line + 42);
  });

  it("keys on the class string the size sits in, not the whole line", () => {
    const [site] = sitesIn(
      '      <span className="text-[12.5px] text-text-muted">meta</span>',
      "src/x.tsx",
    );
    expect(site.cls).toBe("text-[12.5px] text-text-muted");
    expect(site.key).toBe("src/x.tsx|12.5|text-[12.5px] text-text-muted");
  });

  it("sees a second site with the same value and a different class as its own entry", () => {
    const found = sitesIn(
      '<a className="text-[12px] a" /><b className="text-[12px] b" />',
      "src/x.tsx",
    );
    expect(new Set(found.map((f) => f.key)).size).toBe(2);
  });
  it("does not count a sign, because a sign is not type", () => {
    /* HER RULE, and the test is hers: is the string in `messages/`? A glyph is not translatable,
       which is exactly what separates it from a word. Without this the rounding table moves the
       WORDMARK from 16px to 17px — the one element the design system has held outside the ladder
       since 3 September. */
    expect(sitesIn('<span className="font-logo text-[16px]">balance.</span>', "src/x.tsx")).toEqual(
      [],
    );
    expect(sitesIn('<span className="text-[15px]">\u2192</span>', "src/x.tsx")).toEqual([]);
    expect(sitesIn('<span className="text-[16px]">\u203a</span>', "src/x.tsx")).toEqual([]);
  });

  it("still counts a WORD at a sign's size, so the rule cannot swallow type", () => {
    /* The half of it that matters. A rule that lets a glyph through is only safe if it refuses
       the same size carrying a word — otherwise "not type" becomes a way out of the ladder. */
    expect(
      sitesIn('<span className="text-[12px]">Saldo</span>', "src/x.tsx").map((f) => f.px),
    ).toEqual([12]);
    expect(
      sitesIn('<span className="text-[12px]">{t("a.b")}</span>', "src/x.tsx").map((f) => f.px),
    ).toEqual([12]);
  });

  it("has a rounding destination for every off-ladder value this tree carries", () => {
    /* THE CLAIM THIS GATE COULD NOT MAKE BEFORE. It could find a deviation and not resolve one,
       so ninety-two sites read as ninety-two open decisions when every one of them had an answer
       three lines above the sizes it came from. A value with no destination is a real question
       and must show as one — so this fails rather than skipping it. */
    const missing = [...new Set(DEFERRED.map((d) => d.px))].filter((px) => roundTo(px) === null);
    expect(missing).toEqual([]);
    expect(roundTo(12.5)).toBe(13);
    expect(roundTo(9.5)).toBe(9);
    expect(roundTo(20)).toBe(19);
    expect(roundTo(36)).toBe(34);
    // A rung has no destination of its own — it is already where it belongs.
    for (const rung of LADDER) expect(ROUNDING.has(rung)).toBe(false);
  });
  it("refuses a currency symbol with a size of its own, even one ON the ladder", () => {
    /* STRICTER THAN THE LADDER, and that is the point: the two sites this found in the tree sat at
       11.5px, which is a rung, so nothing had ever looked at them. A currency symbol is read WITH
       the amount beside it and must inherit that amount's size; give it one and the two can drift
       apart at the next edit. Rounding such a site to a rung would fix the value and keep the
       defect. */
    expect(
      currencySizesIn('<span className="text-[11.5px]">\u20ac</span>', "src/x.tsx"),
    ).toHaveLength(1);
    expect(
      currencySizesIn('<span className="text-[12px]">\u20ac</span>', "src/x.tsx"),
    ).toHaveLength(1);
    // No size of its own: nothing to report. This is the shape a repair leaves behind.
    expect(currencySizesIn('<span className="text-text-muted">\u20ac</span>', "src/x.tsx")).toEqual(
      [],
    );
    // An AMOUNT is not a symbol — it carries digits, and it is held by the ladder like any figure.
    expect(
      currencySizesIn('<span className="text-[12px]">\u20ac 24,00</span>', "src/x.tsx"),
    ).toEqual([]);
  });

  it("holds 34 to the one file the page title lives in", () => {
    /* The rung was added on 9 September and immediately made a defect legal: Reports' hero net sat
       at 34 and stopped being a recorded deviation the moment 34 became a size. The designer caught
       that, not the gate. 19 is deliberately NOT held this way — a rung's task is the reason it
       exists, not a monopoly, and her own accounts panel puts a name on 19. */
    // Read from the source of truth rather than typed again: a test that restates the number
    // agrees with itself when the number moves.
    expect(PAGE_TITLE_PX).toBe(34);
    expect(LADDER.has(PAGE_TITLE_PX)).toBe(true);
    expect(
      pageTitleSizesIn(`<h1 className="text-[${PAGE_TITLE_PX}px]" />`, "src/components/x.tsx"),
    ).toHaveLength(1);
    expect(pageTitleSizesIn('<h1 className="text-[34px]" />', PAGE_TITLE_FILE)).toEqual([]);
    expect(pageTitleSizesIn('<h1 className="text-[34px]" />', "src/components/x.test.tsx")).toEqual(
      [],
    );
    expect(pageTitleSizesIn('<h1 className="text-[19px]" />', "src/components/x.tsx")).toEqual([]);
  });

  it("no longer calls a currency symbol a sign, so the ladder still sees it", () => {
    /* The designer narrowed her own rule within the hour: a sign that stands ALONE is form, a sign
       that belongs to a word or a number shares that thing's size. A euro never stands alone. */
    expect(
      sitesIn('<span className="text-[12px]">\u20ac</span>', "src/x.tsx").map((f) => f.px),
    ).toEqual([12]);
    // An arrow does stand alone, and stays outside the ladder.
    expect(sitesIn('<span className="text-[15px]">\u2192</span>', "src/x.tsx")).toEqual([]);
  });
});
