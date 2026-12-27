/**
 * The phone dashboard follows the period it shows (#1718).
 *
 * THE DEFECTS, four of them on one screen:
 *
 *   - For a period that ended before today the hero put the net worth at the period's END beside
 *     Savings and Investments of TODAY: `accounts_balance_savings` and the holdings' value carry no
 *     date, and no field on the summary carries them for a past day.
 *   - The Cash flow tile read "net this month" under every period.
 *   - The change in net worth read "vs. last month" under every period, and never read
 *     `net_worth_delta_since`, the date the server says the change runs from.
 *   - The Savings rate waited for TODAY's month to be seen from its 1st (#1538), whatever the
 *     period: a past month the ledger did not see whole got a rate, from part of a month.
 *
 * The rule for each now: a past period drops the two tiles of today, as the desktop drops its
 * legs; the tile and the change say "this month" / "last month" only for the running month, and
 * otherwise name the period or the date the change runs from (`kpi.deltaSince`, the desktop's
 * words); the rate waits for the month the PERIOD ends in to be seen from its 1st — for every
 * period that ends today that is today's month, as before. Each case has its running-month or
 * observed twin, so a screen that simply dropped everything cannot pass.
 */
import { fireEvent, renderWithI18n as render, screen } from "@/test/render";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { ReactNode } from "react";

import en from "@/lib/i18n/messages/en.json";
import { NOT_MEASURED, formatDate } from "@/lib/utils";

const state = {
  summary: undefined as unknown,
  firstWhole: null as string | null,
};

vi.mock("framer-motion", async () => {
  const React = await import("react");
  const motion = new Proxy(
    {},
    {
      get: (_t, key) => {
        const tag = typeof key === "string" ? key : "div";
        const Comp = React.forwardRef(
          ({ children, ...props }: { children?: ReactNode; [k: string]: unknown }, ref) =>
            React.createElement(tag, { ...props, ref }, children),
        );
        Comp.displayName = `motion.${tag}`;
        return Comp;
      },
    },
  );
  return { AnimatePresence: ({ children }: { children: ReactNode }) => <>{children}</>, motion };
});

vi.mock("@/lib/auth/context", () => ({ useAuth: () => ({ status: "authenticated" }) }));

vi.mock("next/navigation", () => ({
  usePathname: () => "/",
  useRouter: () => ({ push: vi.fn(), replace: vi.fn() }),
  useSearchParams: () => new URLSearchParams(""),
}));

vi.mock("@/hooks/use-api", async (importOriginal) => {
  const stub = () => ({
    data: undefined,
    isLoading: false,
    isFetching: false,
    isError: false,
    mutate: vi.fn(),
    refetch: vi.fn(),
  });
  const actual = (await importOriginal()) as Record<string, unknown>;
  return {
    ...Object.fromEntries(Object.keys(actual).map((name) => [name, vi.fn(stub)])),
    useCategoryName: () => (_id: string, fallback: string) => fallback,
    useDashboardSummary: () => ({ data: state.summary, isLoading: false, isError: false }),
    useFirstWholeMonth: () => ({
      data: { cashflow: state.firstWhole, spend: state.firstWhole },
      isLoading: false,
      isError: false,
    }),
    useAccounts: () => ({
      data: [{ id: "acc1", is_active: true, manual_account_kind: null, currency: "EUR" }],
      isLoading: false,
      isError: false,
    }),
    useInvestments: () => ({
      data: [
        {
          id: "inv1",
          name: "Fund",
          kind: "etf",
          is_active: true,
          current_value: 3000,
          currency: "EUR",
        },
      ],
      isLoading: false,
      isError: false,
    }),
  };
});

import { MobileDashboard } from "./mobile-dashboard";

/** A summary as the server sends it for a period whose change runs from `since`. */
function summary(since: string) {
  return {
    net_worth: 10000,
    net_worth_delta_month: 500,
    net_worth_delta_pct: 5.26,
    net_worth_delta_since: since,
    accounts_balance_savings: 4000,
    total_income_month: 2000,
    total_expenses_month: 1500,
    cashflow_month: 500,
  };
}

/** Pick a preset from the period sheet. */
function pick(preset: string): void {
  fireEvent.click(screen.getByRole("button", { name: "October 2026" }));
  fireEvent.click(screen.getByRole("button", { name: preset }));
}

/** The hero card, opened on its Net worth half. */
function wealthHero(): HTMLElement {
  fireEvent.click(screen.getAllByText(en.mobile.heroWealth)[0]!);
  const hero = screen.getAllByText(en.mobile.heroWealth)[0]!.closest<HTMLElement>(".p-\\[18px\\]");
  if (!hero) throw new Error("the hero card has no frame");
  return hero;
}

/** The labels of the hero's tiles. */
const heroTiles = (hero: HTMLElement) =>
  Array.from(hero.querySelectorAll(".bg-bg-tint")).map((t) => t.firstElementChild?.textContent);

/** The line under a stat tile's figure. */
function statSub(label: string): string {
  const card = screen.getByText(label).parentElement;
  return card?.querySelector(".capitalize")?.textContent ?? "";
}

const savingsRate = () =>
  screen.getByText(en.mobile.statSavingsRate).nextElementSibling?.textContent;

beforeEach(() => {
  vi.useFakeTimers({ toFake: ["Date"] });
  vi.setSystemTime(new Date(2026, 9, 15, 12));
  state.summary = summary("2026-09-30");
  state.firstWhole = "2026-01-01";
});

afterEach(() => {
  vi.useRealTimers();
});

describe("a period in the past on the phone (#1718)", () => {
  it("puts no figure of today beside the net worth at the period's end", () => {
    state.summary = summary("2026-08-31");
    render(<MobileDashboard />);
    pick(en.mobile.period.last_month);
    const hero = wealthHero();

    expect(hero.textContent, "the net worth at the end of September").toContain("10,000");
    expect(heroTiles(hero)).toEqual([]);
  });

  it("names the period and the date the change runs from, never this or last month", () => {
    state.summary = summary("2026-08-31");
    render(<MobileDashboard />);
    pick(en.mobile.period.last_month);

    expect(statSub(en.mobile.statCashflow)).toBe("September 2026");
    const hero = wealthHero();
    expect(hero.textContent).not.toContain(en.kpi.vsLastMonth);
    expect(hero.textContent).toContain(`since ${formatDate("2026-08-31")}`);
    expect(document.body.textContent).not.toContain(en.mobile.netThisMonth);
  });

  it("names the date for a period that runs to today but is not a month", () => {
    state.summary = summary("2025-12-31");
    render(<MobileDashboard />);
    pick(en.mobile.period.ytd);

    expect(statSub(en.mobile.statCashflow)).toBe(en.mobile.period.ytd);
    const hero = wealthHero();
    expect(hero.textContent).not.toContain(en.kpi.vsLastMonth);
    expect(hero.textContent).toContain(`since ${formatDate("2025-12-31")}`);
    // It runs to today, so today's two tiles stand beside it.
    expect(heroTiles(hero)).toEqual([en.mobile.heroSavings, en.mobile.heroInvestments]);
  });

  it("reads the date the server gives, not the day before the period", () => {
    // A gap in the readings: the last stand before September is 20 August, so the change runs
    // from there. The day before the period would print a date the change does not start on.
    state.summary = summary("2026-08-20");
    render(<MobileDashboard />);
    pick(en.mobile.period.last_month);

    const hero = wealthHero();
    expect(hero.textContent).toContain(`since ${formatDate("2026-08-20")}`);
    expect(hero.textContent).not.toContain(`since ${formatDate("2026-08-31")}`);
  });

  it("keeps this month's words and today's tiles for the running month", () => {
    // The twin of the cases above: nothing changes for the period the words are true of.
    render(<MobileDashboard />);

    expect(statSub(en.mobile.statCashflow)).toBe(en.mobile.netThisMonth);
    const hero = wealthHero();
    expect(hero.textContent).toContain(en.kpi.vsLastMonth);
    expect(heroTiles(hero)).toEqual([en.mobile.heroSavings, en.mobile.heroInvestments]);
  });

  it("names the date within the running month too when the stand it runs from is older", () => {
    // The desktop's rule (`deltaBaselineIsOlder`): "vs. last month" only when the change really
    // runs from the day before the month.
    state.summary = summary("2026-09-20");
    render(<MobileDashboard />);

    const hero = wealthHero();
    expect(hero.textContent).not.toContain(en.kpi.vsLastMonth);
    expect(hero.textContent).toContain(`since ${formatDate("2026-09-20")}`);
  });

  it("gives a past month the ledger did not see from its 1st no savings rate", () => {
    // The ledger began on 15 September: October is its first whole month, September is not.
    state.firstWhole = "2026-10-01";
    render(<MobileDashboard />);
    pick(en.mobile.period.last_month);

    expect(savingsRate()).toBe(NOT_MEASURED);
  });

  it("gives a past month the ledger saw whole its savings rate", () => {
    state.firstWhole = "2026-09-01";
    render(<MobileDashboard />);
    pick(en.mobile.period.last_month);

    expect(savingsRate()).toBe("25%");
  });

  it.each([en.mobile.period.ytd, en.mobile.period.last_3m, en.mobile.period.last_12m])(
    "keeps the savings rate for %s on a ledger younger than the period",
    (preset) => {
      // The ledger began in August: September is its first whole month, and every one of these
      // periods reaches back before it. Each ends in a month the ledger saw from its 1st and had
      // a rate before #1718; waiting for the period's FIRST month took it from every multi-month
      // preset for as long as the ledger is younger than the window.
      state.firstWhole = "2026-09-01";
      render(<MobileDashboard />);
      pick(preset);

      expect(savingsRate()).toBe("25%");
    },
  );

  it("gives Year to date no savings rate while the ledger has seen no month from its 1st", () => {
    // The twin of the case above, and #1538's own: the ledger began on 3 October, so November is
    // the first month it will see whole and the period ends in a month it saw only part of.
    state.firstWhole = "2026-11-01";
    render(<MobileDashboard />);
    pick(en.mobile.period.ytd);

    expect(savingsRate()).toBe(NOT_MEASURED);
  });
});
