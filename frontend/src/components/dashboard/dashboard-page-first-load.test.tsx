/**
 * WHAT THE DASHBOARD ASKS FOR ON ITS FIRST LOAD (#1526).
 *
 * Measured on production on 25 September 2026: 39 requests, and some were for things nobody could
 * see. The Set budgets panel sat closed under the Budgets card and still asked for the three closed
 * months behind its suggestions, the most expensive request of the whole dashboard at 280–912 ms.
 * The scenario list went out behind a sandbox that is switched off, a page of ONE transaction only
 * to learn whether there are any, and the duplicate pairs for a badge on a card nobody had
 * scrolled to.
 *
 * The page is rendered with the cards that asked, and every request is recorded where it leaves
 * the app: `fetch`. None is ever answered, so each card stays in the state it has on a real first
 * paint, and what is counted is what the first load ASKS. The other cards are drawn as nothing.
 * Since #1977 the panel asks the server for the board's suggestions instead of the three months.
 *
 * Each absence has a twin that shows the request still goes out once its reason is on screen. An
 * absence on its own would also pass for a card that had stopped asking altogether.
 */
import type { ReactNode } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { renderWithI18n as render, waitFor } from "@/test/render";

const nav = vi.hoisted(() => ({
  params: new URLSearchParams(""),
  router: { replace: vi.fn(), push: vi.fn() },
}));

vi.mock("next/navigation", () => ({
  usePathname: () => "/",
  useRouter: () => nav.router,
  useSearchParams: () => nav.params,
}));

vi.mock("framer-motion", async () => {
  const React = await import("react");
  // One component per tag, kept, and the ref passed on: a panel holds its own for the focus trap.
  const made = new Map<string, unknown>();
  const motion = new Proxy(
    {},
    {
      get: (_target, key) => {
        const tag = typeof key === "string" ? key : "div";
        if (!made.has(tag)) {
          const Comp = React.forwardRef(
            ({ children, ...props }: { children?: ReactNode; [key: string]: unknown }, ref) =>
              React.createElement(tag, { ...props, ref }, children),
          );
          Comp.displayName = `motion.${tag}`;
          made.set(tag, Comp);
        }
        return made.get(tag);
      },
    },
  );
  return { AnimatePresence: ({ children }: { children: ReactNode }) => <>{children}</>, motion };
});

// The cards this is not about are drawn as nothing. The Budgets card (with its Set budgets panel)
// and the transactions card are real: they are the ones that asked.
vi.mock("./questions-pill", () => ({ QuestionsPill: () => null }));
vi.mock("./kpi-hero", () => ({ KpiHero: () => null }));
vi.mock("./assistant-orb", () => ({ AssistantOrb: () => null }));
vi.mock("./safe-to-spend-card", () => ({ SafeToSpendCard: () => null }));
vi.mock("./cashflow-waterfall", () => ({ CashflowWaterfall: () => null }));
vi.mock("./spend-pulse", () => ({ SpendPulse: () => null }));
vi.mock("./income-sources", () => ({ IncomeSources: () => null }));
vi.mock("./forecast-card", () => ({ ForecastCard: () => null }));
vi.mock("./currency-exposure-card", () => ({ CurrencyExposureCard: () => null }));
vi.mock("./income-expense-trend", () => ({ IncomeExpenseTrend: () => null }));
vi.mock("./subscriptions-card", () => ({ SubscriptionsCard: () => null }));
vi.mock("./savings-goals-card", () => ({ SavingsGoalsCard: () => null }));
vi.mock("./category-trend-card", () => ({ CategoryTrendCard: () => null }));
vi.mock("./investments-widget", () => ({ InvestmentsWidget: () => null }));
vi.mock("./insights-pills", () => ({ InsightsPills: () => null, BoxNotices: () => null }));
vi.mock("./onboarding-card", () => ({ OnboardingCard: () => null }));
vi.mock("./accounts-panel", () => ({ AccountsPanel: () => null }));

import { DashboardPage } from "./dashboard-page";
import { forgetCardsNear } from "./defer-until-near";

/** Every request the page sent, as the address it went to. */
const sent: URL[] = [];

function sentTo(path: string): string[] {
  return sent.filter((url) => url.pathname === `/api/v1${path}`).map(String);
}

function sentForOneRow(): string[] {
  return sent.filter((url) => url.searchParams.get("page_size") === "1").map(String);
}

/** The hidden rows, which the transactions card counts for its way into Hidden (#2054). */
function sentForHiddenRows(): URL[] {
  return sent.filter((url) => url.searchParams.get("merged_only") === "true");
}

/** What the Set budgets panel asks for: the board's suggestion per category (#1977). */
function sentForSuggestions(): string[] {
  return sentTo("/budgets/plan-suggestions");
}

/** An observer that never reports its element: a card below the fold, and nobody scrolls. */
class NeverInView {
  observe = vi.fn();
  unobserve = vi.fn();
  disconnect = vi.fn();
}

/** The cards below the fold come near (their placeholders report in view, #2696), and nothing on
 *  them is ever in view itself: what a card asks only once it is seen stays unasked. */
class CardsNearNothingSeen {
  constructor(private cb: IntersectionObserverCallback) {}
  observe = (el: Element) => {
    if (el.hasAttribute("data-deferred-card")) {
      this.cb(
        [{ isIntersecting: true, target: el } as IntersectionObserverEntry],
        this as unknown as IntersectionObserver,
      );
    }
  };
  unobserve = vi.fn();
  disconnect = vi.fn();
}

// The setup's observer, which reports every element in view at once; put back after each case.
const inViewAtOnce = window.IntersectionObserver;

function setObserver(value: unknown) {
  Object.defineProperty(window, "IntersectionObserver", {
    writable: true,
    configurable: true,
    value,
  });
}

beforeEach(() => forgetCardsNear());

beforeEach(() => {
  sent.length = 0;
  nav.params = new URLSearchParams("");
  vi.stubGlobal(
    "fetch",
    vi.fn((input: RequestInfo | URL) => {
      sent.push(new URL(String(input), window.location.origin));
      return new Promise<Response>(() => {});
    }),
  );
});

afterEach(() => {
  vi.unstubAllGlobals();
  setObserver(inViewAtOnce);
});

describe("the dashboard's first load (#1526)", () => {
  it("asks for nothing that is not on screen", async () => {
    setObserver(CardsNearNothingSeen);
    render(<DashboardPage />);

    // The cards this is about are there, and asked for what they DO show.
    await waitFor(() => {
      expect(sentTo("/transactions")).not.toEqual([]);
      expect(sentTo("/budgets/envelopes")).not.toEqual([]);
    });

    // The scenario list: the feature left the app (#1392), and nothing may ask for it.
    expect(sentTo("/scenarios")).toEqual([]);
    // A page of one transaction, to learn whether there are any.
    expect(sentForOneRow()).toEqual([]);
    // The Set budgets panel's suggestions, behind a panel that is closed.
    expect(sentForSuggestions()).toEqual([]);
    // The duplicate pairs, for a badge on a card nobody has scrolled to.
    expect(sentTo("/transactions/duplicate-suspects")).toEqual([]);
    // The hidden rows, counted for a button on that same card (#2054).
    expect(sentForHiddenRows().map(String)).toEqual([]);
    // The task list, for an import dialog that is shut (#2673); its twin, the list read once the
    // dialog opens, is in `import-transactions-dialog.test.tsx`.
    expect(sentTo("/tasks")).toEqual([]);
    // The saved filters, written back on every mount (#2673): a load writes nothing.
    expect(sentTo("/preferences/txn.presets")).toEqual([]);
  });

  it("asks nothing for the cards below the fold until they come near (#2696)", async () => {
    setObserver(NeverInView);
    render(<DashboardPage />);
    // The screen is there, and asked for what it shows.
    await waitFor(() => expect(sentTo("/transactions/date-range")).not.toEqual([]));
    await new Promise((r) => setTimeout(r, 20));
    expect(sentTo("/transactions")).toEqual([]);
    expect(sentTo("/budgets/envelopes")).toEqual([]);
  });

  it("asks the foot's three figures in one request (#2696)", async () => {
    render(<DashboardPage />);
    await waitFor(() => expect(sentTo("/transactions/summary")).not.toEqual([]));
    await new Promise((r) => setTimeout(r, 20));
    const asked = sent.filter((url) => url.pathname === "/api/v1/transactions/summary");
    expect(asked).toHaveLength(1);
    expect(asked[0]!.searchParams.get("sides")).toBe("true");
    expect(asked[0]!.searchParams.get("direction")).toBeNull();
  });

  it("asks for the duplicate pairs once the transactions card is in view", async () => {
    render(<DashboardPage />);
    await waitFor(() => expect(sentTo("/transactions/duplicate-suspects")).toHaveLength(1));
  });

  it("counts the hidden rows once the transactions card is in view, with one row of them (#2054)", async () => {
    render(<DashboardPage />);
    await waitFor(() => expect(sentForHiddenRows()).toHaveLength(1));
    expect(sentForHiddenRows()[0]!.searchParams.get("page_size")).toBe("1");
  });

  it("asks for the board's suggestions once the Set budgets panel opens", async () => {
    // The board's reference line opens the panel from the address: `/?plan=budgets`.
    nav.params = new URLSearchParams("plan=budgets");
    render(<DashboardPage />);
    await waitFor(() => expect(sentForSuggestions()).toHaveLength(1));
  });
});
