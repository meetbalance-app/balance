/**
 * HER RULE, AS A RATIO INSTEAD OF A REMEMBERED PAIR OF NUMBERS.
 *
 * Her change 2 (`Wijziging 2`) of 11 September 2026, in her words: *"Hij staat nu op de maat van de icoonrij, maar
 * hij hangt aan een titel van 34. Dat is precies de regel uit tokens.css §45: een teken dat bij een
 * woord hoort, deelt de maat van dat woord. Als losstaand teken zou 15 goed zijn; dit is er geen."*
 *
 * SHE GIVES AN INSTANCE, NOT A CONSTANT: an 18px glyph and a 9px gap beside a 34px title. For one
 * commit this board's title was 30 — R29's own choice — and the built values were her ratios
 * against that. She then ruled the board up to 34, so the ratios now land on her own numbers
 * exactly. The RATIOS are still what this file asserts, at her request: *"Jullie toets op de
 * verhoudingen (0,529 / 0,265 / 0,06) blijft de juiste vorm — die vangt de volgende keer dat
 * iemand aan de titel komt."*
 *
 * THE TITLE IS NOT READ FROM THIS COMPONENT ANY MORE, and that is the point of the first
 * assertion. The flyout used to spell `text-[30px]` while `PageHead` said 34, so one of four page
 * heads sat off `--fs-paginakop` and nothing compared them. The size now arrives from `PageHead`;
 * a size respelled here would be that drift starting again.
 *
 * WHAT WAS MEASURED BEFORE ANY OF IT MOVED, on the running board, because four of her six "before"
 * readings did not describe this tree: the glyph was 12 and not the 15 she read, the stroke 1,3
 * (which she had right), the colour already `--c-text-muted`, and the row already `items-center`
 * rather than the `baseline` she describes. Her other half — row on baseline, glyph on
 * `align-self: center` — is therefore a no-op here; both middles measured 139.00.
 *
 * THIS FILE READS SOURCE. It cannot see a value arriving through a variable, and it cannot see what
 * the browser paints. It reads THREE files on purpose — the title lives in `PageHead`, the glyph
 * in the flyout and half the gap in the caller's trigger class, which is exactly the shape that
 * drifts.
 */
import { readFileSync } from "node:fs";
import { resolve } from "node:path";

import { describe, expect, it } from "vitest";

const src = (rel: string) =>
  readFileSync(resolve(__dirname, rel), "utf8")
    // Comments out first: a ratio explained in prose above the code must not satisfy a test of it.
    .replace(/\/\*[\s\S]*?\*\//g, "")
    .replace(/^\s*\/\/.*$/gm, "");

const flyout = src("period-picker-flyout.tsx");
const board = src("dashboard-page.tsx");
const pageHead = src("../ui/page-head.tsx");

/** Her instance: an 18px glyph and a 9px gap beside a 34px title. */
const HER_TITLE = 34;
const HER_GLYPH = 18;
const HER_GAP = 9;
/** One pixel of slack at these sizes — the built values are whole pixels, her ratios are not. */
const SLACK = 1;

describe("the month's chevron takes the measure of the month", () => {
  /** The ONE page-head size, from the component all four screens read it from. */
  const title = Number(pageHead.match(/font-serif text-\[(\d+)px\]/)?.[1]);
  /** The chevron's own box and reach, from the flyout's title branch. */
  const chevron = flyout.match(
    /"relative top-\[([\d.]+)px\] h-\[(\d+)px\] w-\[\d+px\] p-\[(\d+)px\]/,
  );

  it("reads both numbers out of the source at all", () => {
    expect(Number.isFinite(title), "the title's size sets everything else on this row").toBe(true);
    expect(
      chevron,
      "the chevron's box, reach and offset must be findable to be asserted",
    ).not.toBeNull();
  });

  it("takes its title's size from PageHead instead of spelling one of its own", () => {
    /* The drift this closes: the flyout said 30 and PageHead said 34, so the board was the only
       one of four page heads off `--fs-paginakop` — two of her rulings that had never met. */
    const titleBranch = flyout.match(/"num[^"]*"/)?.[0];
    expect(titleBranch, "the title branch's className must be findable").toBeDefined();
    expect(
      titleBranch,
      `the board respells its own page-head size in ${titleBranch} — the size belongs to PageHead,
      which is where Help, Envelopes and Reports all read it`,
    ).not.toMatch(/text-\[\d/);
  });

  it("draws a glyph at her ratio to the title, not at the icon row's measure", () => {
    const box = Number(chevron?.[2]);
    const reach = Number(chevron?.[3]);
    // Padding on an SVG shrinks what it draws: the glyph is the content box.
    const glyph = box - 2 * reach;
    expect(
      glyph,
      `the glyph draws at ${glyph} beside a ${title}px title, which is ${(glyph / title).toFixed(3)}
      of it; her rule puts it at ${(HER_GLYPH / HER_TITLE).toFixed(3)} — ${((HER_GLYPH / HER_TITLE) * title).toFixed(1)} here`,
    ).toBeCloseTo((HER_GLYPH / HER_TITLE) * title, -Math.log10(SLACK * 2));
  });

  it("leaves her gap between the word and the mark, counted across both files", () => {
    const reach = Number(chevron?.[3]);
    // The row's own gap is spelled in the caller's trigger class, so the visible gap is the two.
    const rowGap = Number(board.match(/"-mx-\[8px\] -my-\[4px\] gap-\[(\d+)px\]/)?.[1]);
    expect(Number.isFinite(rowGap), "the dashboard's trigger class carries the row's gap").toBe(
      true,
    );
    const visible = rowGap + reach;
    expect(
      visible,
      `the word and the mark sit ${visible} apart (row ${rowGap} + reach ${reach}) beside a
      ${title}px title; her ratio is ${(HER_GAP / HER_TITLE).toFixed(3)}, which is
      ${((HER_GAP / HER_TITLE) * title).toFixed(1)} here`,
    ).toBeCloseTo((HER_GAP / HER_TITLE) * title, -Math.log10(SLACK * 2));
  });

  it("hangs the mark below the middle, because a text line's middle sits high", () => {
    const drop = Number(chevron?.[1]);
    /* Her 2px at 34 is "ongeveer 6% van de titelmaat, dus schaalt mee als die verandert" — the
       same cause as the brand mark's, where centring on the line box read 2.90px high. A drop of
       zero is the failure this catches: it looks correct and is the state she rejected. */
    expect(drop, "the chevron must be pushed below the centre, not left on it").toBeGreaterThan(0);
    expect(
      drop,
      `it drops ${drop}px beside a ${title}px title; her 2 at 34 is 6% of the title, so ${(0.06 * title).toFixed(1)} here`,
    ).toBeCloseTo(0.06 * title, 0);
  });
});
