import { cleanup } from "@testing-library/react";

import { renderWithI18n as render, screen } from "@/test/render";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import * as useApi from "@/hooks/use-api";
import { usePublishScreenPeriod } from "@/lib/screen-period";
import type { AccountRead } from "@/lib/types";
import { formatDate } from "@/lib/utils";
import { readInAmsterdamSummer } from "@/test/reader-clock";

import { AccountCard } from "./account-card";

/**
 * The card says it itself — issue #413.
 *
 * The qualification sits against the object the fact is missing about, the same treatment a stale
 * exchange rate gets, and NOT in a bar at the top. That is also the answer to "several headline
 * figures are quietly too high": those get no warning at all. Five warnings for one missing fact
 * is noise, and at four of the five the reader can do nothing about it. The card is the one place
 * where they can.
 */

/* THIS FACTORY LISTS ITS HOOKS BY NAME, so it throws on the first one it does not list. That is
   survivable only because nothing here opens the DRAWER: since #556 the drawer mounts
   `WhyItMoved`, which reaches `useTransactions` and `useFxReady`. A test added here that clicks
   "Account settings" needs the `importOriginal()` spread that `why-it-moved.test.tsx` uses. */
vi.mock("@/hooks/use-api", () => ({
  useUpdateAccount: vi.fn(),
  useDeleteAccount: vi.fn(),
  useReconcile: vi.fn(),
  useBalanceHistory: vi.fn(),
  useBalanceTrend: vi.fn(),
  // Read for the double-count caveat (#550). Empty here, so the caveat stays silent and these
  // assertions keep measuring what they were written for; `broker-cash-caveat.test.tsx` is where
  // the condition itself is taken apart.
  useInvestments: vi.fn(),
  // The dialog the line opens is the real one, not a stub: the thing under test is that the
  // sentence stating the problem is also the way to fix it.
  useSettlementCandidates: vi.fn(),
  // The card reads the last sync's per-account verdict (#716); nothing failed in these cases.
  useSyncStatus: () => ({ data: undefined }),
  // And the panel's summary, for the currencies with no rate (#2130); none unless a case says so.
  useAccountsSummary: vi.fn(),
  // The currencies the ECB quotes, the euro with them (#2150): a part of the ECB's list here.
  useRegionOptions: () => ({ data: { countries: [], timezones: [], base_currencies: QUOTED } }),
}));

const QUOTED = ["CHF", "EUR", "GBP", "USD"];

vi.mock("@/components/ui/confirm-dialog", () => ({
  useConfirm: () => vi.fn(),
}));

const account = (over: Partial<AccountRead>): AccountRead => ({
  id: "card",
  iban: "1c1c1c1c-1111-2222-3333-444444444444",
  name: "ICS Visa",
  balance: -250,
  currency: "EUR",
  is_active: true,
  hidden_by_user: false,
  is_manual: false,
  is_own_account: true,
  manual_account_kind: "card",
  balance_source: "provider",
  balance_as_of: null,
  account_kind_source: "bank",
  settlement_iban: null,
  savings_goal: null,
  savings_target_date: null,
  low_balance_threshold: null,
  last_synced: "2026-08-18T06:00:00Z",
  created_at: "2026-01-01T00:00:00Z",
  updated_at: "2026-01-01T00:00:00Z",
  ...over,
});

function mount(acc: AccountRead, noRate: string[] = []) {
  const mutation = { mutate: vi.fn(), isPending: false };
  vi.mocked(useApi.useUpdateAccount).mockReturnValue(
    mutation as unknown as ReturnType<typeof useApi.useUpdateAccount>,
  );
  vi.mocked(useApi.useDeleteAccount).mockReturnValue(
    mutation as unknown as ReturnType<typeof useApi.useDeleteAccount>,
  );
  vi.mocked(useApi.useReconcile).mockReturnValue({
    data: undefined,
    isLoading: false,
  } as unknown as ReturnType<typeof useApi.useReconcile>);
  vi.mocked(useApi.useBalanceHistory).mockReturnValue({
    data: [],
    isLoading: false,
  } as unknown as ReturnType<typeof useApi.useBalanceHistory>);
  vi.mocked(useApi.useBalanceTrend).mockReturnValue({
    data: [],
  } as unknown as ReturnType<typeof useApi.useBalanceTrend>);
  vi.mocked(useApi.useInvestments).mockReturnValue({
    data: [],
    isLoading: false,
  } as unknown as ReturnType<typeof useApi.useInvestments>);
  vi.mocked(useApi.useSettlementCandidates).mockReturnValue({
    data: [],
    isLoading: false,
  } as unknown as ReturnType<typeof useApi.useSettlementCandidates>);
  vi.mocked(useApi.useAccountsSummary).mockReturnValue({
    data: { unconvertible_currencies: noRate },
  } as unknown as ReturnType<typeof useApi.useAccountsSummary>);
  render(<AccountCard account={acc} />);
}

describe("the sign that the card opens", () => {
  it("stands beside the name, at rest, with no pointer anywhere near it", () => {
    // Her ruling of 23 August. It used to sit in the card's own padding at `opacity-0`, shown only
    // on hover: no width, and no promise until you were already pointing at it. A chevron belongs
    // beside the thing that opens, and then it is there the whole time or it is not a sign.
    mount(account({}));
    const chevron = document.querySelector("svg.lucide-chevron-down");
    expect(chevron, "no chevron in the card at rest").not.toBeNull();
    const cls = chevron!.getAttribute("class") ?? "";
    expect(cls, "hidden until the pointer arrives").not.toContain("opacity-0");
    // And it is IN the row rather than floating in the card's padding, which is what "beside the
    // name" means: an absolutely placed glyph is beside nothing, it is over the card.
    expect(cls, "still out of the flow").not.toContain("absolute");
  });

  it("is transparent to the pointer, so it opens the card instead of renaming it", () => {
    // NOT a measurement of the move — this held before it too. It is the guard against the obvious
    // wrong way to satisfy the ruling: putting the glyph INSIDE the rename button, where "beside
    // the name" is also true and a click on it renames the account instead of opening the card.
    mount(account({}));
    const chevron = document.querySelector("svg.lucide-chevron-down")!;
    expect(chevron.getAttribute("class") ?? "").toContain("pointer-events-none");
    expect(chevron.closest("button"), "the chevron must not sit inside a button").toBeNull();
  });
});

describe("AccountCard — the settlement line", () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it("says on the card itself that this spending counts twice", () => {
    mount(account({ settlement_iban: null }));

    expect(screen.getByText(/counts twice/i)).toBeInTheDocument();
  });

  it("goes quiet the moment the reader has answered", () => {
    mount(account({ settlement_iban: "NL99ICSB0000000099" }));

    expect(screen.queryByText(/counts twice/i)).not.toBeInTheDocument();
  });

  it("is the door as well as the statement", async () => {
    // Her part 3: "de card is de plek waar hij het kan oplossen". A line that says the spending
    // counts twice and then leaves the reader to find the fix somewhere else is half a door.
    const user = userEvent.setup({ pointerEventsCheck: 0 });
    mount(account({ settlement_iban: null }));

    await user.click(screen.getByRole("button", { name: /counts twice/i }));

    expect(screen.getByText(/which payment settles this card/i)).toBeInTheDocument();
  });

  it("never appears on an account that has no settlement account to name", () => {
    // Only a card is settled. A current account with no settlement IBAN is not missing anything,
    // and a line there would be a warning about nothing.
    mount(account({ manual_account_kind: "checking", balance: 1000, settlement_iban: null }));

    expect(screen.queryByText(/counts twice/i)).not.toBeInTheDocument();
  });

  it("goes quiet on a hand-kept card whose payee is named (#2507)", () => {
    // A hand-kept card paid without an IBAN: the payee answers the question the line asks, as an
    // IBAN does, and its details say which payee (account-card-settlement.test.tsx).
    const handKept = { is_manual: true, balance_source: "user" as const };
    mount(account({ ...handKept, settlement_payee: null }));
    expect(screen.getByText(/settlement account unknown/i)).toBeInTheDocument();
    cleanup();

    mount(account({ ...handKept, settlement_payee: "Chase Autopay" }));
    expect(screen.queryByText(/settlement account unknown/i)).not.toBeInTheDocument();
  });

  it("still says it on a synced card, where only the IBAN marks the payment a transfer", () => {
    mount(account({ settlement_payee: "Chase Autopay" }));

    expect(screen.getByText(/counts twice/i)).toBeInTheDocument();
  });
});

/**
 * The ageing stand — the designer's broker-tile ruling (#416).
 *
 * Her decision on the tile STANDS (no colour, no fourth mark); what the kind gets hangs on the
 * VALUE: a broker's cash moves without a transaction, so a thirty-day-old manual stand is the
 * age of a claim, said with the same triangle and warn ink a stale sync gets, worded "stand
 * van" instead of "bijgewerkt" — and the line is the door: it opens the balance edit the tile
 * already has. Her own test of the ruling is pinned last: nothing changes for the kinds whose
 * value only moves when the reader moves money.
 */
describe("AccountCard — the ageing broker stand", () => {
  const OLD = new Date(Date.now() - 45 * 86400_000).toISOString();
  const FRESH = new Date(Date.now() - 2 * 86400_000).toISOString();

  it("says 'value as of' with the door when a manual broker stand is thirty days old", async () => {
    const user = userEvent.setup();
    mount(
      account({
        is_manual: true,
        manual_account_kind: "broker",
        updated_at: OLD,
        last_synced: null,
      }),
    );

    // "value as of", not "updated": an ageing claim is not an action of ours. (The broader
    // /updated/ pattern would also match the untouched manualNoTrend line, so the label swap is
    // proven by presence + the door rather than by a negative.)
    expect(screen.getByText(/value as of/i)).toBeInTheDocument();

    // The line is the door: it puts the stand — already a button on a manual account — in its
    // edit state. No dialog, no new surface.
    await user.click(screen.getByRole("button", { name: /update/i }));
    // The stand becomes its field — the decimal input the tile already owns, now focused.
    expect(document.querySelector('input[inputmode="decimal"]')).toBeInTheDocument();
  });

  it("a fresh broker stand carries no staleness line", () => {
    mount(
      account({
        is_manual: true,
        manual_account_kind: "broker",
        updated_at: FRESH,
        last_synced: null,
      }),
    );
    // No "value as of" in the head — the single-stand invitation below may still offer its own
    // door ("Update it"), which is the invitation's job, not staleness.
    expect(screen.queryByText(/value as of/i)).not.toBeInTheDocument();
  });

  it("nothing changes for a manual savings account, however old its stamp", () => {
    mount(
      account({
        is_manual: true,
        manual_account_kind: "savings",
        updated_at: OLD,
        last_synced: null,
      }),
    );
    expect(screen.queryByText(/value as of/i)).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /update/i })).not.toBeInTheDocument();
  });
});

/**
 * Points, not a line — her manualNoTrend ruling for the self-moving kind (#416, ref nr. 21).
 *
 * The stands are real movement (revaluations), but the days between two entries were never
 * measured, so nothing connects the points — and a single stand is an invitation, not a gap.
 * The savings/checking/card sentence is untouched: there the value only moves when the reader
 * moves money, and then the in-between day IS known.
 */
describe("AccountCard — stands in motion (broker)", () => {
  function mountWithTrend(acc: AccountRead, trend: { date: string; balance: number }[]) {
    // mount() sets its own empty trend mock, so the override must come AFTER its mocks and
    // BEFORE the render — hence the re-mock + fresh render here.
    mount(acc);
    cleanup();
    vi.mocked(useApi.useBalanceTrend).mockReturnValue({
      data: trend,
    } as unknown as ReturnType<typeof useApi.useBalanceTrend>);
    render(
      <SinceAugust>
        <AccountCard account={acc} />
      </SinceAugust>,
    );
  }

  /** The line follows the screen's period (#1078, F6): these stands are August's, so the screen
   *  underneath shows from 1 August on, as a board on a longer period would. */
  function SinceAugust({ children }: { children: React.ReactNode }) {
    usePublishScreenPeriod({ from_date: "2026-08-01", label: "since August" });
    return <>{children}</>;
  }

  const broker = () =>
    account({ is_manual: true, manual_account_kind: "broker", last_synced: null });

  it("draws a point per entered stand and none of the days in between", () => {
    // Five snapshot days, TWO entered stands (the flat days collapse away).
    mountWithTrend(broker(), [
      { date: "2026-08-01", balance: 4000 },
      { date: "2026-08-02", balance: 4000 },
      { date: "2026-08-03", balance: 4000 },
      { date: "2026-08-04", balance: 4200 },
      { date: "2026-08-05", balance: 4200 },
    ]);
    expect(screen.getByText(/2 values since/i)).toBeInTheDocument();
    // Same words as the linked line's range — these are measured points, and the count beside
    // them is what keeps that readable.
    expect(screen.getByText(/lowest/i)).toBeInTheDocument();
    // No connecting stroke in the BAND — not even dotted (dotted means FUTURE here). The marks
    // are plain elements; the band contains no svg at all, so there is nothing to draw a line
    // with. (Scoped to the band: the card's icons are svgs too.)
    const band = document.querySelector('[class*="h-[44px]"]');
    expect(band).not.toBeNull();
    expect(band!.querySelector("svg")).toBeNull();
    // One DOT and one STICK per stand, and the stick reaches the baseline: a stem plot, which is
    // the existing shape for single readings that have a value (her ruling of 23 August). Counted
    // separately, because counting every `i` would pass on two dots and no sticks.
    const dots = band!.querySelectorAll('i[class*="rounded-full"]');
    const sticks = band!.querySelectorAll('i[class*="w-[1.1px]"]');
    expect(dots.length).toBe(2);
    expect(sticks.length).toBe(2);
    for (const stick of sticks) expect((stick as HTMLElement).style.bottom).toBe("1px");
    // The axis steps back so it is lighter than what stands on it.
    expect(band!.querySelector('[class*="bg-border-strong"]')).not.toBeNull();
  });

  it("one stand is an invitation, and the sentence carries the door", async () => {
    // The live measurement showed six of six manual accounts on ONE stand — the invitation is
    // the first card anyone sees, so it opens the same edit state as pressing the stand itself.
    const user = userEvent.setup();
    // A FRESH stamp: with a stale one the head line owns the door and the sentence stays plain
    // (the one-door case below) — the fixture's default January stamp would trip that.
    mountWithTrend(
      account({
        is_manual: true,
        manual_account_kind: "broker",
        last_synced: null,
        updated_at: new Date(Date.now() - 2 * 86400_000).toISOString(),
      }),
      [
        { date: "2026-08-11", balance: 1240 },
        { date: "2026-08-12", balance: 1240 },
      ],
    );
    expect(screen.getByText(/one value, from/i)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: /^update it$/i }));
    expect(document.querySelector('input[inputmode="decimal"]')).toBeInTheDocument();
  });

  it("one door per card: a stale single stand keeps the sentence plain", () => {
    // When the value is stale the HEAD line already says "value as of · update" and owns the
    // door; a second road to the same edit is exactly where D3 derailed.
    const OLD_STAMP = new Date(Date.now() - 45 * 86400_000).toISOString();
    mountWithTrend(
      account({
        is_manual: true,
        manual_account_kind: "broker",
        last_synced: null,
        updated_at: OLD_STAMP,
      }),
      [{ date: OLD_STAMP.slice(0, 10), balance: 1240 }],
    );
    // The head's door exists…
    expect(screen.getByRole("button", { name: /update/i })).toBeInTheDocument();
    // …and the invitation sentence offers none of its own.
    expect(screen.queryByRole("button", { name: /^update it$/i })).not.toBeInTheDocument();
    expect(screen.getByText(/one value, from/i)).toBeInTheDocument();
  });

  it("a manual savings account keeps its existing sentence", () => {
    mountWithTrend(
      account({ is_manual: true, manual_account_kind: "savings", last_synced: null }),
      [
        { date: "2026-08-01", balance: 4000 },
        { date: "2026-08-04", balance: 4200 },
      ],
    );
    expect(screen.queryByText(/values since/i)).not.toBeInTheDocument();
  });
});

/**
 * THE READER'S DAY, NOT THE UTC ONE (#1534). `updated_at` and `last_synced` arrive naive UTC, and
 * the head line read their first ten characters: the UTC day, which is yesterday in Amsterdam
 * between midnight and 02:00. 22:30 UTC on 24 September is 00:30 on the 25th there.
 */
describe("AccountCard — the head line dates a stamp on the reader's day", () => {
  let undoClock: () => void = () => undefined;
  afterEach(() => {
    vi.useRealTimers();
    undoClock();
    undoClock = () => undefined;
  });

  it("says 'value as of' the local day of an ageing broker stand", () => {
    undoClock = readInAmsterdamSummer();
    vi.useFakeTimers({ toFake: ["Date"] });
    // Thirty-eight days on, so the stand is old enough to read "value as of".
    vi.setSystemTime(new Date("2026-11-01T11:00:00Z"));
    mount(
      account({
        is_manual: true,
        manual_account_kind: "broker",
        updated_at: "2026-09-24T22:30:00",
        last_synced: null,
      }),
    );

    const text = document.body.textContent ?? "";
    expect(text).toContain(`value as of ${formatDate("2026-09-25")}`);
    // The invitation under it dates the same stand, and may not contradict the head.
    expect(text).toContain(`One value, from ${formatDate("2026-09-25")}`);
  });

  it("says 'updated' on the local day of a linked account's last sync", () => {
    undoClock = readInAmsterdamSummer();
    vi.useFakeTimers({ toFake: ["Date"] });
    vi.setSystemTime(new Date("2026-09-27T10:00:00Z"));
    mount(account({ last_synced: "2026-09-24T22:30:00" }));

    expect(document.body.textContent ?? "").toContain(`updated ${formatDate("2026-09-25")}`);
  });
});

/**
 * A CURRENCY WITH NO RATE (#2130, her B9c of 5 October 2026). A transfer in a currency the ECB
 * never publishes is marked and leaves a hand-kept balance as stated, so that account says so
 * under its balance, in the second ink. Only there: a linked balance comes from the bank, a card's
 * is never moved by the transfer pass, and an account in a currency with a rate moves as before.
 * Nor where the ECB quotes the currency and its rate is only not here yet (#2150): the transfer
 * waits, unmarked, and moves the balance once the rate arrives. And a transfer in the account's
 * own currency needs no rate, so the line says "in another currency".
 */
describe("AccountCard — a balance a transfer cannot move", () => {
  const LINE = "No rate for AED: a transfer in another currency does not move this balance.";
  const manual = (over: Partial<AccountRead> = {}) =>
    account({
      id: "dirham",
      name: "Dubai savings",
      is_manual: true,
      manual_account_kind: "savings",
      currency: "AED",
      balance: 12000,
      balance_source: "user",
      last_synced: null,
      ...over,
    });

  it("says it under the balance of a hand-kept account in a currency with no rate", () => {
    mount(manual(), ["AED"]);
    const line = screen.getByText(LINE);
    expect(line.className).toContain("text-text-secondary");
  });

  it("says nothing on a linked account in that currency", () => {
    mount(manual({ is_manual: false, balance_source: "provider" }), ["AED"]);
    expect(screen.queryByText(LINE)).toBeNull();
  });

  it("says nothing on a hand-kept account in a currency that has a rate", () => {
    mount(manual({ currency: "EUR" }), []);
    expect(screen.queryByText(/No rate for/)).toBeNull();
  });

  /* THE ROW'S CURRENCY COUNTS AS MUCH AS THE POT'S (#2169). The pass marks the transfer and leaves
     the pot as stated when EITHER is one the ECB never quotes, so a dollar pot fed from a dirham
     account never moved and said nothing. The summary lists the dirham once an account holds it. */
  it("names a currency with no rate an account is held in, on a pot in another currency", () => {
    mount(manual({ currency: "USD" }), ["AED"]);
    const line = screen.getByText("No rate for AED: a transfer in AED does not move this balance.");
    expect(line.className).toContain("text-text-secondary");
    expect(screen.queryByText(LINE)).toBeNull();
  });

  it("names each such currency on a line of its own", () => {
    mount(manual({ currency: "EUR" }), ["AED", "SAR"]);
    expect(screen.getByText(/a transfer in AED does not/)).toBeTruthy();
    expect(screen.getByText(/a transfer in SAR does not/)).toBeTruthy();
  });

  it("says only its own line on a pot whose own currency has no rate", () => {
    // "A transfer in another currency" covers the riyal already: nothing converts into the dirham.
    mount(manual(), ["AED", "SAR"]);
    expect(screen.getByText(LINE)).toBeTruthy();
    expect(screen.queryByText(/a transfer in SAR/)).toBeNull();
  });

  it("names no other currency on a linked account, whose balance the bank states", () => {
    mount(manual({ currency: "USD", is_manual: false, balance_source: "provider" }), ["AED"]);
    expect(screen.queryByText(/No rate for/)).toBeNull();
  });

  it("says nothing on a hand-kept card, which no transfer moves anyway", () => {
    mount(manual({ manual_account_kind: "card", balance: -300 }), ["AED"]);
    expect(screen.queryByText(LINE)).toBeNull();
  });

  it("names no other currency on a hand-kept card either", () => {
    mount(manual({ manual_account_kind: "card", balance: -300, currency: "USD" }), ["AED"]);
    expect(screen.queryByText(/No rate for/)).toBeNull();
  });

  it("says nothing on a hand-kept account whose rate the ECB publishes but has not sent yet", () => {
    // A dollar pot fed from a euro account: the transfer waits for the rate, then moves it.
    mount(manual({ currency: "USD" }), ["USD"]);
    expect(screen.queryByText(/No rate for/)).toBeNull();
  });
});
