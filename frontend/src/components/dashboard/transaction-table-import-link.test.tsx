/**
 * #1832 — `/transactions?import=1` opens the statement import.
 *
 * Where no bank link reaches, the empty net-worth card and the report builder send the reader to
 * the import (`bankLinkHref`, `lib/bank-route.ts`). A link to the list alone would leave them to
 * find the import among the list's tools; the parameter is the same kind of intent as `?new=1`,
 * and it is taken off the address when the dialog closes, so a reload after that does not open
 * the dialog again.
 */
import type { ReactNode } from "react";

import { renderWithI18n as render } from "@/test/render";
import { fireEvent } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

const nav = vi.hoisted(() => ({
  searchParams: new URLSearchParams(),
  replace: vi.fn(),
}));

vi.mock("next/navigation", () => ({
  useSearchParams: () => nav.searchParams,
  useRouter: () => ({ replace: nav.replace, push: vi.fn() }),
  usePathname: () => "/transactions",
}));

vi.mock("./import-transactions-dialog", () => ({
  ImportTransactionsDialog: ({ open, onClose }: { open: boolean; onClose: () => void }) =>
    open ? (
      <div data-import-dialog>
        <button type="button" aria-label="close" onClick={onClose} />
      </div>
    ) : null,
}));

vi.mock("@/lib/api", () => ({
  api: { transactions: { exportCsv: vi.fn() } },
}));

vi.mock("@tanstack/react-query", async () => {
  const actual =
    await vi.importActual<typeof import("@tanstack/react-query")>("@tanstack/react-query");
  return { ...actual, useQueryClient: () => ({ invalidateQueries: vi.fn() }) };
});

vi.mock("framer-motion", async () => {
  const React = await import("react");
  const motion = new Proxy(
    {},
    {
      get: (_t, key) => {
        const tag = typeof key === "string" ? key : "div";
        return ({ children, ...props }: { children?: ReactNode; [k: string]: unknown }) =>
          React.createElement(tag, props, children);
      },
    },
  );
  return { AnimatePresence: ({ children }: { children: ReactNode }) => <>{children}</>, motion };
});

vi.mock("@/hooks/queries/dashboard", () => ({
  usePinRecurring: vi.fn(() => ({ mutate: vi.fn(), isPending: false })),
  useDeleteRecurringOverride: vi.fn(() => ({ mutate: vi.fn(), isPending: false })),
}));

vi.mock("@/hooks/use-api", async (importOriginal) => {
  const stub = () => ({ data: undefined, isLoading: false, isPending: false, mutate: vi.fn() });
  const actual = (await importOriginal()) as Record<string, unknown>;
  return {
    ...Object.fromEntries(Object.keys(actual).map((n) => [n, vi.fn(stub)])),
    useTransactions: () => ({
      data: { items: [], total: 0, page: 1, page_size: 10 },
      isLoading: false,
      isError: false,
      refetch: vi.fn(),
    }),
    useAccounts: () => ({ data: [], isLoading: false }),
    useCategories: () => ({ data: [], isLoading: false }),
    useCategoryName: () => (_id: string, fallback: string) => fallback,
    useDuplicateSuspects: () => ({ data: [], isLoading: false }),
    useCategoryUsage: () => ({ data: undefined }),
  };
});

beforeEach(() => {
  nav.searchParams = new URLSearchParams();
  nav.replace.mockClear();
  window.sessionStorage.clear();
});

describe("the import link", () => {
  it("opens the import, and closing it takes the parameter off the address", async () => {
    nav.searchParams = new URLSearchParams("import=1");
    const { TransactionTable } = await import("./transaction-table");
    const { container, getByRole } = render(<TransactionTable />);
    expect(container.querySelector("[data-import-dialog]")).not.toBeNull();
    expect(nav.replace).not.toHaveBeenCalledWith("/transactions", { scroll: false });
    fireEvent.click(getByRole("button", { name: "close" }));
    expect(nav.replace).toHaveBeenCalledWith("/transactions", { scroll: false });
  });

  it("opens nothing when the address asks for nothing", async () => {
    const { TransactionTable } = await import("./transaction-table");
    const { container } = render(<TransactionTable />);
    expect(container.querySelector("[data-import-dialog]")).toBeNull();
  });
});
