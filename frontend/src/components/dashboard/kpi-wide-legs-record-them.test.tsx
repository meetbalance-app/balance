/**
 * The wide Vermogen card offers to record assets where nothing is recorded, as the narrow one does
 * (#1687).
 *
 * MEASURED ON A FRESH INSTANCE, 2 October 2026, the board full at 1440: one linked account and
 * nothing else, and the wide column read "± Assets − liabilities € 0". The narrow card, on the same
 * count, already said "Record them" (the designer's rule of 18 August: nothing recorded is a state,
 * so the way to answer it hangs there). "€ 0" is a measurement — assets that exactly cancel debts —
 * and this was an absence. The wide column now reads the same count the narrow one reads.
 */
import type { ReactNode } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const served = vi.hoisted(() => ({
  summary: undefined as Record<string, unknown> | undefined,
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
  };
});

import en from "@/lib/i18n/messages/en.json";
import { renderWithI18n } from "@/test/render";
import { formatEur } from "@/lib/utils";
import { KpiHero } from "@/components/dashboard/kpi-hero";
import { answerFetches, NO_ANSWER } from "@/test/network-brake";

beforeEach(() => answerFetches({ "/api/v1/region": NO_ANSWER }));

const OCTOBER = { from_date: "2026-10-01", to_date: "2026-10-02" };

/** A trace of one linked account; the third leg holds `recorded` rows summing to `owned`. */
function summary(recorded: number, owned: number) {
  const step = (op: string, result: number, count: number) => ({
    op,
    label: op,
    result,
    count,
    currency: "EUR",
    detail: null,
  });
  return {
    net_worth: 2418.1 + owned,
    net_worth_delta_month: -16.29,
    net_worth_trace: {
      figure_id: "net_worth.v1",
      result: 2418.1 + owned,
      currency: "EUR",
      computed_at: "2026-10-02T00:00:00Z",
      spec_version: "1",
      side: "",
      steps: [
        step("sum_accounts", 2418.1, 1),
        step("sum_investments", 0, 0),
        step("sum_crypto", 0, 0),
        step("sum_manual_assets", owned, recorded),
        step("subtract_manual_liabilities", 0, 0),
      ],
      flags: [],
    },
  };
}

/** The wide card's right-hand column: the row that carries the third leg. */
function wideOwnedRow(container: HTMLElement): string {
  const wide = container.querySelector(".sm\\:flex");
  if (!wide) throw new Error("the wide card was not drawn");
  const row = Array.from(wide.querySelectorAll("div")).find(
    (div) =>
      div.children.length === 2 &&
      (div.firstElementChild?.textContent ?? "").includes(en.kpi.legOwnedMinusOwed),
  );
  if (!row) throw new Error("the wide column has no third leg");
  return row.textContent ?? "";
}

beforeEach(() => {
  vi.useFakeTimers({ toFake: ["Date"] });
  vi.setSystemTime(new Date("2026-10-02T12:00:00"));
  served.summary = undefined;
});

afterEach(() => {
  vi.useRealTimers();
  window.localStorage.clear();
});

describe("the wide Vermogen column's third leg", () => {
  it("offers to record them where nothing is recorded, not € 0", () => {
    served.summary = summary(0, 0);
    const { container } = renderWithI18n(
      <KpiHero period={OCTOBER} periodLabel="October 2026" slot="networth" />,
    );
    const row = wideOwnedRow(container);
    expect(row).toContain(en.kpi.legRecordThem);
    expect(row).not.toContain(formatEur(0, "sum"));
  });

  it("prints the amount once something is recorded, a nought included", () => {
    // A house and a mortgage that cancel: a measurement, and it reads as one.
    served.summary = summary(2, 0);
    const { container } = renderWithI18n(
      <KpiHero period={OCTOBER} periodLabel="October 2026" slot="networth" />,
    );
    const row = wideOwnedRow(container);
    expect(row).toContain(formatEur(0, "sum"));
    expect(row).not.toContain(en.kpi.legRecordThem);
  });
});
