import { describe, expect, it } from "vitest";
import {
  deltaBaselineIsOlder,
  monthPaceFromHistory,
  netWorthLegsFromTrace,
  netWorthSpan,
  volatileShareOfOwned,
} from "./net-worth-breakdown";
import type { SpanFlow, SpanPoint } from "./net-worth-breakdown";
import type { FigureTrace } from "@/lib/types";

/**
 * The card's sub-lines must reconcile with its own headline.
 *
 * The two-line assets/liabilities split showed two of the five trace components and
 * silently dropped the other three, so the sub-lines did not add up to the number
 * above them. The three-line split (handoff v3.2) exists to fix that, and "every
 * component lands in exactly one line" is the property that makes it true — not a
 * comment, an assertion.
 */
const trace = (steps: Record<string, number | null>): FigureTrace =>
  ({
    steps: Object.entries(steps).map(([op, result]) => ({ op, result })),
  }) as unknown as FigureTrace;

const FULL = {
  sum_accounts: 20_200,
  sum_investments: 1_500,
  sum_crypto: 300,
  sum_manual_assets: 6_000,
  subtract_manual_liabilities: -1_800,
};

describe("netWorthLegsFromTrace", () => {
  it("splits the five components into three lines that sum to the total", () => {
    const legs = netWorthLegsFromTrace(trace(FULL))!;
    expect(legs.accounts).toBe(20_200);
    expect(legs.investments).toBe(1_800); // investments + crypto
    expect(legs.ownedMinusOwed).toBe(4_200); // manual assets − liabilities owed
    expect(legs.accounts! + legs.investments! + legs.ownedMinusOwed!).toBe(legs.total);
  });

  it("reconciles with the net-worth figure the trace itself reports", () => {
    // The trace's own invariant: its component steps sum to its result. If the three
    // legs also sum to that, the card's sub-lines and headline cannot disagree.
    const traceResult = Object.values(FULL).reduce((a, b) => a + b, 0);
    expect(netWorthLegsFromTrace(trace(FULL))!.total).toBe(traceResult);
  });

  it("keeps liabilities SIGNED in the third line — it is a net figure, not an amount owed", () => {
    const legs = netWorthLegsFromTrace(
      trace({ ...FULL, sum_manual_assets: 1_000, subtract_manual_liabilities: -4_000 }),
    )!;
    // Owing more than you own makes the line negative rather than flipping to +3000.
    expect(legs.ownedMinusOwed).toBe(-3_000);
  });

  it("treats a missing component as zero rather than dropping the line", () => {
    const legs = netWorthLegsFromTrace(trace({ sum_accounts: 500 }))!;
    expect(legs).toMatchObject({ accounts: 500, investments: 0, ownedMinusOwed: 0, total: 500 });
  });

  /**
   * ZERO IS A MEASUREMENT, EMPTY IS AN ABSENCE — and this leg is where the two are routinely
   * confused. "± Assets − liabilities: € 0" is what a reader who owns a house and a mortgage
   * sees before recording either, and it is indistinguishable from assets that exactly cancel
   * debts. The door on the KPI card hangs on the COUNT the trace already carries, so the two
   * cases must come apart here, in the derivation the card reads.
   */
  it("tells nothing-recorded apart from assets-that-cancel-debts, via the trace's own counts", () => {
    const withCounts = (steps: Record<string, { result: number; count: number }>): FigureTrace =>
      ({
        steps: Object.entries(steps).map(([op, v]) => ({ op, ...v })),
      }) as unknown as FigureTrace;

    // A house and a mortgage that cancel exactly: value 0, but two rows recorded.
    const cancelling = netWorthLegsFromTrace(
      withCounts({
        sum_accounts: { result: 500, count: 1 },
        sum_manual_assets: { result: 250_000, count: 1 },
        subtract_manual_liabilities: { result: -250_000, count: 1 },
      }),
    )!;
    expect(cancelling.ownedMinusOwed).toBe(0);
    expect(cancelling.ownedMinusOwedRecorded).toBe(2);

    // Nothing recorded: the same € 0, and the count says it was never measured.
    const empty = netWorthLegsFromTrace(
      withCounts({
        sum_accounts: { result: 500, count: 1 },
        sum_manual_assets: { result: 0, count: 0 },
        subtract_manual_liabilities: { result: 0, count: 0 },
      }),
    )!;
    expect(empty.ownedMinusOwed).toBe(0);
    expect(empty.ownedMinusOwedRecorded).toBe(0);
  });

  it("makes a withheld component's line, and the total, unknown rather than € 0 (#1349)", () => {
    /* A component in a currency with no rate comes back with `result: null`. The other lines are
       still measured; the one it belongs to, and the total all three add up to, are not. */
    const legs = netWorthLegsFromTrace(trace({ ...FULL, sum_crypto: null }))!;
    expect(legs.accounts).toBe(20_200);
    expect(legs.investments).toBeNull();
    expect(legs.ownedMinusOwed).toBe(4_200);
    expect(legs.total).toBeNull();
    const owed = netWorthLegsFromTrace(trace({ ...FULL, subtract_manual_liabilities: null }))!;
    expect(owed.ownedMinusOwed).toBeNull();
    expect(owed.accounts).toBe(20_200);
  });

  it("gives every line the dash, not € 0, when the server withheld the whole figure (#1458)", () => {
    /* `withheld_for_fx` sends `result: null` and one refusal step, and no components at all. On a
       measured trace a missing step is a component that does not exist; here it is one nobody
       measured, so the three lines, their total and the count of recorded rows are all unknown. */
    const withheld = {
      result: null,
      steps: [{ op: "fx_rate_missing", result: null, count: 0 }],
    } as unknown as FigureTrace;
    expect(netWorthLegsFromTrace(withheld)).toEqual({
      accounts: null,
      investments: null,
      ownedMinusOwed: null,
      total: null,
      ownedMinusOwedRecorded: null,
      owned: null,
    });
  });

  it("returns null without a trace, so the caller renders nothing rather than zeroes", () => {
    expect(netWorthLegsFromTrace(null)).toBeNull();
    expect(netWorthLegsFromTrace(undefined)).toBeNull();
  });
});

/**
 * INV-5 (#2825): the sentence under the legs is a share of what is OWNED, not of net worth. A
 * debt shrinks net worth and leaves the investments as they are, so "of net worth" read 300% for
 * a household with a mortgage, and nothing at all once the debts outweighed what it owned.
 */
describe("volatileShareOfOwned", () => {
  /** A trace whose `sum_accounts` step says what the accounts that hold money hold. */
  const withHeld = (
    steps: Record<string, number | null>,
    accountsHeld: number | null,
  ): FigureTrace =>
    ({
      steps: Object.entries(steps).map(([op, result]) => ({
        op,
        result,
        detail:
          op === "sum_accounts" && accountsHeld != null ? { held: accountsHeld.toFixed(2) } : null,
      })),
    }) as unknown as FigureTrace;
  const share = (steps: Record<string, number | null>, accountsHeld: number | null) =>
    volatileShareOfOwned(netWorthLegsFromTrace(withHeld(steps, accountsHeld)));

  it("without a debt, is the share of net worth, which is all that is owned", () => {
    // 1,500 + 300 of 20,200 + 1,800 + 6,000 = 28,000.
    expect(share({ ...FULL, subtract_manual_liabilities: 0 }, 20_200)).toBeCloseTo(
      (1_800 / 28_000) * 100,
      10,
    );
  });

  it("with a debt, is taken of what is owned before it, never of net worth", () => {
    // The audit's household: 1,000 in the bank, 30,000 invested, a 21,000 mortgage. Net worth is
    // 10,000, of which the investments would be 300%; of the 31,000 owned they are 97%.
    const steps = {
      sum_accounts: 1_000,
      sum_investments: 30_000,
      subtract_manual_liabilities: -21_000,
    };
    expect(netWorthLegsFromTrace(withHeld(steps, 1_000))!.total).toBe(10_000);
    expect(share(steps, 1_000)).toBeCloseTo((30_000 / 31_000) * 100, 10);
    // The recorded possessions count as owned; the debt beside them does not lower it.
    expect(share(FULL, 20_200)).toBeCloseTo((1_800 / 28_000) * 100, 10);
  });

  it("does not let a card or a loan account owed lower what the accounts own", () => {
    // 25,000 cash and a 250,000 mortgage held as a bank loan account: the accounts leg is
    // -225,000, the accounts hold 25,000, and 30,000 of the 55,000 owned is invested.
    expect(share({ sum_accounts: -225_000, sum_investments: 30_000 }, 25_000)).toBeCloseTo(
      (30_000 / 55_000) * 100,
      10,
    );
    // 2,000 checking beside a card owing 1,500, and 1,000 invested: a third, not two thirds.
    expect(share({ sum_accounts: 500, sum_investments: 1_000 }, 2_000)).toBeCloseTo(
      (1_000 / 3_000) * 100,
      10,
    );
  });

  it("with debts larger than everything owned, still says what part of it is invested", () => {
    // Net worth is -38,000; of the 12,000 owned, 10,000 is invested.
    const steps = {
      sum_accounts: 2_000,
      sum_investments: 10_000,
      subtract_manual_liabilities: -50_000,
    };
    expect(netWorthLegsFromTrace(withHeld(steps, 2_000))!.total).toBe(-38_000);
    expect(share(steps, 2_000)).toBeCloseTo((10_000 / 12_000) * 100, 10);
  });

  it("prints no sentence without investments, without anything owned, or unmeasured", () => {
    expect(share({ sum_accounts: 5_000, subtract_manual_liabilities: -1_000 }, 5_000)).toBeNull();
    expect(share({ sum_accounts: -500, sum_investments: 0 }, 0)).toBeNull();
    expect(share({ ...FULL, sum_crypto: null }, 20_200)).toBeNull();
    expect(share({ ...FULL, sum_manual_assets: null }, 20_200)).toBeNull();
    expect(share({ ...FULL, sum_accounts: null }, null)).toBeNull();
    // A server that did not say what the accounts hold gets no sentence, not a guess.
    expect(share(FULL, null)).toBeNull();
    expect(volatileShareOfOwned(null)).toBeNull();
  });

  it("counts no accounts at all as nothing held", () => {
    expect(share({ sum_investments: 4_000 }, null)).toBe(100);
  });
});

describe("monthPaceFromHistory", () => {
  const march = "2026-03-01";
  /** Snapshots at an irregular cadence — twice in one month, none in another. */
  const history = [
    { date: "2025-11-04", balance: 100_000 },
    { date: "2025-11-28", balance: 101_000 },
    { date: "2025-12-31", balance: 103_000 },
    { date: "2026-01-31", balance: 104_000 },
    { date: "2026-02-27", balance: 108_000 },
    // Inside the shown month, and therefore not part of the yardstick it is measured against.
    { date: "2026-03-20", balance: 111_000 },
  ];

  it("means the monthly changes before the shown month, taking each month's LAST snapshot", () => {
    // Closes: Nov 101_000 · Dec 103_000 · Jan 104_000 · Feb 108_000 → changes 2_000, 1_000, 4_000.
    const pace = monthPaceFromHistory(history, march, 5_000);
    expect(pace).toEqual({ kind: "average", average: 7_000 / 3, above: true });
  });

  it("never counts the shown month itself — that is the figure being judged", () => {
    const withoutMarch = history.filter((p) => !p.date.startsWith("2026-03"));
    expect(monthPaceFromHistory(history, march, 0)).toEqual(
      monthPaceFromHistory(withoutMarch, march, 0),
    );
  });

  it("calls a month below the average below it", () => {
    const pace = monthPaceFromHistory(history, march, 100);
    expect(pace).toEqual({ kind: "average", average: 7_000 / 3, above: false });
  });

  it("names the first measured balance when fewer than three changes exist", () => {
    const short = history.slice(0, 3); // Nov (x2) + Dec → two closes, one change
    expect(monthPaceFromHistory(short, march, 5_000)).toEqual({
      kind: "first",
      balance: 101_000,
      date: "2025-11-28",
    });
  });

  it("has nothing to say without history or without a month", () => {
    expect(monthPaceFromHistory([], march, 0)).toBeNull();
    expect(monthPaceFromHistory(history, null, 0)).toBeNull();
  });

  it("judges no month whose own change was withheld, and still names the first balance (#1954)", () => {
    // The card handed `delta ?? 0`, so a withheld change was judged above or below the average.
    expect(monthPaceFromHistory(history, march, null)).toBeNull();
    expect(monthPaceFromHistory(history.slice(0, 3), march, null)).toEqual({
      kind: "first",
      balance: 101_000,
      date: "2025-11-28",
    });
  });
});

describe("deltaBaselineIsOlder", () => {
  it("is false when the baseline is exactly the day before the period", () => {
    // The normal case: "this month" is complete and true, so no date is shown.
    expect(deltaBaselineIsOlder("2026-05-31", "2026-06-01")).toBe(false);
  });

  it("is false across a month boundary of unequal length", () => {
    expect(deltaBaselineIsOlder("2026-02-28", "2026-03-01")).toBe(false);
  });

  it("is true when the baseline predates the period start", () => {
    // A first sync mid-June: the delta really spans since 12 June, not since 1 July.
    expect(deltaBaselineIsOlder("2026-06-12", "2026-07-01")).toBe(true);
  });

  it("is false when either side is missing", () => {
    expect(deltaBaselineIsOlder(null, "2026-07-01")).toBe(false);
    expect(deltaBaselineIsOlder("2026-06-12", null)).toBe(false);
  });
});

/**
 * THE DRAWER MIXED A FROZEN SERIES WITH A MUTABLE SUM AND LABELLED THE RESULT AS THE MARKET.
 *
 * `grown` is read off `NetWorthSnapshot`, which nothing ever rewrites — a missing day stays
 * missing, on purpose. `paidIn` is a sum over transactions, which a later-linked account fills in
 * two years deep. So the two terms answer for different populations, and `revalued` is their
 * remainder under a label that says "± value of possessions". Adding an account moved one input
 * and not the other, and twelve months of its flow landed in a line claiming the market did it.
 *
 * The identity still holds, which is what makes it unreadable: three figures that reconcile, one
 * of them describing an event that never happened.
 *
 * Two conditions, and they withhold different things, because the two terms are each true about
 * their own subject and only their DIFFERENCE is unanswerable.
 */
describe("netWorthSpan", () => {
  const points = (...pairs: [string, number][]): SpanPoint[] =>
    pairs.map(([date, primaryValue]) => ({ date, primaryValue }));
  const months = (...pairs: [string, number][]): SpanFlow[] =>
    pairs.map(([month, net]) => ({ month, net }));

  const WINDOW = "2025-09-01";
  const FULL = points(["2025-09-01", 10_000], ["2026-08-18", 16_000]);
  const FLOW = months(
    ["2025-09", 400],
    ["2025-10", 400],
    ["2025-11", 400],
    ["2025-12", 400],
    ["2026-01", 400],
    ["2026-02", 400],
    ["2026-03", 400],
    ["2026-04", 400],
    ["2026-05", 400],
    ["2026-06", 400],
    ["2026-07", 400],
    ["2026-08", 400],
  );

  it("splits a clean window into what was paid in and what revalued", () => {
    const span = netWorthSpan(FULL, FLOW, [], WINDOW);
    expect(span?.grown).toBe(6_000);
    expect(span?.paidIn).toBe(4_800);
    expect(span?.revalued).toBe(1_200);
    expect(span?.entry).toBeNull();
  });

  it("withholds the remainder when a leg entered inside the span", () => {
    const span = netWorthSpan(FULL, FLOW, [{ date: "2026-03-12", leg: "account" }], WINDOW);
    // Both measurements stand: the line really did move that much, and that much really did flow.
    expect(span?.grown).toBe(6_000);
    expect(span?.paidIn).toBe(4_800);
    // Their difference is a residual of two different populations, so it is not a figure.
    expect(span?.revalued).toBeNull();
    expect(span?.entry).toEqual({ date: "2026-03-12", leg: "account" });
  });

  it("ignores an entry that falls outside the drawn span", () => {
    const span = netWorthSpan(FULL, FLOW, [{ date: "2024-01-05", leg: "account" }], WINDOW);
    expect(span?.revalued).toBe(1_200);
    expect(span?.entry).toBeNull();
  });

  /**
   * THE SECOND MISMATCH, and it is the common one: on any install younger than the window, the
   * series starts LATER than the twelve months the cashflow sum covers. `grown` then spans four
   * months and `paidIn` spans twelve, under one heading that names four.
   */
  it("withholds both halves when the record starts later than the window", () => {
    const short = points(["2026-05-01", 10_000], ["2026-08-18", 11_000]);
    const span = netWorthSpan(short, FLOW, [], WINDOW);
    expect(span?.coversWindow).toBe(false);
    expect(span?.grown).toBe(1_000); // the line's own change is still measured
    expect(span?.paidIn).toBeNull(); // a twelve-month sum is not this line's inflow
    expect(span?.revalued).toBeNull();
  });

  it("keeps the existing withholding when a month or an endpoint is unmeasured", () => {
    const holed = months(...FLOW.map((m) => [m.month, m.net!] as [string, number]));
    holed[3] = { month: "2025-12", net: null };
    expect(netWorthSpan(FULL, holed, [], WINDOW)?.paidIn).toBeNull();
    expect(netWorthSpan(FULL, holed, [], WINDOW)?.revalued).toBeNull();

    const withheldEnd: SpanPoint[] = [
      { date: "2025-09-01", primaryValue: 10_000 },
      { date: "2026-08-18", primaryValue: null },
    ];
    expect(netWorthSpan(withheldEnd, FLOW, [], WINDOW)?.grown).toBeNull();
    expect(netWorthSpan(withheldEnd, FLOW, [], WINDOW)?.revalued).toBeNull();
  });
});

describe("the month yardstick leaves an arrival out (#1559)", () => {
  // Monthly closes, each + 100, except the month a house of 200,000 arrived.
  const history = [
    { date: "2026-01-31", balance: 1_000 },
    { date: "2026-02-28", balance: 1_100 },
    { date: "2026-03-31", balance: 201_200 },
    { date: "2026-04-30", balance: 201_300 },
    { date: "2026-05-31", balance: 201_400 },
  ];

  it("averages only the months nothing entered in", () => {
    const pace = monthPaceFromHistory(history, "2026-06-01", 50, [
      { date: "2026-03-10", leg: "asset" },
    ]);
    expect(pace).toEqual({ kind: "average", average: 100, above: false });
  });

  it("counts the arrival as growth without the entries, which is what it guards against", () => {
    const pace = monthPaceFromHistory(history, "2026-06-01", 50);
    expect(pace?.kind).toBe("average");
    expect(pace && pace.kind === "average" ? pace.average : null).toBeCloseTo(50_100);
  });
});
