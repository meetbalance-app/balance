import { renderWithI18n as render } from "@/test/render";
import { describe, expect, it } from "vitest";
import { AllocationBar, allocationSegments } from "./allocation-bar";

/**
 * HER PANEL 35b OF 19 SEPTEMBER 2026 — the division by kind as one bar on the allocation ladder.
 * Four steps in order of amount, a fifth kind on the neutral with its own name, from six kinds on
 * one neutral fold "Overig"; one kind is no bar; whole percentages.
 */

type Holding = { kind: string; eur: number };
const label = (kind: string) => kind.toUpperCase();
const segmentsOf = (items: Holding[]) =>
  allocationSegments(
    items,
    (h) => h.kind,
    (h) => h.eur,
    label,
    "Other",
  );

describe("the allocation ladder", () => {
  it("gives the four largest kinds the four steps, in order of amount", () => {
    const s = segmentsOf([
      { kind: "etf", eur: 15 },
      { kind: "stock", eur: 57 },
      { kind: "fund", eur: 19 },
      { kind: "fund", eur: 0 },
      { kind: "bond", eur: 6 },
    ]);
    expect(s.map((x) => [x.key, x.tone, Math.round(x.share * 100)])).toEqual([
      ["stock", "alloc-1", 59],
      ["fund", "alloc-2", 20],
      ["etf", "alloc-3", 15],
      ["bond", "alloc-4", 6],
    ]);
  });

  it("lets a fifth kind keep its name on the neutral, and folds the sixth and beyond into Overig", () => {
    const five = segmentsOf([
      { kind: "a", eur: 50 },
      { kind: "b", eur: 20 },
      { kind: "c", eur: 15 },
      { kind: "d", eur: 10 },
      { kind: "crypto", eur: 5 },
    ]);
    expect(five[4]).toMatchObject({
      key: "crypto",
      label: "CRYPTO",
      tone: "neutral",
      folded: false,
    });
    const seven = segmentsOf([
      { kind: "a", eur: 50 },
      { kind: "b", eur: 20 },
      { kind: "c", eur: 15 },
      { kind: "d", eur: 9 },
      { kind: "e", eur: 3 },
      { kind: "f", eur: 2 },
      { kind: "g", eur: 1 },
    ]);
    expect(seven).toHaveLength(5);
    expect(seven[4]).toMatchObject({
      key: "rest",
      label: "Other",
      tone: "neutral",
      folded: true,
      eur: 6,
    });
  });

  it("draws no bar for one kind, and none when a missing rate made the whole unknowable", () => {
    expect(
      segmentsOf([
        { kind: "stock", eur: 100 },
        { kind: "stock", eur: 50 },
      ]),
    ).toEqual([]);
    expect(
      segmentsOf([
        { kind: "stock", eur: 100 },
        { kind: "etf", eur: Number.NaN },
      ]),
    ).toEqual([]);
    expect(segmentsOf([])).toEqual([]);
  });

  it("renders the segments at their share with the legend in whole percentages", () => {
    const s = segmentsOf([
      { kind: "stock", eur: 57 },
      { kind: "fund", eur: 19 },
      { kind: "etf", eur: 24 },
    ]);
    render(<AllocationBar segments={s} />);
    const bar = document.querySelector("[data-allocation-bar]")!;
    expect(bar).not.toBeNull();
    const widths = Array.from(bar.querySelectorAll("[data-allocation-segment]")).map(
      (el) => (el as HTMLElement).style.width,
    );
    // jsdom normalises "57.00%" to "57%"; what matters is that no 56.99999999999999 reaches the style.
    expect(widths).toEqual(["57%", "24%", "19%"]);
    expect(bar.textContent).toContain("STOCK 57%");
    expect(bar.textContent).toContain("ETF 24%");
    expect(bar.textContent).toContain("FUND 19%");
    // The hairline on every segment, hers.
    for (const el of bar.querySelectorAll("[data-allocation-segment]"))
      expect((el as HTMLElement).style.boxShadow).toContain("var(--ladder-hairline)");
  });
});

/* THE DEBTS IN THE BAR — her A12 of 5 October 2026: a debt read as one more thing owned, in the
   same family between the assets. The owed kinds stand at the right end, in clay, as ONE segment
   named Debts (her follow-up the same day): two segments in the same clay read as one. */
const OWED = new Set(["mortgage", "loan"]);
const withDebts = (items: Holding[]) =>
  allocationSegments(
    items,
    (h) => h.kind,
    (h) => h.eur,
    label,
    "Other",
    { isOwed: (kind) => OWED.has(kind), label: "Debts" },
  );

describe("the debts in the bar", () => {
  it("stand at the right end in clay, and the ladder is the owned kinds' alone", () => {
    const s = withDebts([
      { kind: "property", eur: 385000 },
      { kind: "mortgage", eur: 243500 },
      { kind: "fund", eur: 28400 },
    ]);
    expect(s.map((x) => [x.key, x.tone])).toEqual([
      ["property", "alloc-1"],
      ["fund", "alloc-2"],
      ["owed", "owed"],
    ]);
    // The share is of the gross, both sides positive, as before.
    expect(Math.round(s[2]!.share * 100)).toBe(37);
  });

  it("are one segment named Debts, a mortgage and a loan together", () => {
    const s = withDebts([
      { kind: "property", eur: 385000 },
      { kind: "loan", eur: 9400 },
      { kind: "mortgage", eur: 243500 },
      { kind: "fund", eur: 28400 },
    ]);
    expect(s.filter((x) => x.tone === "owed")).toEqual([
      {
        key: "owed",
        label: "Debts",
        eur: 252900,
        share: 252900 / 666300,
        tone: "owed",
        folded: true,
      },
    ]);
    expect(s.at(-1)!.key).toBe("owed");
  });

  it("fold past four among the owned kinds, never with a debt", () => {
    const s = withDebts([
      { kind: "a", eur: 50 },
      { kind: "b", eur: 20 },
      { kind: "c", eur: 15 },
      { kind: "d", eur: 10 },
      { kind: "e", eur: 5 },
      { kind: "mortgage", eur: 400 },
    ]);
    expect(s.map((x) => [x.key, x.tone])).toEqual([
      ["a", "alloc-1"],
      ["b", "alloc-2"],
      ["c", "alloc-3"],
      ["d", "alloc-4"],
      ["e", "neutral"],
      ["owed", "owed"],
    ]);
  });

  it("draws the debts' segment and its square in the expense tone", () => {
    render(
      <AllocationBar
        segments={withDebts([
          { kind: "property", eur: 385000 },
          { kind: "mortgage", eur: 243500 },
        ])}
      />,
    );
    const segment = document.querySelector('[data-allocation-segment="owed"]')!;
    expect(segment.className).toContain("bg-expense");
    const legend = document.querySelector('[data-allocation-legend="owed"]')!;
    expect(legend.textContent).toBe("Debts 39%");
    expect(legend.querySelector("[aria-hidden]")!.className).toContain("bg-expense");
    const owned = document.querySelector('[data-allocation-legend="property"] [aria-hidden]')!;
    expect(owned.className).not.toContain("bg-expense");
  });
});
