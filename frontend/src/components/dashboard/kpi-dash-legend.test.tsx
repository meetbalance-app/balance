/**
 * Her F13 line on the net-worth card — her answer B3 of 24 September 2026.
 *
 * A net worth the server withheld arrives the way `withheld_for_fx` sends it: `net_worth` null and a
 * trace whose one step is `fx_rate_missing`. The card prints the dash as its headline, and the line
 * saying what the dash means stands once at its foot. A measured card carries no line.
 */
import type { ReactNode } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";

const served = vi.hoisted(() => ({
  summary: undefined as Record<string, unknown> | undefined,
  accounts: [{ id: "acc", is_active: true }] as { id: string; is_active: boolean }[],
  region: undefined as Record<string, unknown> | undefined,
}));

// The installation's answer to `GET /region`: none until a test gives one (#1832).
vi.mock("@/hooks/queries/region", () => ({
  useInstallationRegion: () => ({ data: served.region }),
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
    // One account, so the card draws its figure rather than its empty state — unless a test
    // takes it away.
    useAccounts: () => ({ data: served.accounts, isLoading: false }),
    useDashboardSummary: () => ({
      data: served.summary,
      isLoading: false,
      isFetching: false,
      isError: false,
      refetch: vi.fn(),
      dataUpdatedAt: 0,
    }),
  };
});

import { renderWithI18n, screen } from "@/test/render";
import { NOT_MEASURED, formatEur } from "@/lib/utils";
import { KpiHero } from "@/components/dashboard/kpi-hero";

const PERIOD = { from_date: "2026-03-01", to_date: "2026-03-31" };
const legends = (container: HTMLElement) => container.querySelectorAll("[data-dash-legend]");

beforeEach(() => {
  served.summary = undefined;
  served.accounts = [{ id: "acc", is_active: true }];
  served.region = undefined;
});

describe("the net-worth card's F13 line (B3)", () => {
  it("stands once under a withheld net worth", () => {
    served.summary = {
      net_worth: null,
      net_worth_delta_month: null,
      net_worth_trace: {
        figure_id: "net_worth.v1",
        result: null,
        currency: "EUR",
        computed_at: "2026-03-31T00:00:00Z",
        spec_version: "1",
        side: "",
        steps: [
          {
            op: "fx_rate_missing",
            label: "Rate missing",
            result: null,
            count: 0,
            currency: "EUR",
            detail: null,
          },
        ],
        flags: [],
      },
    };
    const { container } = renderWithI18n(
      <KpiHero period={PERIOD} periodLabel="March 2026" slot="networth" />,
    );
    expect(legends(container)).toHaveLength(1);
  });

  it("stands once when the total was measured but one of its legs was not", () => {
    // Investments in a currency with no rate: the leg is the dash, the headline is not.
    const step = (op: string, result: number | null) => ({
      op,
      label: op,
      result,
      count: 1,
      currency: "EUR",
      detail: null,
    });
    served.summary = {
      net_worth: 12000,
      net_worth_delta_month: 300,
      net_worth_trace: {
        figure_id: "net_worth.v1",
        result: 12000,
        currency: "EUR",
        computed_at: "2026-03-31T00:00:00Z",
        spec_version: "1",
        side: "",
        steps: [
          step("sum_accounts", 12000),
          step("sum_investments", null),
          step("sum_crypto", 0),
          step("sum_manual_assets", 0),
          step("subtract_manual_liabilities", 0),
        ],
        flags: [],
      },
    };
    const { container } = renderWithI18n(
      <KpiHero period={PERIOD} periodLabel="March 2026" slot="networth" />,
    );
    expect(legends(container)).toHaveLength(1);
  });

  it("is absent when every figure on the card was measured", () => {
    served.summary = { net_worth: 12000, net_worth_delta_month: 300, net_worth_trace: null };
    const { container } = renderWithI18n(
      <KpiHero period={PERIOD} periodLabel="March 2026" slot="networth" />,
    );
    expect(legends(container)).toHaveLength(0);
  });
});

/**
 * A WITHHELD FIGURE IS NOT € 0 AND NOT A LOSS (#1458). The legs are read off the trace's component
 * steps, which a withheld trace does not carry, and a missing step read as € 0: three legs of € 0
 * under a dash. The month's change printed its dash in the expense ink; her F13 sets it muted.
 */
describe("a withheld figure on the net-worth card (#1458)", () => {
  const step = (op: string, result: number | null, count = 1) => ({
    op,
    label: op,
    result,
    count,
    currency: "EUR",
    detail: null,
  });
  const trace = (result: number | null, steps: ReturnType<typeof step>[]) => ({
    figure_id: "net_worth.v1",
    result,
    currency: "EUR",
    computed_at: "2026-03-31T00:00:00Z",
    spec_version: "1",
    side: "",
    steps,
    flags: [],
  });
  const mount = () =>
    renderWithI18n(<KpiHero period={PERIOD} periodLabel="March 2026" slot="networth" />);

  it("draws no leg of € 0 under a net worth the server withheld", () => {
    // `withheld_for_fx`: no figure, and one refusal step where the five components would be.
    served.summary = {
      net_worth: null,
      net_worth_delta_month: null,
      net_worth_trace: trace(null, [step("fx_rate_missing", null, 0)]),
    };
    mount();
    expect(screen.queryAllByText(formatEur(0, "sum"))).toHaveLength(0);
  });

  it("still prints a measured zero leg as € 0, because zero is a measurement", () => {
    // The matcher above is not blind: the same card, measured, finds its zero legs.
    served.summary = {
      net_worth: 12000,
      net_worth_delta_month: 300,
      net_worth_trace: trace(12000, [
        step("sum_accounts", 12000),
        step("sum_investments", 0),
        step("sum_crypto", 0),
        step("sum_manual_assets", 0),
        step("subtract_manual_liabilities", 0),
      ]),
    };
    mount();
    expect(screen.queryAllByText(formatEur(0, "sum")).length).toBeGreaterThan(0);
  });

  it("sets a withheld month's change in the muted ink, not the expense ink", () => {
    served.summary = { net_worth: 12000, net_worth_delta_month: null, net_worth_trace: null };
    mount();
    const lines = screen.getAllByText("vs. last month").map((label) => label.parentElement!);
    expect(lines.length).toBeGreaterThan(0);
    for (const line of lines) {
      expect(line.textContent).toContain(NOT_MEASURED);
      expect(line).toHaveClass("text-text-muted");
      expect(line).not.toHaveClass("text-expense");
    }
  });
});

/**
 * NO ACCOUNT, NO LEGS (#1538). With nothing connected the wide card answers with her empty
 * sentence, and measured on a fresh instance the column beside it still printed the headline's
 * three terms: "Accounts € 0 + Investments & crypto € 0 ± Assets − liabilities € 0". The headline
 * already stood aside for the empty state; the terms it is made of stand aside with it.
 */
describe("the net-worth legs with no account (#1538)", () => {
  it("draws no leg beside the empty sentence", () => {
    served.accounts = [];
    const zero = (op: string) => ({
      op,
      label: op,
      result: 0,
      count: 0,
      currency: "EUR",
      detail: null,
    });
    served.summary = {
      net_worth: 0,
      net_worth_delta_month: 0,
      net_worth_trace: {
        figure_id: "net_worth.v1",
        result: 0,
        currency: "EUR",
        computed_at: "2026-03-31T00:00:00Z",
        spec_version: "1",
        side: "",
        steps: [
          zero("sum_accounts"),
          zero("sum_investments"),
          zero("sum_crypto"),
          zero("sum_manual_assets"),
          zero("subtract_manual_liabilities"),
        ],
        flags: [],
      },
    };
    const { container } = renderWithI18n(
      <KpiHero period={PERIOD} periodLabel="March 2026" slot="networth" />,
    );
    // jsdom draws the narrow card as well (`sm:hidden` is a stylesheet rule), so the assertion
    // reads the wide row, the one the board shows.
    const wide = container.querySelector(".sm\\:flex");
    expect(wide?.textContent, "the empty sentence stands").toContain("Connect an account");
    expect(wide?.textContent).not.toContain("Investments & crypto");
    expect(wide?.textContent).not.toContain(formatEur(0, "sum"));
  });
});

/**
 * THE EMPTY CARD'S WAY IN IS THE INSTALLATION'S (#1832). It led to Enable Banking's settings in every
 * country, and Enable Banking reaches no bank in the United States, Canada or Japan: there the way
 * in is SimpleFIN Bridge (#1795) or a statement import (#1799).
 */
describe("the empty net-worth card follows the bank route (#1832)", () => {
  it.each([
    ["enable_banking", "NL", "Connect an account", "/settings/enable-banking"],
    ["simplefin", "US", "Connect an account", "/settings/simplefin"],
    ["import", "JP", "Import a statement", "/transactions?import=1"],
  ])("%s (%s): %s leads to %s", (route, country, name, href) => {
    served.accounts = [];
    served.region = { country, timezone: "UTC", currency: "EUR", bank_route: route, chosen: true };
    renderWithI18n(<KpiHero period={PERIOD} periodLabel="March 2026" slot="networth" />);
    expect(screen.getByRole("link", { name })).toHaveAttribute("href", href);
  });
});
