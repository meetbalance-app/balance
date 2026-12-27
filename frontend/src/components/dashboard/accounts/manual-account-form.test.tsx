import { renderWithI18n as render, screen } from "@/test/render";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import * as useApi from "@/hooks/use-api";
import { useFxReady } from "@/hooks/use-fx-ready";
import { DEFAULT_REGION, setInstallationRegion } from "@/lib/installation-region";

import { ManualAccountForm } from "./manual-account-form";
import { answerFetches, NO_ANSWER } from "@/test/network-brake";

// What its screens fetch beyond this file's mocks, answered by nothing, as in CI (#1907).
beforeEach(() => answerFetches({ "/api/v1/region": NO_ANSWER }));

/**
 * The create form offers the same kinds the retype picker does — the gap the tester's question
 * exposed. #413 gave the settings picker Creditcard and this form kept two kinds, so a card
 * could be RETYPED but never CREATED: the only route was to create it as a checking account —
 * which counts its balance as money the reader can spend, the single worst answer the app
 * gives — and then walk to Settings to fix it. The set a reader chooses from has to be the
 * same set wherever they are choosing.
 */

vi.mock("@/hooks/use-api", () => ({
  useCreateAccount: vi.fn(),
}));

vi.mock("@/hooks/use-fx-ready", () => ({
  useFxReady: vi.fn(() => ({ rates: { EUR: 1 }, missing: [] })),
}));

// A real IBAN whose check digits hold, so the validity line beside the field stays out of the
// way of what is being tested.
const VALID_IBAN = "NL91ABNA0417164300";

describe("ManualAccountForm — the third kind", () => {
  const mutate = vi.fn();

  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(useApi.useCreateAccount).mockReturnValue({
      mutate,
      isPending: false,
      error: null,
    } as unknown as ReturnType<typeof useApi.useCreateAccount>);
  });

  it("offers all five kinds as her list, savings preselected", () => {
    render(<ManualAccountForm onClose={() => {}} />);
    // Her picker is a LIST of radio rows (the segment died on a measured width), ordered by
    // MANUAL_ACCOUNT_KINDS with the new kind last — the loan account since #1021.
    const rows = screen.getAllByRole("radio");
    expect(rows.map((r) => r.textContent)).toEqual([
      expect.stringContaining("Savings account"),
      expect.stringContaining("Checking account"),
      expect.stringContaining("Credit card"),
      expect.stringContaining("Broker account"),
      expect.stringContaining("Loan or mortgage"),
    ]);
    expect(screen.getByRole("radio", { name: /savings account/i })).toHaveAttribute(
      "aria-checked",
      "true",
    );
  });

  /**
   * FOUND BY THIS SUITE, OLDER THAN IT: the form's chrome wrapper was a component DEFINED INSIDE
   * the render, so its type changed identity on every keystroke and React remounted the whole
   * field stack — the input under the reader's cursor was destroyed and rebuilt, and focus fell
   * on the floor. Typing an IBAN meant re-clicking the field seventeen times; pasting was the
   * only way through, which is why it could ship unnoticed. The wrapper is now a plain function
   * CALL — same JSX, no component boundary, stable element types.
   */
  it("typing does not remount the field under the reader's cursor", async () => {
    const user = userEvent.setup();
    render(<ManualAccountForm onClose={() => {}} />);

    const iban = screen.getByLabelText(/IBAN/i) as HTMLInputElement;
    await user.type(iban, "NL");

    const after = screen.getByLabelText(/IBAN/i) as HTMLInputElement;
    expect(after.value.replace(/\s+/g, "")).toBe("NL");
    expect(Object.is(iban, after)).toBe(true);
    expect(document.activeElement).toBe(after);
  });

  it("creates a card as a card, not as a checking account", async () => {
    const user = userEvent.setup();
    render(<ManualAccountForm onClose={() => {}} />);

    await user.click(screen.getByRole("radio", { name: /credit card/i }));
    await user.type(screen.getByLabelText(/IBAN/i), VALID_IBAN);
    await user.click(screen.getByRole("button", { name: /^Add$/i }));

    expect(mutate).toHaveBeenCalledTimes(1);
    const body = mutate.mock.calls[0]![0] as { account_kind?: string; name?: string };
    expect(body.account_kind).toBe("card");
    // The default name follows the chosen kind — a card that arrives named "Savings account"
    // would be the picker contradicting itself one field down.
    expect(body.name).toBe("Credit card");
  });

  it("creates a broker account as a broker, with the default name following", async () => {
    const user = userEvent.setup();
    render(<ManualAccountForm onClose={() => {}} />);

    await user.click(screen.getByRole("radio", { name: /broker account/i }));
    // The consequence line is read in the chosen row — the create-side of ruling 1: the tile
    // will show only the cash side, and the holdings stay under Investments.
    expect(screen.getByText(/standing ready at your broker/i)).toBeInTheDocument();
    await user.type(screen.getByLabelText(/IBAN/i), VALID_IBAN);
    await user.click(screen.getByRole("button", { name: /^Add$/i }));

    expect(mutate).toHaveBeenCalledTimes(1);
    const body = mutate.mock.calls[0]![0] as { account_kind?: string; name?: string };
    expect(body.account_kind).toBe("broker");
    expect(body.name).toBe("Broker account");
  });
});

/**
 * A BANK THAT HANDS OUT NO IBAN. ING's sub-savings accounts are numbered "B77401964" — nine
 * characters, no IBAN anywhere — and the field demanded fifteen, so the tester could not create
 * the one kind this form's own lede offers ("savings accounts or cash that does not run through
 * Enable Banking"). Fifteen was never a check: it is the length of the shortest IBAN, and it let
 * "XXXXXXXXXXXXXXX" through while refusing a real account number.
 *
 * EIGHT, and it is not a new number. `transfer_matcher._resolve_from_text` tests an own account's
 * `iban` as a bare substring of a description, and the name fallback beside it requires eight
 * characters for exactly this reason — a two-character key matches almost any sentence. The
 * checksum line is unchanged: it still waits for fifteen, so a short label-ID draws no red.
 */
describe("ManualAccountForm — an account number that is not an IBAN", () => {
  const mutate = vi.fn();

  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(useApi.useCreateAccount).mockReturnValue({
      mutate,
      isPending: false,
      error: null,
    } as unknown as ReturnType<typeof useApi.useCreateAccount>);
  });

  it("creates a savings account from an ING sub-savings number", async () => {
    const user = userEvent.setup();
    render(<ManualAccountForm onClose={() => {}} />);

    await user.type(screen.getByLabelText(/IBAN/i), "B77401964");
    await user.click(screen.getByRole("button", { name: /^Add$/i }));

    expect(mutate).toHaveBeenCalledTimes(1);
    const body = mutate.mock.calls[0]![0] as { iban?: string; account_kind?: string };
    expect(body.iban).toBe("B77401964");
    expect(body.account_kind).toBe("savings");
  });

  it("says nothing about check digits for a number too short to carry any", async () => {
    const user = userEvent.setup();
    render(<ManualAccountForm onClose={() => {}} />);

    await user.type(screen.getByLabelText(/IBAN/i), "B77401964");

    expect(screen.queryByText(/check digits/i)).toBeNull();
  });

  it("still refuses a key too short to be told apart from ordinary words", async () => {
    const user = userEvent.setup();
    render(<ManualAccountForm onClose={() => {}} />);

    await user.type(screen.getByLabelText(/IBAN/i), "B774");
    await user.click(screen.getByRole("button", { name: /^Add$/i }));

    expect(mutate).not.toHaveBeenCalled();
  });
});

describe("ManualAccountForm — a loan is typed as money owed (#1332)", () => {
  const mutate = vi.fn();

  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(useApi.useCreateAccount).mockReturnValue({
      mutate,
      isPending: false,
      error: null,
    } as unknown as ReturnType<typeof useApi.useCreateAccount>);
  });

  it("refuses a positive loan with the sentence and does not submit it", async () => {
    const user = userEvent.setup();
    render(<ManualAccountForm onClose={() => {}} />);

    await user.click(screen.getByRole("radio", { name: /loan or mortgage/i }));
    expect(screen.getByText(/a loan of 15,000 is −15,000/i)).toBeInTheDocument();
    await user.type(screen.getByLabelText(/IBAN/i), VALID_IBAN);
    const balance = screen.getByLabelText(/current balance/i);
    await user.clear(balance);
    await user.type(balance, "15000");

    expect(screen.getByRole("alert")).toHaveTextContent(/type the balance as a negative amount/i);
    await user.click(screen.getByRole("button", { name: /^Add$/i }));
    expect(mutate).not.toHaveBeenCalled();
  });

  it("refuses a balance it cannot read instead of saving it as zero", async () => {
    // The owner, 24 September 2026: a letter is an error. The blur used to rewrite it to 0,00.
    const user = userEvent.setup();
    render(<ManualAccountForm onClose={() => {}} />);

    await user.type(screen.getByLabelText(/IBAN/i), VALID_IBAN);
    const balance = screen.getByLabelText(/current balance/i);
    await user.clear(balance);
    await user.type(balance, "12abc");
    await user.tab();

    const refusal = screen.getByText("I can't read that amount.");
    expect(balance).toHaveValue("12abc");
    expect(balance).toHaveAttribute("aria-describedby", refusal.id);
    await user.click(screen.getByRole("button", { name: /^Add$/i }));
    expect(mutate).not.toHaveBeenCalled();
  });

  it("creates the same loan typed as a negative amount", async () => {
    const user = userEvent.setup();
    render(<ManualAccountForm onClose={() => {}} />);

    await user.click(screen.getByRole("radio", { name: /loan or mortgage/i }));
    await user.type(screen.getByLabelText(/IBAN/i), VALID_IBAN);
    const balance = screen.getByLabelText(/current balance/i);
    await user.clear(balance);
    await user.type(balance, "-15000");

    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: /^Add$/i }));
    expect(mutate).toHaveBeenCalledTimes(1);
    expect((mutate.mock.calls[0]![0] as { balance?: number }).balance).toBe(-15000);
  });
});

/* THE BALANCE WRITTEN BACK ON BLUR, ON THE CURRENCY'S GRID (#1906). Two decimals whatever the
   currency rewrote a typed dinar balance of 1.234 as 1.23 the moment the field lost focus. */
describe("ManualAccountForm — the balance on its currency's grid", () => {
  afterEach(() => setInstallationRegion(DEFAULT_REGION));

  beforeEach(() => {
    vi.mocked(useApi.useCreateAccount).mockReturnValue({
      mutate: vi.fn(),
      isPending: false,
      error: null,
    } as unknown as ReturnType<typeof useApi.useCreateAccount>);
  });

  it("keeps a typed dinar balance's fils when the field loses focus", async () => {
    setInstallationRegion({ ...DEFAULT_REGION, country: "US", chosen: true, baseCurrency: "KWD" });
    const user = userEvent.setup();
    render(<ManualAccountForm onClose={() => {}} />);
    const balance = screen.getByLabelText(/current balance/i);
    await user.clear(balance);
    await user.type(balance, "1.234");
    await user.tab();
    expect(balance).toHaveValue("1.234");
  });

  it("writes a yen balance back in whole yen", async () => {
    setInstallationRegion({ ...DEFAULT_REGION, country: "US", chosen: true, baseCurrency: "JPY" });
    const user = userEvent.setup();
    render(<ManualAccountForm onClose={() => {}} />);
    const balance = screen.getByLabelText(/current balance/i);
    await user.clear(balance);
    await user.type(balance, "1200");
    await user.tab();
    expect(balance).toHaveValue("1200");
  });
});

describe("ManualAccountForm — the currencies it offers (#1850)", () => {
  beforeEach(() => {
    vi.mocked(useApi.useCreateAccount).mockReturnValue({
      mutate: vi.fn(),
      isPending: false,
      error: null,
    } as unknown as ReturnType<typeof useApi.useCreateAccount>);
  });

  it("does not offer a currency whose rate was typed without an ECB quote, which converts nothing", async () => {
    vi.mocked(useFxReady).mockReturnValue({
      rates: { EUR: 1, CHF: 1.05, GBP: 1.17 },
      withoutAQuote: ["CHF"],
      missing: [],
      pending: false,
    } as unknown as ReturnType<typeof useFxReady>);
    const user = userEvent.setup();
    render(<ManualAccountForm onClose={() => {}} />);
    await user.click(screen.getByRole("combobox"));

    const offered = screen.getAllByRole("option").map((option) => option.textContent);
    expect(offered).toContain("GBP");
    expect(offered).not.toContain("CHF");
  });
});
