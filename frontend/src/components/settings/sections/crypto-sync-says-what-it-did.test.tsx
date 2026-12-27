import { renderWithI18n as render, screen, fireEvent, waitFor } from "@/test/render";
import { beforeEach, describe, expect, it, vi } from "vitest";
import type { CryptoWallet } from "@/lib/types";
import { formatDateTime } from "@/lib/utils";
import { parseBareStampsInAmsterdamSummer } from "@/test/reader-clock";

/**
 * THE OWNER, 19 SEPTEMBER 2026: "crypto wallets syncen knop, je ziet helemaal niks als je er op
 * klikt". The request answers in under a second, the shimmer on the button is gone before the eye
 * reaches it, and a wallet that could not be reached keeps the caveat it already had — so nothing
 * said the press was heard. Now the press answers in a line under the total, and it reads the
 * outcome off the wallet the route returns, because the route says 200 even when the chain did not.
 */

function wallet(partial: Partial<CryptoWallet> & { id: string }): CryptoWallet {
  return {
    label: partial.id,
    blockchain: "BTC",
    address: "bc1qdemo00demo",
    balance_native: 0.15,
    balance_base: 8150,
    is_active: true,
    last_synced_at: "2026-09-19T08:00:00",
    last_error: null,
    ...partial,
  };
}

const wallets = { current: [] as CryptoWallet[] };
const syncResult = {
  current: (id: string): Promise<CryptoWallet> => Promise.resolve(wallet({ id })),
};

vi.mock("@/hooks/use-api", async (importOriginal) => {
  const stub = () => ({
    data: undefined,
    isLoading: false,
    isPending: false,
    mutate: vi.fn(),
    mutateAsync: vi.fn(),
  });
  const actual = (await importOriginal()) as Record<string, unknown>;
  return {
    ...Object.fromEntries(Object.keys(actual).map((name) => [name, vi.fn(stub)])),
    useCryptoWallets: () => ({ data: wallets.current, isLoading: false }),
    useCreateCryptoWallet: () => ({ mutate: vi.fn(), isPending: false }),
    useDeleteCryptoWallet: () => ({ mutate: vi.fn(), isPending: false }),
    useUpdateCryptoWallet: () => ({ mutate: vi.fn(), isPending: false }),
    useSyncCryptoWallet: () => ({
      mutate: vi.fn(),
      mutateAsync: (id: string) => syncResult.current(id),
      isPending: false,
    }),
  };
});

vi.mock("@/hooks/queries/dashboard", () => ({
  useDashboardSummary: () => ({ data: undefined }),
}));

import { CryptoSection } from "./crypto";

beforeEach(() => {
  wallets.current = [
    wallet({ id: "w1", label: "Cold wallet" }),
    wallet({ id: "w2", label: "Hot" }),
  ];
});

describe("the crypto Sync button says what it did", () => {
  it("answers with the number it updated when every wallet came back clean", async () => {
    syncResult.current = (id) => Promise.resolve(wallet({ id }));
    render(<CryptoSection />);
    expect(screen.queryByText(/updated just now/)).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Sync" }));
    await waitFor(() =>
      expect(screen.getByText("Synced — 2 wallets updated just now.")).toBeInTheDocument(),
    );
  });

  it("counts a wallet the route returned with an error as not reached, whatever the status was", async () => {
    syncResult.current = (id) =>
      Promise.resolve(wallet({ id, last_error: id === "w2" ? "chain unreachable" : null }));
    render(<CryptoSection />);
    fireEvent.click(screen.getByRole("button", { name: "Sync" }));
    await waitFor(() =>
      expect(
        screen.getByText("1 updated, 1 could not be reached — the row says why."),
      ).toBeInTheDocument(),
    );
  });
});

describe("a wallet's last sync is naive UTC, read on the installation's clock (#1799)", () => {
  /* The wallet sync wrote `now_local()` without its zone until #1799; it writes naive UTC now, like
     every stamp column, and the row reads it as UTC on the installation's clock (Amsterdam here):
     08:00 UTC on 19 September is 10:00 there. Read as local wall time it would stand two hours
     early. The bare-stamp parse is moved to Amsterdam, so the two readings differ on the runner. */
  it("prints the sync moment as the UTC reading of the stamp", () => {
    const undo = parseBareStampsInAmsterdamSummer();
    try {
      render(<CryptoSection />);
      const utc = `Synced ${formatDateTime("2026-09-19T08:00:00")}`;
      expect(utc).not.toBe(`Synced ${formatDateTime(new Date("2026-09-19T08:00:00"))}`);
      expect(utc).toContain("10:00");
      expect(screen.getAllByText(utc)).toHaveLength(2);
    } finally {
      undo();
    }
  });
});
