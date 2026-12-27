/**
 * The hero's "no accounts" state counts the accounts that count today (#2172, item 6; #1078).
 *
 * `GET /accounts` lists a closed and a left-out account beside the rest, and the hero decided on the
 * list's length: with every account closed or left out it drew a measured figure where the
 * all-hidden case, whose list is empty, draws the empty state. It now asks `countsToday`, the
 * server's `counts_in_totals`, as the panel's total line does.
 */
import type { ReactNode } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import en from "@/lib/i18n/messages/en.json";

const state = vi.hoisted(() => ({ accounts: [] as object[] }));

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
    useCategoryName: () => (_id: string, name: string) => name,
    useAccounts: () => ({ data: state.accounts, isLoading: false, isError: false }),
  };
});

import { renderWithI18n, screen } from "@/test/render";
import { KpiHero } from "@/components/dashboard/kpi-hero";
import { answerFetches, NO_ANSWER } from "@/test/network-brake";

beforeEach(() =>
  answerFetches({ "/api/v1/dashboard/financial-health": NO_ANSWER, "/api/v1/region": NO_ANSWER }),
);

const PERIOD = { from_date: "2026-03-01", to_date: "2026-03-31" };

function account(id: string, extra: object) {
  return {
    id,
    name: id,
    is_active: true,
    hidden_by_user: false,
    is_manual: false,
    currency: "EUR",
    balance: 1000,
    counts_in: true,
    closed_on: null,
    ...extra,
  };
}

const CLOSED = account("closed", { closed_on: "2026-02-28" });
const LEFT_OUT = account("left-out", { counts_in: false });
const OPEN = account("open", {});

function mount() {
  renderWithI18n(<KpiHero period={PERIOD} periodLabel="March" />);
}

describe("the hero's no-accounts state", () => {
  beforeEach(() => {
    state.accounts = [];
  });

  it("shows when every account listed is closed or left out", () => {
    state.accounts = [CLOSED, LEFT_OUT];
    mount();
    expect(screen.getByText(en.kpi.emptyLine)).toBeInTheDocument();
  });

  it("does not show while one account counts today", () => {
    state.accounts = [CLOSED, LEFT_OUT, OPEN];
    mount();
    expect(screen.queryByText(en.kpi.emptyLine)).toBeNull();
  });

  it("shows on an empty list, as before", () => {
    mount();
    expect(screen.getByText(en.kpi.emptyLine)).toBeInTheDocument();
  });
});
