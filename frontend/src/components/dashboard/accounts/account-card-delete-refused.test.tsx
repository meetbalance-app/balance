/**
 * A delete the server refuses says so on the desktop too (#2757).
 *
 * Deleting a hand-kept account puts the copies merged into its rows back, and the server refuses
 * (422, `loan.in_credit`) when that would take a hand-kept loan above zero. The card's force-delete
 * had no `onError`, so the dialog closed, the account stayed, and nothing said why. The phone said
 * so on the row since #471; the desktop says it in the bar every other refused delete uses.
 */
import { renderWithI18n as render, screen, waitFor, fireEvent } from "@/test/render";
import { beforeEach, describe, expect, it, vi } from "vitest";
import type { ReactNode } from "react";

import type { AccountRead } from "@/lib/types";

const { del } = vi.hoisted(() => ({ del: vi.fn() }));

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

vi.mock("next/navigation", () => ({
  usePathname: () => "/",
  useRouter: () => ({ push: vi.fn(), replace: vi.fn() }),
  useSearchParams: () => new URLSearchParams(""),
}));

vi.mock("@/hooks/use-api", async (importOriginal) => {
  const stub = () => ({
    data: undefined,
    isLoading: false,
    isPending: false,
    mutate: vi.fn(),
    refetch: vi.fn(),
  });
  const actual = (await importOriginal()) as Record<string, unknown>;
  return {
    ...Object.fromEntries(Object.keys(actual).map((name) => [name, vi.fn(stub)])),
    useInvestments: () => ({ data: [], isLoading: false }),
    useBalanceTrend: () => ({ data: [] }),
    useBalanceHistory: () => ({ data: [], isLoading: false }),
    useDeleteAccount: () => ({ mutate: del, isPending: false }),
    useUpdateAccount: () => ({ mutate: vi.fn(), isPending: false }),
  };
});

// The count the dialog asks for never leaves the test (see delete-synced-account.test.tsx).
vi.mock("@/lib/api", async (importOriginal) => {
  const actual = (await importOriginal()) as typeof import("@/lib/api");
  return {
    ...actual,
    api: {
      ...actual.api,
      transactions: {
        ...actual.api.transactions,
        list: vi.fn(() => Promise.reject(new Error("no network in this test"))),
      },
    },
  };
});

import { AccountCard } from "./account-card";
import { ConfirmProvider } from "@/components/ui/confirm-dialog";
import { UndoToastProvider } from "@/components/ui/undo-toast";
import { ApiError } from "@/lib/api";

const JAR = {
  id: "acc_m",
  iban: "MANUAL-JAR-1",
  name: "Jar",
  balance: 100,
  balance_source: "manual",
  currency: "EUR",
  is_active: true,
  is_manual: true,
  is_own_account: true,
  manual_account_kind: "savings",
  account_kind_source: null,
  settlement_iban: null,
  savings_goal: null,
  savings_target_date: null,
  low_balance_threshold: null,
  last_synced: null,
  created_at: "2026-01-01T00:00:00Z",
  updated_at: "2026-01-01T00:00:00Z",
} as unknown as AccountRead;

/** What the mutation does with a server that refuses: it calls the handler the card gave it. */
function refuseWith(error: unknown) {
  del.mockImplementation((_vars: unknown, options?: { onError?: (e: unknown) => void }) =>
    options?.onError?.(error),
  );
}

async function deleteJar() {
  render(
    <UndoToastProvider>
      <ConfirmProvider>
        <AccountCard account={JAR} />
      </ConfirmProvider>
    </UndoToastProvider>,
  );
  fireEvent.click(screen.getByRole("button", { name: "Account settings" }));
  fireEvent.click(screen.getByRole("button", { name: /^Delete$/ }));
  await waitFor(() => expect(screen.getByRole("dialog")).toBeInTheDocument());
  fireEvent.click(screen.getByRole("button", { name: "Delete account" }));
  await waitFor(() => expect(del).toHaveBeenCalledTimes(1));
}

beforeEach(() => {
  del.mockReset();
});

describe("a force-delete the server refuses", () => {
  it("names the loan when putting a merged copy back would take it above zero", async () => {
    refuseWith(new ApiError(422, "A loan never goes above zero.", "loan.in_credit"));
    await deleteJar();

    expect(del).toHaveBeenCalledWith(
      { id: "acc_m", force: true },
      expect.objectContaining({ onError: expect.any(Function) }),
    );
    expect(await screen.findByText("Not deleted: a loan can't go above zero.")).toBeInTheDocument();
  });

  it("says the phone's sentence for any other refusal", async () => {
    refuseWith(new ApiError(500, "Internal error"));
    await deleteJar();

    expect(await screen.findByText("Could not delete account.")).toBeInTheDocument();
    expect(screen.queryByText("Not deleted: a loan can't go above zero.")).toBeNull();
  });
});
