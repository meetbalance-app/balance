import { fireEvent, renderWithI18n as render, screen } from "@/test/render";
import { beforeEach, describe, expect, it, vi } from "vitest";
import type { CryptoWallet } from "@/lib/types";
import { formatEur } from "@/lib/utils";

/**
 * HER 35b, STEP 4, ON CRYPTO WALLETS: the same bar and the same rule as Investments, with the
 * chain as the kind. Groups only when they group — more wallets than chains, two chains at least.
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
const synced = vi.hoisted(() => ({ ids: [] as string[] }));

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
      mutateAsync: vi.fn((id: string) => {
        synced.ids.push(id);
        return Promise.resolve({ last_error: null });
      }),
      isPending: false,
    }),
  };
});

const summary = vi.hoisted(() => ({ current: undefined as { net_worth: number } | undefined }));
vi.mock("@/hooks/queries/dashboard", () => ({
  useDashboardSummary: () => ({ data: summary.current }),
}));

import { CryptoSection } from "./crypto";

beforeEach(() => {
  wallets.current = [];
  summary.current = undefined;
});

describe("the crypto wallets under her 35b", () => {
  it("draws the bar and groups the wallets by chain when there are more wallets than chains", () => {
    wallets.current = [
      wallet({ id: "cold", label: "Cold wallet", blockchain: "BTC", balance_base: 6000 }),
      wallet({ id: "hot", label: "Hot wallet", blockchain: "BTC", balance_base: 1000 }),
      wallet({
        id: "eth",
        label: "Ether",
        blockchain: "ETH",
        address: "0x9c12be",
        balance_base: 3000,
      }),
    ];
    render(<CryptoSection />);
    const bar = document.querySelector("[data-allocation-bar]")!;
    expect(bar).not.toBeNull();
    expect(bar.textContent).toContain("BTC 70%");
    expect(bar.textContent).toContain("ETH 30%");
    const groups = Array.from(document.querySelectorAll("[data-holding-group]")).map((el) =>
      el.getAttribute("data-holding-group"),
    );
    expect(groups).toEqual(["BTC", "ETH"]);
    // The row drops the chain word; the head carries it with the group's total.
    const cold = screen.getByRole("button", { name: /Cold wallet/ });
    expect(cold.textContent).not.toMatch(/\bBTC\b/);
    expect(
      document.querySelector('[data-holding-group="BTC"] [data-allocation-group]')!.textContent,
    ).toContain("BTC");
  });

  it("draws the bar alone with one wallet per chain, and nothing for one chain", () => {
    wallets.current = [
      wallet({ id: "cold", label: "Cold wallet", blockchain: "BTC", balance_base: 6000 }),
      wallet({
        id: "eth",
        label: "Ether",
        blockchain: "ETH",
        address: "0x9c12be",
        balance_base: 3000,
      }),
    ];
    const { unmount } = render(<CryptoSection />);
    expect(document.querySelector("[data-allocation-bar]")).not.toBeNull();
    expect(document.querySelector("[data-holding-group]")).toBeNull();
    // The flat list keeps the chain word in the row.
    expect(screen.getByRole("button", { name: /Cold wallet/ }).textContent).toMatch(/BTC/);
    unmount();
    wallets.current = [
      wallet({ id: "cold", label: "Cold wallet", balance_base: 6000 }),
      wallet({ id: "hot", label: "Hot wallet", balance_base: 1000 }),
    ];
    render(<CryptoSection />);
    expect(document.querySelector("[data-allocation-bar]")).toBeNull();
    expect(document.querySelector("[data-holding-group]")).toBeNull();
  });

  it("lists a switched-off wallet, counts it in the total, and does not sync it with the rest (#2825, INV-3)", () => {
    synced.ids = [];
    wallets.current = [
      wallet({ id: "cold", label: "Cold wallet", balance_base: 6000 }),
      wallet({ id: "old", label: "Old wallet", balance_base: 1000, is_active: false }),
    ];
    render(<CryptoSection />);
    expect(screen.getByRole("button", { name: /Old wallet/ })).toBeInTheDocument();
    // Her ruling: the coins still exist, so the sum keeps them, and says so beside the share.
    expect(screen.getByText(formatEur(7000, "sum"))).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Sync" }));
    expect(synced.ids).toEqual(["cold"]);
  });

  it("takes the share of net worth with the off wallet's coins, which the sum keeps (INV-3)", () => {
    // Nothing owned but these two: net worth counts the 6,000 that is on, the sum all 7,000.
    summary.current = { net_worth: 6000 };
    wallets.current = [
      wallet({ id: "cold", label: "Cold wallet", balance_base: 6000 }),
      wallet({ id: "old", label: "Old wallet", balance_base: 1000, is_active: false }),
    ];
    render(<CryptoSection />);
    expect(screen.getByText(/100%/)).toBeInTheDocument();
    expect(screen.queryByText(/117%/)).toBeNull();
  });
});
