import { renderWithI18n as render, screen } from "@/test/render";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import * as useApi from "@/hooks/use-api";
import type { AccountRead, SettlementCandidate } from "@/lib/types";
import { formatEur } from "@/lib/utils";

import { SettlementAccountDialog } from "./settlement-account-dialog";

/**
 * "Which payment settles this card?" — issue #413.
 *
 * The list, not the field, and not because it is less typing: a reader recognises a payment they
 * made and does not recognise an IBAN, so they cannot see a typo in one — and a wrong IBAN fails
 * silently, by never matching anything again. Choosing is self-checking.
 *
 * The field still has to exist for exactly one case: a card that has never been paid has nothing
 * to recognise. Then the dialog opens ON the field with the reason above it, rather than showing
 * an empty list and leaving the reader to work out that emptiness was the answer.
 */

vi.mock("@/hooks/use-api", () => ({
  useSettlementCandidates: vi.fn(),
  useUpdateAccount: vi.fn(),
}));

const card: AccountRead = {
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
  last_synced: null,
  created_at: "2026-01-01T00:00:00Z",
  updated_at: "2026-01-01T00:00:00Z",
};

const candidate: SettlementCandidate = {
  counterparty_iban: "NL99ICSB0000000099",
  counterparty_name: "INTERNATIONAL CARD SERVICES",
  last_date: "2026-08-02",
  last_amount: -312.4,
  occurrences: 7,
  currency: "EUR",
};

const mutate = vi.fn();

function mount(
  candidates: SettlementCandidate[] | undefined,
  isLoading = false,
  account: AccountRead = card,
) {
  vi.mocked(useApi.useSettlementCandidates).mockReturnValue({
    data: candidates,
    isLoading,
  } as unknown as ReturnType<typeof useApi.useSettlementCandidates>);
  vi.mocked(useApi.useUpdateAccount).mockReturnValue({
    mutate,
    mutateAsync: vi.fn(),
    isPending: false,
  } as unknown as ReturnType<typeof useApi.useUpdateAccount>);
  render(<SettlementAccountDialog account={account} onClose={vi.fn()} />);
}

describe("the settlement dialog", () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it("offers the payment the way the reader would recognise it", () => {
    // Name, date and amount — not an IBAN. The IBAN travels along because it is what gets stored,
    // but it is not what anyone reads.
    mount([candidate]);

    expect(screen.getByText("INTERNATIONAL CARD SERVICES")).toBeInTheDocument();
    expect(screen.getByText(/312[.,]40/)).toBeInTheDocument();
  });

  it("writes a payment in its own currency, every decimal of it (#2004)", () => {
    mount([{ ...candidate, last_amount: -312.4, currency: "USD" }]);

    const button = screen.getByRole("button", { name: /INTERNATIONAL CARD SERVICES/i });
    expect(button.textContent).toContain(formatEur(-312.4, "exact", "USD"));
    expect(button.textContent).not.toContain(formatEur(-312.4, "exact", "EUR"));
  });

  it("records the chosen payment's IBAN, which is the whole point of choosing", () => {
    mount([candidate]);

    screen.getByRole("button", { name: /INTERNATIONAL CARD SERVICES/i }).click();

    expect(mutate).toHaveBeenCalledWith({
      id: "card",
      body: { settlement_iban: "NL99ICSB0000000099" },
    });
  });

  it("opens on the field, with the reason, when there is nothing to recognise", () => {
    // THE EMPTY-LIST DOOR. A new card has never been paid. Showing an empty list would make the
    // reader deduce that emptiness was the answer; the sentence says it.
    mount([]);

    expect(screen.getByText(/no payment to this card found yet/i)).toBeInTheDocument();
    expect(screen.getByLabelText(/settlement iban/i)).toBeInTheDocument();
  });

  it("does not flash the field while the answer is still arriving", () => {
    // Loading is not "nothing to choose from". Deciding before the answer lands would show the
    // second door to every reader who has candidates.
    mount(undefined, true);

    expect(screen.queryByLabelText(/settlement iban/i)).not.toBeInTheDocument();
  });

  it("keeps a quiet way through to typing it by hand", async () => {
    const user = userEvent.setup({ pointerEventsCheck: 0 });
    mount([candidate]);

    await user.click(screen.getByRole("button", { name: /type the iban myself/i }));

    expect(screen.getByLabelText(/settlement iban/i)).toBeInTheDocument();
  });

  it("lets a reader take back an answer they are no longer sure of", () => {
    // NOT rarity, and not a delete. A reader who pointed at the WRONG payment and does not know
    // the right one leaves the app in the worst of three states: no notification, no line on the
    // tile, and figures quietly too high — worse than unanswered, because unanswered announces
    // itself. Without this the only repair is to point at some other payment, replacing one wrong
    // fact with another.
    mount([candidate], false, { ...card, settlement_iban: "NL99ICSB0000000099" });

    screen.getByRole("button", { name: /i don't know yet/i }).click();

    expect(mutate).toHaveBeenCalledWith({ id: "card", body: { settlement_iban: "" } });
  });

  it("says what taking it back will do, right under the choice", () => {
    // The control says what you choose; the line under it says what that means. Offering it
    // without the consequence would be offering a reader a warning, which is not a thing to offer.
    mount([candidate], false, { ...card, settlement_iban: "NL99ICSB0000000099" });

    expect(
      screen.getByText(/the warning comes back until you give the answer/i),
    ).toBeInTheDocument();
  });

  it("offers nothing to take back when nothing has been answered", () => {
    // An option to leave a field empty, on an empty field, is not an option.
    mount([candidate]);

    expect(screen.queryByRole("button", { name: /i don't know yet/i })).not.toBeInTheDocument();
  });

  it("is reachable on an answered card even when the list has nothing left to offer", () => {
    // The interaction her spec could not have seen: once a settlement IBAN is set, that
    // counterparty becomes an own IBAN and drops OUT of the candidate list — so an answered card
    // can open straight into the typed view, where the "type it myself" anchor does not exist.
    // Her condition is the VALUE, not the view, so it appears in both.
    mount([], false, { ...card, settlement_iban: "NL99ICSB0000000099" });

    expect(screen.getByRole("button", { name: /i don't know yet/i })).toBeInTheDocument();
  });

  it("asks for no confirmation, because nothing is at stake", () => {
    // No bin, no red, no "are you sure". Nothing is destroyed; a question goes back to
    // unanswered. A confirmation would claim otherwise.
    mount([candidate], false, { ...card, settlement_iban: "NL99ICSB0000000099" });

    screen.getByRole("button", { name: /i don't know yet/i }).click();

    expect(mutate).toHaveBeenCalledTimes(1);
    expect(screen.queryByRole("button", { name: /are you sure|confirm/i })).not.toBeInTheDocument();
  });

  it("will not save an empty IBAN", () => {
    // Clearing is a real action, but it belongs to the row's [change], not to a save button that
    // silently does nothing — an empty save here would read as "saved" and change nothing.
    mount([]);

    const save = screen.getByRole("button", { name: /^save$/i });

    expect(save).toBeDisabled();
    expect(mutate).not.toHaveBeenCalled();
  });

  it("records the payee a payment without an IBAN goes to, as typed (#2507)", async () => {
    // A card in the United States is paid to an issuer with no IBAN; the payee is what the reader
    // sees on the paying account, and what Safe to spend matches its recurring payment on.
    const user = userEvent.setup({ pointerEventsCheck: 0 });
    mount([]);

    await user.type(screen.getByLabelText(/payee of the card payment/i), "  Chase Autopay ");
    await user.click(screen.getByRole("button", { name: /save payee/i }));

    expect(mutate).toHaveBeenCalledWith({
      id: "card",
      body: { settlement_payee: "Chase Autopay" },
    });
  });

  it("clears a named payee with an empty save", async () => {
    const user = userEvent.setup({ pointerEventsCheck: 0 });
    mount([], false, { ...card, settlement_payee: "Chase Autopay" });

    const field = screen.getByLabelText(/payee of the card payment/i);
    expect(field).toHaveValue("Chase Autopay");
    await user.clear(field);
    await user.click(screen.getByRole("button", { name: /save payee/i }));

    expect(mutate).toHaveBeenCalledWith({ id: "card", body: { settlement_payee: "" } });
  });

  it("says so, and saves nothing, when the payee has fewer than four letters or digits", async () => {
    // The backend refuses it, because no recurring payment's name could ever match it.
    const user = userEvent.setup({ pointerEventsCheck: 0 });
    mount([]);

    await user.type(screen.getByLabelText(/payee of the card payment/i), "A-B-C");

    expect(screen.getByText(/at least four letters or digits/i)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /save payee/i })).toBeDisabled();
    expect(mutate).not.toHaveBeenCalled();
  });

  it("offers no payee save while nothing changed", () => {
    mount([], false, { ...card, settlement_payee: "Chase Autopay" });

    expect(screen.getByRole("button", { name: /save payee/i })).toBeDisabled();
  });
});
