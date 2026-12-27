/**
 * A zero is not a measurement of an absence (#463).
 *
 * The phone drew the Committed tile unconditionally, so an install with nothing recurring read
 * "Committed to 0 recurring charges" over "€ 0,00" — a figure about something that is not there.
 * The desktop wraps the same metric in `bills.length > 0` and leaves the line out entirely.
 *
 * The phone shell copied the metric and not the gate, which is the same shape as the transfer
 * colour beside it: the data crossed and the rule did not.
 */
import { renderWithI18n as render, screen } from "@/test/render";
import { beforeEach, describe, expect, it, vi } from "vitest";
import type { ReactNode } from "react";

const state = { sts: null as unknown };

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

// The screen asks the auth context for its status before it draws anything. Mocked rather than
// wrapped, because what is under test is a tile and not a session.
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
    useSafeToSpend: () => ({ data: state.sts, isLoading: false, isError: false }),
    /* An account, so the hero draws its figures at all — the fresh-install gate added on
       30 August 2026 replaces the whole spend hero with an empty sentence when nothing is
       connected, and this test is about a tile INSIDE that hero. What the tile does with
       `state.sts` is untouched. */
    useAccounts: () => ({
      data: [{ id: "acc1", is_active: true }],
      isLoading: false,
      isError: false,
    }),
  };
});

import { MobileDashboard } from "./mobile-dashboard";

const COMMITTED = /committed/i;

beforeEach(() => {
  state.sts = null;
});

describe("the Committed tile on a phone", () => {
  it("is not drawn when there is nothing committed", () => {
    // THE ASSERTION THIS ISSUE WAS FILED FOR. "Committed to 0 recurring charges" over "€ 0,00" is a
    // figure about an absence, and a fresh install is where it was always on screen.
    state.sts = { buffer: 500, per_day: 20, remaining_days: 10, upcoming_bills: 0, bills: [] };
    render(<MobileDashboard />);
    expect(screen.queryByText(COMMITTED)).toBeNull();
  });

  it("is drawn once there is something to commit to", () => {
    // The gate must not swallow the tile it was added to guard.
    state.sts = {
      buffer: 500,
      per_day: 20,
      remaining_days: 10,
      upcoming_bills: 120,
      bills: [{ id: "b1", name: "Rent", amount: 120 }],
    };
    render(<MobileDashboard />);
    expect(screen.getByText(COMMITTED)).toBeInTheDocument();
  });

  it("holds the cards too, so Buffer − Committed is the figure at the top (#1883)", () => {
    // Her answer of 1 October 2026: the cards are in Committed, on the phone as well.
    state.sts = {
      buffer: 2140,
      safe_to_spend: 600,
      per_day: 40,
      remaining_days: 15,
      upcoming_bills: 1180,
      card_balances_due: 360,
      bills: [{ id: "b1", name: "Rent", amount: 1180 }],
      cards: [{ account_id: "card", name: "Visa", amount: 360 }],
    };
    render(<MobileDashboard />);
    const label = screen.getByText("Committed to 1 recurring charge and your card balances");
    const tile = label.parentElement!;
    expect(tile.textContent).toMatch(/1,540\.00/);
    // 2,140 − 1,540 = 600: the figure at the top.
    expect(document.body.textContent).toMatch(/600\.00/);
  });

  it("is drawn for the cards alone, with a label that names only them (#1883)", () => {
    state.sts = {
      buffer: 500,
      safe_to_spend: 140,
      per_day: 14,
      remaining_days: 10,
      upcoming_bills: 0,
      card_balances_due: 360,
      bills: [],
      cards: [{ account_id: "card", name: "Visa", amount: 360 }],
    };
    render(<MobileDashboard />);
    expect(screen.getByText("Committed to your card balances").parentElement!.textContent).toMatch(
      /360\.00/,
    );
  });

  it("names the cards alone beside a row its card covers, which is no bill (#3065)", () => {
    // After "same" a card payee keeps one row at zero, only for its answer: the label is the one
    // the phone showed before that row stayed.
    state.sts = {
      buffer: 500,
      safe_to_spend: 450,
      per_day: 45,
      remaining_days: 10,
      upcoming_bills: 0,
      card_balances_due: 50,
      bills: [{ label: "ICS Card Services", amount: 0, covered_by_card: true }],
      cards: [{ account_id: "card", name: "ICS", amount: 50 }],
    };
    render(<MobileDashboard />);
    expect(screen.getByText("Committed to your card balances").parentElement!.textContent).toMatch(
      /50\.00/,
    );
    expect(screen.queryByText(/recurring charge/)).toBeNull();
  });

  it("is not drawn while the figure is still unknown", () => {
    // No answer yet is not the same as an answer of nothing, and neither is a tile.
    state.sts = null;
    render(<MobileDashboard />);
    expect(screen.queryByText(COMMITTED)).toBeNull();
  });
});
