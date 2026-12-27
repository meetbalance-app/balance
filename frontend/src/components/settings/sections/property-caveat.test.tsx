/**
 * Buying a house is an ordinary expense, and the screen says so while you are typing it (#550).
 *
 * A €280,000 purchase is one outgoing transaction. It lands in the averages, the burn rate, the
 * buffer runway and the forecast unless the operator files it in a category flagged as excluded.
 * The help explained it in full and the screen said nothing.
 *
 * AN ACTION, NEVER AN AMOUNT — the owner's ruling. The app cannot recognise a house by its size and
 * must not try: a euro bound fires on every legitimate large expense, and a caveat that cries too
 * often is one nobody reads, which loses the honesty it was built to add. Choosing `property` is the
 * moment the operator says a house is in play, so that is the hook — and it is a hook the reader
 * pulls themselves.
 *
 * WHAT IT DOES NOT CHECK: whether the purchase actually happened, or whether it was filed
 * correctly. Nothing can. The clause says what the app does with a figure that size, which is true
 * whether or not this particular reader is about to hit it.
 */
import { renderWithI18n as render, screen, fireEvent } from "@/test/render";
import { within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("@/hooks/use-api", async (importOriginal) => {
  const stub = () => ({
    data: undefined,
    isLoading: false,
    isPending: false,
    mutate: vi.fn(),
  });
  const actual = (await importOriginal()) as Record<string, unknown>;
  return {
    ...Object.fromEntries(Object.keys(actual).map((name) => [name, vi.fn(stub)])),
    useManualAssets: () => ({ data: [], isLoading: false }),
    // The holdings share the list since #1820; an empty page opens its form once both have come.
    useInvestments: () => ({ data: [], isLoading: false }),
    useCreateManualAsset: () => ({ mutate: vi.fn(), isPending: false }),
    useAssetValuations: () => ({ data: [], isLoading: false }),
    useAddAssetValuation: () => ({ mutate: vi.fn(), isPending: false }),
  };
});

vi.mock("@/hooks/use-fx-ready", () => ({
  useFxReady: () => ({ rates: {}, missing: [], isPending: false }),
}));

import { AssetsTopicSection } from "./assets-and-investments";
import { answerFetches, NO_ANSWER } from "@/test/network-brake";

// What its screens fetch beyond this file's mocks, answered by nothing, as in CI (#1907).
beforeEach(() =>
  answerFetches({
    "/api/v1/dashboard/summary": NO_ANSWER,
    "/api/v1/preferences/investments.first-value-notice": NO_ANSWER,
  }),
);

/** Its English text — the one thing a reader actually sees. */
const CLAUSE = /stays in the averages/i;

/** Since her answer 9 an empty topic renders with the form already open, and this suite mocks an
 *  empty list — so rendering IS opening, and a click on Add would close it again. */
function openForm() {
  render(<AssetsTopicSection />);
}

describe("adding a property", () => {
  it("says nothing until the form is open", () => {
    // Nothing is being decided yet, and a caveat nobody asked for is noise. The closed form is one
    // click away rather than none since answer 9: an empty topic opens it for you.
    render(<AssetsTopicSection />);
    fireEvent.click(screen.getByRole("button", { name: /add/i }));
    expect(screen.queryByText(CLAUSE)).toBeNull();
  });

  it("says what the app does with a purchase that size, while you are entering it", () => {
    // `property` is the form's default kind, so opening it is enough to be in this state.
    openForm();
    expect(screen.getByText(CLAUSE)).toBeInTheDocument();
  });

  it("carries the way to the full explanation, not only the warning", () => {
    // The half that was missing everywhere: the help was right, complete, and linked from nowhere.
    openForm();
    // The clause's own link: since #1820 the card head carries the topic's help mark as well.
    const clause = screen.getByText(CLAUSE).closest("p")!;
    expect(within(clause).getByRole("link")).toHaveAttribute("href", "/help?p=big-events");
  });

  it("goes quiet for a kind the limitation is not about", () => {
    // A car, a valuable, a loan — none of those is the one-large-outgoing-transaction case. This is
    // the assertion that stops the clause becoming wallpaper on a form that is used for six kinds.
    openForm();
    fireEvent.click(screen.getByRole("combobox", { name: "Type" }));
    const option = screen
      .getAllByRole("option")
      .find((o) => /^Vehicle$/i.test((o.textContent ?? "").trim()));
    if (!option) {
      // The kind list is generated; if this build has no vehicle kind, the assertion still has to
      // mean something, so it fails loudly rather than passing on an empty search.
      throw new Error("no non-property kind found in the picker — this test measured nothing");
    }
    fireEvent.click(option);
    expect(screen.queryByText(CLAUSE)).toBeNull();
  });
});
