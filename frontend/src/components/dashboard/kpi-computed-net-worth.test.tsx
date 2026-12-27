/**
 * Net worth before the first stored snapshot is calculated, and the Vermogen card says so (#1559).
 *
 * The owner set the dashboard to 2020 with a house valued in 2020 and the card printed € 0 — the
 * server answered every day before its first snapshot with the earliest snapshot, and on his
 * instance that snapshot was 0. The server now calculates the figure from bookings and dated
 * valuations and marks it (`net_worth_computed`, `net_worth_unknown_legs`). The card prints the
 * amount with a caption saying so, above the change line it keeps, with no "as of" stand-in and
 * no € 0; the figure's panel does not call it recorded.
 *
 * Her answer of 26 September 2026 settled how it looks: a middle dot before the parts not known
 * yet (1a), the calculated stretch of the resting line dotted up to the first stored snapshot
 * (1b), and a panel that says when a stored day was completed with something entered later (1c).
 * A stored day less an account hidden since is not the recorded figure either (#1743), and the
 * panel says that too.
 */
import userEvent from "@testing-library/user-event";
import type { ReactNode } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const served = vi.hoisted(() => ({
  summary: undefined as Record<string, unknown> | undefined,
  history: undefined as Record<string, unknown>[] | undefined,
}));

vi.mock("next/navigation", () => ({
  useSearchParams: () => new URLSearchParams(""),
  usePathname: () => "/",
  useRouter: () => ({ push: vi.fn(), replace: vi.fn() }),
}));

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

vi.mock("@/hooks/use-fx-ready", () => ({
  useFxReady: () => ({ rates: {}, missing: [], isPending: false }),
}));

vi.mock("@/hooks/use-api", async (importOriginal) => {
  const stub = () => ({
    data: undefined,
    isLoading: false,
    isFetching: false,
    isError: false,
    isPending: false,
    mutate: vi.fn(),
    refetch: vi.fn(),
  });
  const actual = (await importOriginal()) as Record<string, unknown>;
  return {
    ...Object.fromEntries(Object.keys(actual).map((name) => [name, vi.fn(stub)])),
    useAccounts: () => ({ data: [{ id: "acc", is_active: true }], isLoading: false }),
    useDashboardSummary: () => ({
      data: served.summary,
      isLoading: false,
      isFetching: false,
      isError: false,
      refetch: vi.fn(),
      dataUpdatedAt: 0,
    }),
    useNetWorthHistory: () => ({
      data: served.history,
      isLoading: false,
      isFetching: false,
      isError: false,
      refetch: vi.fn(),
      dataUpdatedAt: 0,
    }),
  };
});

import { renderWithI18n, screen } from "@/test/render";
import { formatEur, formatPercent } from "@/lib/utils";
import { KpiHero } from "@/components/dashboard/kpi-hero";
import { RestModeProvider } from "@/hooks/use-rest-mode";
import { answerFetches, NO_ANSWER } from "@/test/network-brake";

// What its screens fetch beyond this file's mocks, answered by nothing, as in CI (#1907).
beforeEach(() => answerFetches({ "/api/v1/region": NO_ANSWER }));

const YEAR_2020 = { from_date: "2020-01-01", to_date: "2020-12-31" };
const mount = () =>
  renderWithI18n(<KpiHero period={YEAR_2020} periodLabel="2020" slot="networth" />);

beforeEach(() => {
  served.summary = undefined;
  served.history = undefined;
});

afterEach(() => window.localStorage.clear());

describe("a calculated net worth on the card (#1559)", () => {
  it("shows the amount with the calculated caption, no 'as of' and no € 0", () => {
    served.summary = {
      net_worth: 200_000,
      net_worth_delta_month: null,
      net_worth_as_of: "2020-12-31",
      net_worth_computed: true,
      net_worth_unknown_legs: ["account"],
      net_worth_trace: null,
    };
    const text = mount().container.textContent ?? "";
    expect(text).toContain(formatEur(200_000, "sum"));
    expect(text).toContain("Calculated from bookings and valuations · not known yet: accounts");
    expect(text).not.toContain("As of");
    // The figure itself, not the month rows' legend, which spells out that zero reads €0.00.
    expect(text).toContain(`Net worth${formatEur(200_000, "sum")}`);
    expect(text).not.toContain(`Net worth${formatEur(0, "sum")}`);
  });

  it("names no part when every part was known that day", () => {
    served.summary = {
      net_worth: 200_500,
      net_worth_delta_month: null,
      net_worth_as_of: "2020-12-31",
      net_worth_computed: true,
      net_worth_unknown_legs: [],
      net_worth_trace: null,
    };
    const text = mount().container.textContent ?? "";
    expect(text).toContain("Calculated from bookings and valuations");
    expect(text).not.toContain("not known yet");
  });

  it("carries no caption on a measured figure", () => {
    served.summary = {
      net_worth: 12_000,
      net_worth_delta_month: 300,
      net_worth_as_of: "2020-12-31",
      net_worth_computed: false,
      net_worth_trace: null,
    };
    expect(mount().container.textContent ?? "").not.toContain("Calculated from");
  });

  it("keeps the change line under a calculated figure that has one", () => {
    // The owner's 2020: 500 on the last day of 2019, 200.500 at the end of 2020. The house came in
    // during the year, so the change is an entry: the amount stays, the percentage goes.
    served.summary = {
      net_worth: 200_500,
      net_worth_delta_month: 200_000,
      net_worth_delta_pct: 40_000,
      entry_in_period: true,
      net_worth_as_of: "2020-12-31",
      net_worth_delta_since: "2019-12-31",
      net_worth_computed: true,
      net_worth_unknown_legs: [],
      net_worth_trace: null,
    };
    const text = mount().container.textContent ?? "";
    expect(text).toContain("Calculated from bookings and valuations");
    expect(text).toContain(`+${formatEur(200_000, "row")}`);
    expect(text).toContain("after something was added");
    expect(text).not.toContain(formatPercent(40_000));
  });

  it("keeps the percentage between two calculated days when nothing came in", () => {
    served.summary = {
      net_worth: 200_500,
      net_worth_delta_month: 1_000,
      net_worth_delta_pct: 0.5,
      entry_in_period: false,
      net_worth_as_of: "2020-12-31",
      net_worth_delta_since: "2019-12-31",
      net_worth_computed: true,
      net_worth_unknown_legs: [],
      net_worth_trace: null,
    };
    const text = mount().container.textContent ?? "";
    expect(text).toContain(`+${formatEur(1_000, "row")}`);
    expect(text).toContain(formatPercent(0.5));
  });

  it("does not tell the figure's panel that a calculated figure was recorded", async () => {
    served.summary = {
      net_worth: 200_000,
      net_worth_delta_month: null,
      net_worth_as_of: "2020-12-31",
      net_worth_computed: true,
      net_worth_unknown_legs: ["account"],
      net_worth_trace: null,
    };
    const user = userEvent.setup();
    mount();
    await user.click(screen.getAllByRole("button", { name: /how net worth is calculated/i })[0]!);
    const panel = await screen.findByTestId("figure-panel-body");
    expect(panel).toHaveTextContent(
      "Calculated from bookings and valuations · not known yet: accounts",
    );
    expect(panel).not.toHaveTextContent(/recorded on that date/i);
  });

  it("says a stored day was completed with what was entered later (her answer 1c)", async () => {
    served.summary = {
      net_worth: 205_000,
      net_worth_delta_month: null,
      net_worth_as_of: "2020-12-31",
      net_worth_computed: false,
      net_worth_late_entry: true,
      net_worth_trace: null,
    };
    const user = userEvent.setup();
    mount();
    await user.click(screen.getAllByRole("button", { name: /how net worth is calculated/i })[0]!);
    const panel = await screen.findByTestId("figure-panel-body");
    expect(panel).toHaveTextContent(
      "This is the figure for that date, plus what you entered later. The steps behind it only exist for today.",
    );
    expect(panel).not.toHaveTextContent(/recorded on that date/i);
  });

  it.each([
    [
      false,
      "This is the figure for that date, without the accounts that have since been hidden or are no longer active. The steps behind it only exist for today.",
    ],
    [
      true,
      "This is the figure for that date, plus what you entered later and without the accounts that have since been hidden or are no longer active. The steps behind it only exist for today.",
    ],
  ])(
    "does not call a stored day less an account hidden since recorded (#1743; late entry: %s)",
    async (lateEntry, sentence) => {
      served.summary = {
        net_worth: 15_000,
        net_worth_delta_month: null,
        net_worth_as_of: "2020-12-31",
        net_worth_computed: false,
        net_worth_late_entry: lateEntry,
        net_worth_less_hidden: true,
        net_worth_trace: null,
      };
      const user = userEvent.setup();
      mount();
      await user.click(screen.getAllByRole("button", { name: /how net worth is calculated/i })[0]!);
      const panel = await screen.findByTestId("figure-panel-body");
      expect(panel).toHaveTextContent(sentence);
      expect(panel).not.toHaveTextContent(/recorded on that date/i);
    },
  );

  it("keeps the recorded sentence on a stored day nothing was added to", async () => {
    served.summary = {
      net_worth: 5_000,
      net_worth_delta_month: null,
      net_worth_as_of: "2020-12-31",
      net_worth_computed: false,
      net_worth_late_entry: false,
      net_worth_trace: null,
    };
    const user = userEvent.setup();
    mount();
    await user.click(screen.getAllByRole("button", { name: /how net worth is calculated/i })[0]!);
    const panel = await screen.findByTestId("figure-panel-body");
    expect(panel).toHaveTextContent(/recorded on that date/i);
    expect(panel).not.toHaveTextContent(/what you entered later/i);
  });
});

describe("the resting line dots its calculated stretch (#1559, her answer 1b)", () => {
  const mountAtRest = () => {
    // The board rests by default; "1" says so, so the test does not lean on the default.
    window.localStorage.setItem("balance.dashboard.rest", "1");
    return renderWithI18n(
      <RestModeProvider>
        <KpiHero period={YEAR_2020} periodLabel="2020" slot="networth" />
      </RestModeProvider>,
    );
  };
  /** The spark's stroked paths, dotted or not. Its fill carries no stroke. */
  const strokes = (container: HTMLElement) => {
    const stroked = Array.from(container.querySelectorAll('[data-vorm="lijn naast"] path[stroke]'));
    return {
      dotted: stroked.filter((path) => path.hasAttribute("stroke-dasharray")),
      solid: stroked.filter((path) => !path.hasAttribute("stroke-dasharray")),
    };
  };
  /** Every "x y" a path visits, in order. */
  const visits = (path: Element) => (path.getAttribute("d") ?? "").match(/\d+\.\d \d+\.\d/g) ?? [];

  beforeEach(() => {
    served.summary = { net_worth: 1_300, net_worth_delta_month: 100, net_worth_trace: null };
  });

  it("is dotted up to the first stored snapshot and solid from it, in one ink and width", () => {
    served.history = [
      { date: "2025-10-31", balance: 1_000, computed: true },
      { date: "2025-11-30", balance: 1_100, computed: true },
      { date: "2025-12-31", balance: 1_200, computed: false },
      { date: "2026-01-31", balance: 1_300, computed: false },
    ];
    const { dotted, solid } = strokes(mountAtRest().container);
    expect(dotted).toHaveLength(1);
    expect(solid).toHaveLength(1);
    const dots = visits(dotted[0]!);
    const line = visits(solid[0]!);
    // The two calculated month ends and the first snapshot, then the snapshots from that one on.
    expect(dots).toHaveLength(3);
    expect(line).toHaveLength(2);
    expect(dots[2]).toBe(line[0]);
    expect(dotted[0]!.getAttribute("stroke")).toBe(solid[0]!.getAttribute("stroke"));
    expect(dotted[0]!.getAttribute("stroke-width")).toBe(solid[0]!.getAttribute("stroke-width"));
  });

  it("is solid throughout when every point was measured", () => {
    served.history = [
      { date: "2025-10-31", balance: 1_000, computed: false },
      { date: "2025-11-30", balance: 1_100, computed: false },
      { date: "2025-12-31", balance: 1_200, computed: false },
    ];
    const { dotted, solid } = strokes(mountAtRest().container);
    expect(dotted).toHaveLength(0);
    expect(solid).toHaveLength(1);
    expect(visits(solid[0]!)).toHaveLength(3);
  });
});
