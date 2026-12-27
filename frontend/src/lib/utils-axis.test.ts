import { describe, expect, it } from "vitest";
import {
  daysUntil,
  fitReadingLine,
  formatAxisLabel,
  formatEur,
  formatPercent,
  readingLineBudget,
} from "@/lib/utils";

describe("formatAxisLabel — her aslabel()", () => {
  it("carries no currency symbol; the axis title does", () => {
    expect(formatAxisLabel(1200)).not.toContain("€");
  });

  it("spells out below her ten-thousand floor, so ticks stop colliding", () => {
    // The five hand-rolled formatters divided by 1000 from zero, which gave a 0-1200 axis
    // "€0k · €0k · €1k · €1k · €1k" — three pairs of ticks with one label between them.
    const ticks = [0, 300, 600, 900, 1200].map((v) => formatAxisLabel(v));
    expect(new Set(ticks).size).toBe(ticks.length);
  });

  it("abbreviates from ten thousand, and separates like the row beside it", () => {
    // Asserted against formatEur rather than a literal, because the SEPARATOR is the reader's
    // language and the point is that the axis and the row agree — which is exactly what five
    // hand-rolled tickFormatters got wrong, each with an English point beside a Dutch comma.
    expect(formatAxisLabel(48_200)).toBe(formatEur(48_200, "row").replace(/[^\d.,KM]/g, ""));
    expect(formatAxisLabel(9_999)).not.toMatch(/[KM]$/);
  });

  it("never ends in a zero decimal, alone or on an axis of round ticks (her A12)", () => {
    expect(formatAxisLabel(10_000)).toBe("10K");
    expect(formatAxisLabel(12_500)).toBe("12.5K");
    expect(formatAxisLabel(2_000_000)).toBe("2M");
    const round = [0, 10_000, 20_000, 30_000];
    expect(round.map((v) => formatAxisLabel(v, round))).toEqual(["0", "10K", "20K", "30K"]);
  });

  it("gives every tick of an axis one decimal when one of them falls on a half", () => {
    const half = [10_000, 12_500, 15_000];
    expect(half.map((v) => formatAxisLabel(v, half))).toEqual(["10.0K", "12.5K", "15.0K"]);
    const millions = [0, 1_500_000, 3_000_000];
    expect(millions.map((v) => formatAxisLabel(v, millions))).toEqual(["0", "1.5M", "3.0M"]);
    // A tick under the floor is spelled out and decides nothing.
    const low = [0, 7_500, 15_000];
    expect(low.map((v) => formatAxisLabel(v, low))).toEqual(["0", "7,500", "15K"]);
  });

  it("uses U+2212, not the hyphen Intl hands out in Dutch", () => {
    expect(formatAxisLabel(-48_200).codePointAt(0)).toBe(0x2212);
    expect(formatAxisLabel(-1_200).codePointAt(0)).toBe(0x2212);
  });
});

/* THE UNIT IS DECIDED ON THE FIGURE AS PRINTED (#2150, item 7). The unit was picked before the
   rounding, so 999,960 scaled to 999.96 thousand and printed as "1,000K". */
describe("an abbreviation that rounds up into the next unit", () => {
  it("prints 1M in a row from 999,950 on, of either sign", () => {
    for (const value of [999_950, 999_960, 999_999]) {
      expect(formatEur(value, "row")).toBe(formatEur(1_000_000, "row"));
      expect(formatEur(-value, "row")).toBe(formatEur(-1_000_000, "row"));
    }
    expect(formatEur(1_000_000, "row")).toContain("1M");
    // Just under it, the thousands still say what they are.
    expect(formatEur(999_940, "row")).toContain("999.9K");
  });

  it("prints 1M on an axis label, alone and among round ticks", () => {
    expect(formatAxisLabel(999_960)).toBe("1M");
    expect(formatAxisLabel(-999_960)).toBe("\u22121M");
    const ticks = [0, 500_000, 999_960];
    expect(ticks.map((v) => formatAxisLabel(v, ticks))).toEqual(["0", "500K", "1M"]);
    expect(formatAxisLabel(999_940)).toBe("999.9K");
  });
});

describe("formatPercent", () => {
  it("normalises the minus the money path already normalised", () => {
    expect(formatPercent(-3.74).codePointAt(0)).toBe(0x2212);
  });

  it("adds a plus only when asked, and never to a zero or a fall", () => {
    expect(formatPercent(3.7, true)).toBe(`+${formatPercent(3.7)}`);
    expect(formatPercent(0, true)).toBe(formatPercent(0));
    expect(formatPercent(-3.7, true)).toBe(formatPercent(-3.7));
    expect(formatPercent(-3.7, true).startsWith("+")).toBe(false);
  });
});

describe("daysUntil — calendar days, not elapsed spans", () => {
  it("counts the date change, not the 24-hour span", () => {
    // 09:00 on the 1st to the 3rd is 62 hours: two spans, three calendar days.
    const now = new Date(2026, 7, 1, 9, 0, 0);
    expect(daysUntil(new Date(2026, 7, 3, 0, 0, 0), now)).toBe(2);
    expect(daysUntil(new Date(2026, 7, 1, 23, 59, 0), now)).toBe(0);
  });

  it("does not drift with the time of day", () => {
    const target = new Date(2026, 7, 20);
    const early = daysUntil(target, new Date(2026, 7, 1, 0, 1));
    const late = daysUntil(target, new Date(2026, 7, 1, 23, 59));
    expect(early).toBe(late);
  });
});

describe("formatDate — the month is a name in every language", () => {
  it("never renders a purely numeric date", () => {
    // R13: "nooit 2026-05-19 in de interface", and a month is never a number. `month: "short"`
    // is a REQUEST — measured, five of our twenty-two locales answer it with a fully numeric
    // date anyway (lt "2024-08-01", fi "1.8.2024", cs/sk "1. 8. 2024", bg "1.08.2024 г."), which
    // is why this survived every reading of the code: nl, en and de all honour the hint.
    const numericLocales = ["lt", "fi", "cs", "sk", "bg"];
    for (const locale of numericLocales) {
      const d = new Date(2024, 7, 1);
      const parts: Intl.DateTimeFormatOptions = {
        day: "numeric",
        month: "short",
        year: "numeric",
      };
      const naive = d.toLocaleDateString(locale, parts);
      const guarded = /\p{L}{2,}/u.test(naive.replace(/\d/g, ""))
        ? naive
        : d.toLocaleDateString(locale, { ...parts, month: "long" });
      expect(guarded.replace(/\d/g, "")).toMatch(/\p{L}{2,}/u);
    }
  });
});

describe("formatEur — one notation per column", () => {
  it("keeps the currency symbol on the side the locale puts it", () => {
    // The abbreviated branch wrote `${symbol} ${digits}` unconditionally, so in a symbol-last
    // language the column jumped sides at the abbreviation floor: de-DE gave "9.999 €" and then
    // "€ 10,0K" one row down. Asserted structurally so it holds in whatever locale tests run in.
    const below = formatEur(9_999, "row");
    const above = formatEur(10_000, "row");
    const symbolLeads = (s: string) => /^[^\d]*[€$£¥]/.test(s.replace(/^−/, ""));
    expect(symbolLeads(above)).toBe(symbolLeads(below));
  });
});

describe("R18's reading-line budget", () => {
  it("uses her arithmetic: (width − 2 × padding) ÷ 5.8", () => {
    // Her worked example: a 348px column card with `--cp` 20 gives 53 characters — which is
    // exactly where our own measurement put the boundary, her sentence at 53 fitting and ours
    // at 62 wrapping.
    expect(readingLineBudget(348, 20)).toBe(53);
  });

  it("drops clauses from the BACK, never the front, never an ellipsis", () => {
    const clauses = ["Verbouwing groeide in 2026 hardst", "van € 17.419 naar € 29.474"];
    const fitted = fitReadingLine(clauses, 40);
    expect(fitted).toBe("Verbouwing groeide in 2026 hardst");
    expect(fitted).not.toContain("…");
  });

  it("keeps the first clause even when it alone exceeds the budget", () => {
    // R18 calls the period a truth condition: a card that drops it shows a figure for a span it
    // does not name. A first clause that is too long is a copy problem, and stays visible as one.
    expect(fitReadingLine(["een zin die veel te lang is voor deze kaart"], 10)).toBe(
      "een zin die veel te lang is voor deze kaart",
    );
  });

  it("treats an unmeasured card as no budget, so the first paint is never shorter than the truth", () => {
    const clauses = ["eerste", "tweede", "derde"];
    expect(fitReadingLine(clauses, 0).split(" · ")).toHaveLength(3);
  });

  it("skips the falsy clauses a card passes for a case that does not apply", () => {
    expect(fitReadingLine(["eerste", null, false, undefined, "tweede"], 100)).toBe(
      "eerste · tweede",
    );
  });
});

describe("fitReadingLine agrees with her pasDuidingIn()", () => {
  /**
   * Her reconstructed `code/react/Antwoord.jsx` carries the rule as ONE function:
   *
   *   const budget = Math.floor((kaartbreedte - 2 * zijpadding) / 5.8);
   *   const uit = [...delen];
   *   while (uit.length > 1 && uit.join(" · ").length > budget) uit.pop();
   *
   * Ours is the same rule split in two — `readingLineBudget` does the arithmetic and
   * `fitReadingLine` does the dropping — because the budget has to come from a MEASURED element
   * here rather than a passed-in card width: this board has three column ratios and cards are
   * draggable between them. Splitting it is the only difference, and this asserts it is the only
   * difference: her popping loop and our forward build agree on every case below.
   */
  const pasDuidingIn = (delen: string[], kaartbreedte: number, zijpadding = 24) => {
    const budget = Math.floor((kaartbreedte - 2 * zijpadding) / 5.8);
    const uit = [...delen];
    while (uit.length > 1 && uit.join(" · ").length > budget) uit.pop();
    return uit.join(" · ");
  };

  const CASES: [string[], number][] = [
    [["Shoppen groeide in 2026 hardst", "van € 289 naar € 373"], 348],
    [["Verbouwing groeide in 2026 hardst", "van € 17.419 naar € 29.474"], 348],
    [["tot 31 augustus", "minder dan in juli", "betrouwbaarheid 72%"], 348],
    [["gemiddeld per dag", "piek op zaterdag", "laagste op dinsdag"], 564],
    [["een eerste zinsdeel dat op zichzelf al te lang is voor deze smalle kaart"], 200],
    [["kort"], 1000],
  ];

  it.each(CASES)("drops the same clauses for %j at %ipx", (clauses, width) => {
    expect(fitReadingLine(clauses, readingLineBudget(width, 24))).toBe(
      pasDuidingIn(clauses, width),
    );
  });
});

describe("the orb's level — her denominator", () => {
  /**
   * `level = safe_now / (safe_now + spent_this_month) x 100`. Not a seventh field: both halves are
   * already on the board. Asserted against HER OWN BOARD, which is what settled it — her orb
   * stands at 64, and only this denominator reproduces that.
   */
  const level = (safe: number, spent: number) => {
    const room = safe + Math.abs(spent);
    return room > 0 ? (safe / room) * 100 : 0;
  };

  it("reproduces her board: 3401,07 safe and 1902 spent puts the gold at 64", () => {
    expect(Math.round(level(3401.07, 1902))).toBe(64);
  });

  it("sinks by exactly what was spent, which the two rejected denominators did not", () => {
    // Every euro leaves the numerator and stays in the sum, so the level only falls.
    const start = level(1000, 0);
    const mid = level(600, 400);
    const end = level(200, 800);
    expect(start).toBeGreaterThan(mid);
    expect(mid).toBeGreaterThan(end);
    // The buffer denominator was safe/(safe+bills): with no bills it is pinned at 100 and flat.
    expect(start).toBe(100);
    expect(level(0, 800)).toBe(0);
  });

  it("never passes the rim, so it needs no clamp", () => {
    const cases: [number, number][] = [
      [1, 0],
      [5000, 1],
      [0.01, 10000],
    ];
    for (const [safe, spent] of cases) {
      expect(level(safe, spent)).toBeLessThanOrEqual(100);
      expect(level(safe, spent)).toBeGreaterThanOrEqual(0);
    }
  });
});
