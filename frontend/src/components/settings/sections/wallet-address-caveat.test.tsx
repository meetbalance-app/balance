/**
 * The one permanent identifier that leaves the box says so on the screen (#554, #550 instance 4).
 *
 * A crypto wallet address is what the price lookup is keyed on, so it goes out with every request.
 * That is how the feature works and it is not a defect — CoinGecko's rate call for a coin names the
 * coin, but a wallet's balance call names the wallet. What was wrong is that only the manual said
 * so. The manual is not where somebody decides whether to paste an address in.
 *
 * AN ACTION, NOT A STATE, and that is the owner's ruling for this one: it is shown at the moment
 * the form is open, before anything is saved — while the decision is still being made. There is
 * nothing to warn about on a wallet that already exists; that reader decided.
 *
 * It reads its sentence from `KNOWN_LIMITS`, like the other three, so the four cannot drift into
 * four wordings. What this test asserts is that the clause and its way out are both on screen at
 * the moment of typing, and neither before it nor after.
 */
import { renderWithI18n as render, screen, fireEvent } from "@/test/render";
import { beforeEach, describe, expect, it, vi } from "vitest";

const wallets = { current: [] as unknown[] };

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
  };
});

import { CryptoSection } from "./crypto";
import { answerFetches, NO_ANSWER } from "@/test/network-brake";

// What its screens fetch beyond this file's mocks, answered by nothing, as in CI (#1907).
beforeEach(() => answerFetches({ "/api/v1/dashboard/summary": NO_ANSWER }));

/** Its English text — the one thing a reader actually sees. */
const CLAUSE = /sends this wallet address/i;

beforeEach(() => {
  wallets.current = [];
});

describe("adding a crypto wallet", () => {
  it("says nothing until the form is open", () => {
    // Nothing is being decided yet. A caveat on a closed form is a caveat nobody asked for, and
    // the whole value of these clauses is that they arrive where the decision is. Since her answer
    // 9 an empty topic opens the form for you, so this case shuts it first — by the head button's
    // full name, because the form's own create button is called "Add" too.
    render(<CryptoSection />);
    fireEvent.click(screen.getByRole("button", { name: "Add wallet" }));

    expect(screen.queryByText(CLAUSE)).toBeNull();
  });

  it("says where the address goes, at the moment of typing", () => {
    // No wallets, so the form is already open (answer 9) — which is the state under test.
    render(<CryptoSection />);

    expect(screen.getByText(CLAUSE)).toBeInTheDocument();
  });

  it("carries the way to the full explanation, not only the warning", () => {
    // The half that was missing everywhere: the help was right, complete, and linked from nowhere.
    render(<CryptoSection />);

    /* TWO HELP LINKS ON THIS SCREEN SINCE 18 SEPTEMBER 2026, and they answer different questions:
       the topic's own mark in the intro band (`#setting-crypto`, "what is this screen") and this
       caveat's (the same section, because that is where the address is explained). Asserting "the
       first /help anchor" quietly measured whichever one rendered first; the caveat is found by
       the sentence it belongs to instead. */
    const clause = screen.getByText(CLAUSE);
    const link = clause.parentElement?.querySelector('a[href^="/help"]');
    expect(link).toHaveAttribute("href", "/help?p=brokers-and-investments#setting-crypto");
  });
});
