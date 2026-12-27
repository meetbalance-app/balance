import { renderWithI18n as render } from "@/test/render";
import { describe, expect, it, vi } from "vitest";

import * as useApi from "@/hooks/use-api";
import { BalanceRestatements } from "./balance-restatements";
import type { AccountRead } from "@/lib/types";
import { formatEur } from "@/lib/utils";

/**
 * The second of her two places (10 September 2026), and the case that matters most is the empty
 * one: this sits in a drawer that already carries four blocks, so a panel that drew a heading over
 * nothing would cost every account to serve the few that have been restated.
 */
vi.mock("@/hooks/use-api", () => ({
  useBalanceAdjustments: vi.fn(),
}));

const ACCOUNT = { id: "acc_tin", name: "Cash tin" } as unknown as AccountRead;

function history(rows: unknown[]) {
  vi.mocked(useApi.useBalanceAdjustments).mockReturnValue({
    data: rows,
    isLoading: false,
  } as unknown as ReturnType<typeof useApi.useBalanceAdjustments>);
}

const restatement = (over: Record<string, unknown> = {}) => ({
  id: 1,
  account_id: "acc_tin",
  old_balance: 5500,
  new_balance: 6000,
  delta: 500,
  reason: "counted the cash",
  created_at: "2026-09-03T09:15:00",
  ...over,
});

describe("when someone stated what this account holds", () => {
  it("says the figure it was and the figure it became, with the reason in quotes", () => {
    /* Her row: `3 sep · geteld saldo bijgesteld · € 5.500 → € 6.000 · "kasgeld meegeteld"`. Both
       figures, because a delta on its own does not say what the account now holds. */
    history([restatement()]);
    const { container } = render(<BalanceRestatements account={ACCOUNT} />);

    const text = container.textContent ?? "";
    expect(text).toContain("5,500");
    expect(text).toContain("6,000");
    expect(text).toContain("counted the cash");
    expect(text).toMatch(/restated/i);
  });

  it("writes both figures in the account's own currency (#2004)", () => {
    // A dollar pot restated from 1500 to 1750 read "€1,500 → €1,750".
    history([restatement({ old_balance: 1500, new_balance: 1750 })]);
    const { container } = render(
      <BalanceRestatements account={{ ...ACCOUNT, currency: "USD" } as AccountRead} />,
    );

    const text = container.textContent ?? "";
    expect(text).toContain(formatEur(1500, "row", "USD"));
    expect(text).toContain(formatEur(1750, "row", "USD"));
    expect(text).not.toContain(formatEur(1750, "row", "EUR"));
  });

  it("renders nothing at all where nothing was ever restated", () => {
    /* Which is most accounts: a synced one is restated only by a reconcile and a hand-kept one
       only when its owner counts. */
    history([]);
    const { container } = render(<BalanceRestatements account={ACCOUNT} />);

    expect(container).toBeEmptyDOMElement();
  });

  it("leaves no dangling separator when no reason was given", () => {
    history([restatement({ reason: null })]);
    const { container } = render(<BalanceRestatements account={ACCOUNT} />);

    expect(container.textContent).toMatch(/restated/i);
    expect(container.textContent).not.toMatch(/·\s*$/);
  });

  it("shows the most recent ten and no more, which is a length and never a date", () => {
    /* HERS: no date window. What is not on the screen is the tail of a list, so nothing
       silently expires with age. */
    history(Array.from({ length: 14 }, (_, i) => restatement({ id: i + 1 })));
    const { container } = render(<BalanceRestatements account={ACCOUNT} />);

    expect(container.querySelectorAll("div.grid")).toHaveLength(10);
  });

  it("dates the row off the local clock, not out of the stored string", () => {
    /* `created_at` is naive UTC. A restatement made at 00:30 in Amsterdam is 22:30 the previous
       day in UTC, so reading the date out of the text would name the wrong day for every entry
       made after midnight. */
    history([restatement({ created_at: "2026-09-02T22:30:00Z" })]);
    const { container } = render(<BalanceRestatements account={ACCOUNT} />);

    const local = new Intl.DateTimeFormat(undefined, { day: "numeric", month: "short" }).format(
      new Date("2026-09-02T22:30:00Z"),
    );
    expect(container.textContent).toContain(local);
  });
});
