/**
 * The Geldstroom bar, v4.29 — the rules no rendered assertion holds.
 *
 * WHY THIS READS THE SOURCE AND NOT THE SCREEN. The card hangs on a series of hooks (period,
 * summary, categories, calm mode, drawer) and has no test at all today. A render test would
 * start with a `vi.mock` list that breaks with every new hook, and that list would be the first
 * thing someone switches off to get green. What is guarded here are RULES — which formula the
 * bar draws, whether the hatching is conditional, how many text blocks the card carries — and
 * those live in the source, not in a pixel. The same choice as `masthead-invariants.test.ts`,
 * for the same reason.
 *
 * So what this does NOT see: whether the card is 326px tall, whether the amount above the stem
 * stays inside the edge, whether the bar looks right. That is `design:check` and the designer's
 * eye.
 */
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";

const raw = readFileSync(
  join(process.cwd(), "src/components/dashboard/cashflow-waterfall.tsx"),
  "utf8",
);

/**
 * COMMENTS COME OUT BEFORE ANYTHING IS ASSERTED, and that is not tidiness but the first lesson of
 * this test. The first version tested the raw source text and fell over in three places — all
 * three because the new comment in the card names exactly the words the test forbids: it explains
 * that the abbreviation table was withdrawn, and that two i18n keys stay but are unread. An
 * assertion about what the card RENDERS must not fall over because someone writes down what it
 * no longer does.
 *
 * Block comments and line comments come out; JSX comments fall under the first. A `//` in the
 * middle of a string would be lost here too — this file has none, and that chance is smaller
 * than the certainty that more comments will be added.
 */
const src = raw.replace(/\/\*[\s\S]*?\*\//g, "").replace(/^\s*\/\/.*$/gm, "");

describe("the bar's track is max(income, expenses)", () => {
  it("computes the fill as min over max, not as income over expenses", () => {
    expect(src, "the track itself").toMatch(/const barTrack = Math\.max\(income, totalExpense\)/);
    expect(src, "the fill is the smaller of the two over the track").toMatch(
      /Math\.min\(income, totalExpense\) \/ barTrack/,
    );
  });

  it("draws the bar on that new ratio and no longer on the old one", () => {
    expect(src).toMatch(/const paidPct = Math\.min\(100, Math\.max\(0, barFilledPct\)\)/);
  });

  it("leaves `coveredPct` alone, because a SENTENCE hangs on it", () => {
    // The sentence "je inkomen dekte {pct}% van de maand" is income over expenses and must stay so.
    expect(src).toMatch(
      /const coveredPct = totalExpense > 0 \? Math\.round\(\(income \/ totalExpense\)/,
    );
    expect(src, "the sentence still reads coveredPct").toMatch(
      /readingDominant[\s\S]{0,120}pct: coveredPct/,
    );
  });

  it("hatches the rest only on a deficit", () => {
    // On a surplus the rest is unused income — hatching would claim that savings paid for it, and
    // that is exactly the claim this repair takes away.
    expect(src).toMatch(/backgroundImage: isSurplus \? undefined : HATCH/);
    expect(src, "and the surplus is strict, not equal").toMatch(
      /const isSurplus = income > totalExpense/,
    );
  });
});

describe("what stands under and above the bar", () => {
  it("puts the two figures the bar is made of under it", () => {
    expect(src).toMatch(/moneyFlow\.income[\s\S]{0,80}formatEur\(income, "row"\)/);
    expect(src).toMatch(/moneyFlow\.expenses[\s\S]{0,90}formatEur\(totalExpense, "row"\)/);
  });

  it("puts an amount above every stem, at the same pct as the stem itself", () => {
    expect(src, "the second layer").toMatch(
      /bottom: `calc\(\$\{st\.pct\.toFixed\(1\)\}% \+ 12px\)`/,
    );
    expect(src, "headroom above the tallest stem").toMatch(/mt-\[18px\][^"]*grid min-h-0 flex-1/);
  });

  it("sets those amounts unsigned, because an expense column has no opposite direction", () => {
    // R28, her ruling of 17 August: "a one-directional amount takes no sign at all". Eight
    // expense items can only go one way, so the minus sign carries nothing and borrows a meaning
    // that is not there — a red "− € 1.415" reads as an error. Her reference draws them unsigned.
    // Measured on the running board after this layer was built: all eight carried a sign, while
    // the drawer in the same card already got it right.
    // The window is 1500: the layer itself sits at character 595 and the DRAWER — which uses the
    // same `Math.abs` and always got it right — at 4179. Everything in between scopes exactly this
    // layer and cannot turn green by accident on the drawer.
    expect(src, "the layer renders the magnitude").toMatch(
      /pointer-events-none absolute inset-0 grid[\s\S]{0,1500}formatEur\(Math\.abs\(st\.bar\.value\), "row"\)/,
    );
  });

  it("keeps the names whole with an ellipsis — the abbreviation table is withdrawn", () => {
    expect(src, "no abbreviation list crept back in").not.toMatch(/"Vaste k\.|"Gezondh\.|"Bood\./);
    expect(src, "the axis still truncates").toMatch(/truncate text-center text-\[9px\]/);
  });
});

describe("Zen shows the same kind of things as Uitgavenpatroon", () => {
  // v4.32 §6. Zen showed Geldstroom as a bare line where Uitgavenpatroon shows its day strip: two
  // wide cards in one row that said different KINDS of things. The bar and the two figures under
  // it are the counterpart of the weekday block that Uitgavenpatroon hides too.
  it("puts the bar and its two figures in a detail block", () => {
    // The block must enclose the STRIP, not stand somewhere else in the card: the distance is
    // measured, not guessed — see the window below.
    expect(src, "the bar sits in a CardDetail").toMatch(
      /<CardDetail className="flex flex-col gap-\[7px\]">[\s\S]{0,400}h-\[8px\] flex-none overflow-hidden rounded-full/,
    );
  });

  it("leaves the stems outside that block, because in Zen they are the shape", () => {
    // Were the grid with the stems inside the detail block too, Zen would fold the whole band
    // shut and leave nothing to look at.
    expect(src).toMatch(/<\/CardDetail>[\s\S]{0,600}relative mt-\[18px\] grid min-h-0 flex-1/);
  });
});

describe("Zen stands at her measure", () => {
  // Measured against her v4.32 reference at the same card width: with the label 237.2px, with her
  // gaps 232.2, and with the label taken out 218.7 — her own number. Her fixture is a deficit
  // month and so never draws this label; her height can only be the version without it.
  it("uses her gaps between the blocks and within the shape", () => {
    expect(src, "between the blocks").toMatch(/flex flex-col gap-\[13px\]", dimmed/);
    expect(src, "within the shape").toMatch(/<div className="flex flex-col gap-\[5px\]">/);
    expect(src, "the old sizes are gone").not.toMatch(/gap-\[15px\]", dimmed/);
  });

  it("puts the micro-label in a detail block, so Zen lets go of it", () => {
    expect(src).toMatch(
      /net >= 0 && \([\s\S]{0,80}<CardDetail>[\s\S]{0,120}moneyFlow\.answerLabelLargest/,
    );
  });

  it("lets the stems name their shape", () => {
    // `staven onder` is R17's grammar: one shape, one placement. Measured inert on the height — it
    // is there because the card ought to say what its shape is, not because it moves anything.
    expect(src).toMatch(/data-vorm="staven onder"/);
  });
});

describe("the card carries two text blocks, not three", () => {
  it("has no separate footnote any more", () => {
    expect(src, "the deficit footnote is gone").not.toMatch(/moneyFlow\.coverageFootnote/);
    expect(src, "the surplus footnote is gone").not.toMatch(/moneyFlow\.insightSurplus/);
  });

  it("keeps the `grootste post` label on a surplus, and only there", () => {
    // v4.29 §6: on a deficit the card names the item on which the income ran out, and then
    // "grootste post" is untrue. This is existing behaviour that must stay explicitly guarded.
    expect(src).toMatch(/net >= 0 &&[\s\S]{0,200}moneyFlow\.answerLabelLargest/);
  });
});

describe("the stems carry the family colour (her delivery of 14 September 2026)", () => {
  // These three stood as expected failures while the guarded half (the apply script) had not
  // landed; they could pass only once the card drew the family, and the stage script flipped them
  // and refused a commit while that word was still there. They are ordinary tests now.
  it("draws head and stem from the item's family, not from the heat ladder", () => {
    expect(src, "the head is the token").toMatch(
      /background: mark, boxShadow: CATEGORY_MARK_HAIRLINE/,
    );
    expect(src, "the stem is the token mixed with the ground").toMatch(
      /background: categoryStemColor\(mark\)/,
    );
    expect(src, "the heat ladder is no longer on the stems").not.toMatch(
      /isAnswer \? "rgb\(var\(--h5\)\)" : "rgb\(var\(--h3\)\)"/,
    );
  });

  it("resolves the family where the item still has its id, parent included", () => {
    expect(src).toMatch(
      /mark: categoryMarkColor\(\{ id: c\.category_id, parent_id: c\.parent_id \}\)/,
    );
  });

  it("gives the remainder and Uncategorised no family", () => {
    expect(src, "the remainder").toMatch(/amount: bucket,\s*mark: categoryMarkColor\(null\)/);
    expect(src, "uncategorised").toMatch(
      /mark: categoryMarkColor\(\{ id: "cat_uncategorized" \}\)/,
    );
  });
});
