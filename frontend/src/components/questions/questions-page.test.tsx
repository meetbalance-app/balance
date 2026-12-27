import { afterEach, describe, expect, it, vi } from "vitest";
import { act, cleanup } from "@testing-library/react";

import { fireEvent, renderWithI18n, screen } from "@/test/render";
import type { QuestionRead, QuestionsOverview } from "@/lib/types";

/**
 * The question screen (#1310), against her brief of 25 September 2026 (option 1a): one column, the
 * name once, one line of facts, the last three payments, three equal chips, "I don't know" closing
 * with an undo, a trip as a label, and the end saying the measured share.
 */

const m = vi.hoisted(() => ({
  overview: null as QuestionsOverview | null,
  answer: vi.fn(),
  close: vi.fn(),
  reopen: vi.fn(),
  label: vi.fn(),
  start: vi.fn(),
  link: vi.fn(),
  /** What the card handed the picker last time it drew it. */
  picker: null as { autoFocus?: boolean; onClose: () => void } | null,
}));

const NAMES: Record<string, string> = {
  cat_personal_care: "Personal care",
  cat_groceries: "Groceries",
  cat_dining: "Eating out",
};

vi.mock("@/hooks/use-api", () => ({
  useQuestions: () => ({ data: m.overview }),
  useStartRound: () => ({ mutate: m.start }),
  useAnswerQuestion: () => ({ mutate: m.answer, isPending: false }),
  useCloseQuestion: () => ({ mutate: m.close, isPending: false }),
  useReopenQuestion: () => ({ mutate: m.reopen }),
  useLabelTrip: () => ({ mutate: m.label, isPending: false }),
  useLinkCardPayment: () => ({ mutate: m.link, isPending: false }),
  useCategories: () => ({ data: [] }),
  useCategoryName: () => (id: string, fallback: string) => NAMES[id] ?? fallback,
}));
vi.mock("@/components/dashboard/category-command-picker", () => ({
  CategoryCommandPicker: (props: { autoFocus?: boolean; onClose: () => void }) => {
    m.picker = props;
    return <div data-testid="picker" />;
  },
}));

const { QuestionsPage } = await import("./questions-page");

function question(over: Partial<QuestionRead>): QuestionRead {
  return {
    id: "q1",
    kind: "category",
    party: "Kapsalon Anna",
    rows: 47,
    row_ids: ["t1", "t2"],
    amount_total: 1132,
    amount_min: 20,
    amount_max: 61,
    currency: "EUR",
    certain: true,
    candidates: ["cat_personal_care"],
    reason: { source: "model", text: "Kapsalon Anna is a hairdresser in Venlo." },
    pattern: null,
    trip: null,
    ...over,
  };
}

function view(
  questions: QuestionRead[],
  round: Partial<QuestionsOverview["round"]> = {},
): QuestionsOverview {
  return {
    share: 0.86,
    total_rows: 1000,
    round: {
      size: 20,
      answered: 9,
      start_share: 0.78,
      goal_share: 0.93,
      finished: false,
      ids: questions.map((q) => q.id),
      ...round,
    },
    questions,
    remaining_with_impact: 14,
    remaining_single: 0,
  };
}

afterEach(() => {
  cleanup();
  vi.clearAllMocks();
  m.picker = null;
});

describe("QuestionsPage", () => {
  it("draws her one column: the name once, one bar, one line of facts, three payments and three chips", () => {
    m.overview = view([
      question({
        party: "ATTENT WONEN WELZI",
        rows: 98,
        amount_total: 313,
        amount_min: 1,
        amount_max: 9,
        direction: "in",
        candidates: ["cat_personal_care", "cat_groceries", "cat_dining"],
        recent: [
          {
            id: "r3",
            booking_date: "2026-09-12",
            description: "Refund service costs Q3",
            amount: 4.2,
            currency: "EUR",
          },
          {
            id: "r2",
            booking_date: "2026-08-12",
            description: "Refund service costs",
            amount: 3.85,
            currency: "EUR",
          },
          { id: "r1", booking_date: "2026-07-12", description: "", amount: 3.85, currency: "EUR" },
        ],
      }),
    ]);
    const { container } = renderWithI18n(<QuestionsPage />);

    // The name once: no eyebrow above the question any more (her brief, §1 and "klaar wanneer").
    expect(screen.getAllByText("ATTENT WONEN WELZI")).toHaveLength(1);
    expect(screen.getByText("Which category for")).toBeInTheDocument();
    // One bar, and no tick on it.
    expect(container.querySelectorAll('[role="img"]')).toHaveLength(1);
    expect(screen.getByText("Question 10 of 20")).toBeInTheDocument();
    expect(screen.getByText("Balance files 86% on its own now")).toBeInTheDocument();
    expect(
      screen.getByText("98 transactions · €313 together · received, €1 to €9 each"),
    ).toBeInTheDocument();
    // The last three payments, newest first; a payment without bank text says so with a dash.
    const payments = screen.getAllByRole("listitem");
    expect(payments).toHaveLength(3);
    expect(payments[0]!.textContent).toContain("Refund service costs Q3");
    expect(payments[0]!.textContent).toContain("+ €4.20");
    expect(payments[2]!.textContent).toContain("—");
    // Three equal chips and Something else…, never a filled "Yes" button.
    for (const name of ["Personal care", "Groceries", "Eating out", "Something else…"]) {
      expect(screen.getByRole("button", { name })).toBeInTheDocument();
    }
    expect(screen.queryByRole("button", { name: /^Yes,/ })).toBeNull();
    expect(screen.queryByText(/covers/)).toBeNull();

    // Enter still files the first chip when the model is certain.
    fireEvent.keyDown(window, { key: "Enter" });
    expect(m.answer).toHaveBeenCalledWith(
      { id: "q1", rowIds: ["t1", "t2"], categoryId: "cat_personal_care" },
      expect.anything(),
    );
  });

  it("says paid for money out, and 2 picks the second chip of a doubtful question", () => {
    m.overview = view([
      question({
        certain: false,
        candidates: ["cat_groceries", "cat_dining", "cat_personal_care"],
        party: "Albert Heijn to go",
        rows: 1,
        amount_total: 12,
        amount_min: null,
        amount_max: null,
        direction: "out",
      }),
    ]);
    renderWithI18n(<QuestionsPage />);

    expect(screen.getByText("1 transaction · paid €12")).toBeInTheDocument();
    fireEvent.keyDown(window, { key: "2" });
    expect(m.answer).toHaveBeenCalledWith(
      { id: "q1", rowIds: ["t1", "t2"], categoryId: "cat_dining" },
      expect.anything(),
    );
  });

  it("closes with I don't know and offers an undo in the question's place", () => {
    m.overview = view([question({})]);
    m.close.mockImplementation((_body, opts) => opts?.onSuccess?.());
    renderWithI18n(<QuestionsPage />);

    fireEvent.click(screen.getByRole("button", { name: "I don't know" }));

    expect(m.close).toHaveBeenCalledWith({ id: "q1", kind: "dont_know" }, expect.anything());
    expect(
      screen.getByText("Kapsalon Anna stays in Uncategorized. Balance won't ask again."),
    ).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Undo" }));
    expect(m.reopen).toHaveBeenCalledWith("q1", expect.anything());
  });

  it("opens the picker in the chips' place when nothing knows the party, with I don't know (#1890)", () => {
    m.overview = view([
      question({
        certain: false,
        candidates: [],
        party: "Qwertyuiop Advies",
        reason: { source: "engine", kind: "none" },
      }),
    ]);
    const { container } = renderWithI18n(<QuestionsPage />);

    // No chip row: the picker stands open where the chips would be, and nothing is proposed.
    expect(screen.getByTestId("picker")).toBeInTheDocument();
    expect(container.querySelectorAll("button.rounded-full")).toHaveLength(0);
    for (const name of ["Personal care", "Groceries", "Eating out"]) {
      expect(screen.queryByRole("button", { name })).toBeNull();
    }
    // A number key files nothing, and I don't know is still there.
    fireEvent.keyDown(window, { key: "1" });
    expect(m.answer).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "I don't know" }));
    expect(m.close).toHaveBeenCalledWith({ id: "q1", kind: "dont_know" }, expect.anything());
  });

  it("keeps a series' promise under the open picker when nothing knows the person (#1890)", () => {
    m.overview = view([
      question({
        kind: "pattern",
        certain: false,
        candidates: [],
        party: "J. de Vries",
        reason: { source: "engine", kind: "none" },
        pattern: {
          months: [true, true, true, true, true, true, true, false, false, false, false, false],
          since: "2026-03-01",
          count: 7,
          amount: 50,
        },
      }),
    ]);
    renderWithI18n(<QuestionsPage />);

    // The picker files all seven and the ones to come, so the card still says so.
    expect(screen.getByTestId("picker")).toBeInTheDocument();
    expect(screen.getByText("Applies to all 7 and the next.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "I don't know" })).toBeInTheDocument();
  });

  it("keeps the picker closed behind Something else when a party has chips", () => {
    m.overview = view([question({ candidates: ["cat_groceries"] })]);
    renderWithI18n(<QuestionsPage />);

    expect(screen.queryByTestId("picker")).toBeNull();
    expect(screen.getByRole("button", { name: "Groceries" })).toBeInTheDocument();
  });

  it("says above the open picker that Balance does not know the party (her A1, 5 October 2026)", () => {
    m.overview = view([question({ certain: false, candidates: [], party: "Qwertyuiop Advies" })]);
    const { unmount } = renderWithI18n(<QuestionsPage />);

    // One line in the second ink, and it stands before the picker, not under it.
    const line = screen.getByText("Balance doesn't know Qwertyuiop Advies yet.");
    expect(line).toHaveClass("text-text-secondary");
    expect(
      line.compareDocumentPosition(screen.getByTestId("picker")) & Node.DOCUMENT_POSITION_FOLLOWING,
    ).toBeTruthy();
    unmount();

    // A party with chips is known: no line, and none once Something else… opens the picker.
    m.overview = view([question({ candidates: ["cat_groceries"] })]);
    renderWithI18n(<QuestionsPage />);
    expect(screen.queryByText(/doesn't know/)).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Something else…" }));
    expect(screen.getByTestId("picker")).toBeInTheDocument();
    expect(screen.queryByText(/doesn't know/)).toBeNull();
  });

  it("opens the picker on a party nothing knows without focus, and with it when asked (her A1)", () => {
    m.overview = view([question({ certain: false, candidates: [], party: "Qwertyuiop Advies" })]);
    renderWithI18n(<QuestionsPage />);

    // Opened by itself: the search field gets no focus, the reader may want I don't know.
    expect(m.picker?.autoFocus).toBe(false);
    // Closed with Esc, the card has no chips either, so the line stays above Something else…, and
    // that click is the reader asking for the picker: it focuses.
    act(() => m.picker?.onClose());
    expect(screen.queryByTestId("picker")).toBeNull();
    expect(screen.getByText("Balance doesn't know Qwertyuiop Advies yet.")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Something else…" }));
    expect(m.picker?.autoFocus).toBe(true);
  });

  it("focuses the picker Something else… opens on a party with chips, as before", () => {
    m.overview = view([question({ candidates: ["cat_groceries"] })]);
    renderWithI18n(<QuestionsPage />);

    expect(m.picker).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Something else…" }));
    expect(m.picker?.autoFocus).toBe(true);
  });

  it("offers a trip as a label, with the categories left alone", () => {
    m.overview = view([
      question({
        kind: "trip",
        party: "Barcelona",
        certain: false,
        candidates: [],
        rows: 23,
        amount_total: 1284.6,
        trip: { country: "ESP", start: "2026-05-12", end: "2026-05-18" },
      }),
    ]);
    renderWithI18n(<QuestionsPage />);

    expect(screen.getByText("The categories stay; the label is added.")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Label as a trip" }));
    expect(m.label).toHaveBeenCalledWith(
      expect.objectContaining({
        id: "q1",
        rowIds: ["t1", "t2"],
        label: expect.stringContaining("Barcelona"),
      }),
      expect.anything(),
    );
  });

  it("asks the owner's sentence about a card repayment, shows both rows, and links on Yes (#1843)", () => {
    const repayment = question({
      kind: "card_payment",
      party: "Rewards Visa",
      rows: 2,
      row_ids: ["pay-out", "pay-in"],
      amount_total: 240,
      amount_min: null,
      amount_max: null,
      currency: "USD",
      certain: false,
      candidates: [],
      reason: { source: "engine", kind: "card_payment" },
      legs: [
        {
          id: "pay-out",
          account_id: "chk",
          account_name: "Everyday Checking",
          booking_date: "2026-09-12",
          description: "CAPITAL ONE 8812",
          amount: -240,
          currency: "USD",
        },
        {
          id: "pay-in",
          account_id: "card",
          account_name: "Rewards Visa",
          booking_date: "2026-09-14",
          description: "CREDIT RECEIVED",
          amount: 240,
          currency: "USD",
        },
      ],
    });
    m.overview = view([repayment]);
    renderWithI18n(<QuestionsPage />);

    // The designer's English of 1 October 2026 (#1873).
    expect(screen.getByText("Is this a payment on your credit card?")).toBeInTheDocument();
    // Both rows: account, date, the bank's text and the signed amount.
    const rows = screen.getAllByRole("listitem");
    expect(rows).toHaveLength(2);
    expect(rows[0]!.textContent).toContain("Everyday Checking");
    expect(rows[0]!.textContent).toContain("CAPITAL ONE 8812");
    expect(rows[0]!.textContent).toMatch(/\u2212 \D*240\.00/);
    expect(rows[1]!.textContent).toContain("CREDIT RECEIVED");
    expect(rows[1]!.textContent).toMatch(/\+ \D*240\.00/);
    // No category to pick and no facts line: the question is yes or no.
    expect(screen.queryByRole("button", { name: "Something else…" })).toBeNull();
    expect(screen.queryByRole("button", { name: "I don't know" })).toBeNull();

    fireEvent.click(screen.getByRole("button", { name: "Yes" }));
    expect(m.link).toHaveBeenCalledWith(
      { debitId: "pay-out", creditId: "pay-in" },
      expect.anything(),
    );
    expect(m.answer).not.toHaveBeenCalled();
  });

  it("asks her sentence with both names for a transfer between two other own accounts (#1873)", () => {
    m.overview = view([
      question({
        kind: "card_payment",
        party: "High-Yield Savings",
        rows: 2,
        candidates: [],
        on_card: false,
        legs: [
          {
            id: "move-out",
            account_id: "chk",
            account_name: "Everyday Checking",
            booking_date: "2026-09-12",
            description: "ONLINE BANKING 4421",
            amount: -500,
            currency: "USD",
          },
          {
            id: "move-in",
            account_id: "sav",
            account_name: "High-Yield Savings",
            booking_date: "2026-09-13",
            description: "DEPOSIT",
            amount: 500,
            currency: "USD",
          },
        ],
      }),
    ]);
    renderWithI18n(<QuestionsPage />);

    expect(
      screen.getByText("Is this a transfer from Everyday Checking to High-Yield Savings?"),
    ).toBeInTheDocument();
    expect(screen.queryByText("Is this a payment on your credit card?")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Yes" }));
    expect(m.link).toHaveBeenCalledWith(
      { debitId: "move-out", creditId: "move-in" },
      expect.anything(),
    );
  });

  it("remembers No to a card repayment, with the same undo as I don't know (#1843)", () => {
    m.overview = view([
      question({
        kind: "card_payment",
        party: "Rewards Visa",
        rows: 2,
        candidates: [],
        legs: [
          {
            id: "pay-out",
            account_id: "chk",
            account_name: "Everyday Checking",
            booking_date: "2026-09-12",
            description: "CAPITAL ONE 8812",
            amount: -240,
            currency: "USD",
          },
          {
            id: "pay-in",
            account_id: "card",
            account_name: "Rewards Visa",
            booking_date: "2026-09-14",
            description: "CREDIT RECEIVED",
            amount: 240,
            currency: "USD",
          },
        ],
      }),
    ]);
    m.close.mockImplementation((_body, opts) => opts?.onSuccess?.());
    renderWithI18n(<QuestionsPage />);

    fireEvent.click(screen.getByRole("button", { name: "No" }));
    expect(m.close).toHaveBeenCalledWith({ id: "q1", kind: "no_card_payment" }, expect.anything());
    expect(screen.getByText("The two stay apart. Balance won't ask again.")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Undo" }));
    expect(m.reopen).toHaveBeenCalledWith("q1", expect.anything());
    expect(m.link).not.toHaveBeenCalled();
  });

  it("ends on the measured share, with the rest offered without a second promise", () => {
    m.overview = view([], { finished: true, answered: 20 });
    m.overview.share = 0.91;
    renderWithI18n(<QuestionsPage />);

    expect(screen.getByText("Balance now files 91% on its own.")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "14 more questions" }));
    expect(m.start).toHaveBeenCalled();
  });

  it("claims no share where there is nothing to file (#1538)", () => {
    /* A fresh instance: no transaction, so the server's share is 0 by its zero guard and
       "Balance now files 0.0% on its own" measured nothing. "Done." stays for the designer. */
    m.overview = {
      share: 0,
      total_rows: 0,
      round: null,
      questions: [],
      remaining_with_impact: 0,
      remaining_single: 0,
    };
    renderWithI18n(<QuestionsPage />);

    expect(screen.getByText("Done.")).toBeInTheDocument();
    expect(screen.queryByText(/on its own/)).toBeNull();
  });

  it("after the last round, opens the single payments one by one, with no bar", () => {
    const one = question({ id: "s1", party: "Fietsenmaker Stam", rows: 1, row_ids: ["t8"] });
    const two = question({ id: "s2", party: "Bakker de Vries", rows: 1, row_ids: ["t9"] });
    const end = {
      ...view([one, two], { finished: true, answered: 20, ids: ["r1"] }),
      remaining_with_impact: 0,
      remaining_single: 2,
    };
    m.overview = end;
    const { rerender } = renderWithI18n(<QuestionsPage />);

    // The end as before; with nothing of impact left, its one link is the single payments.
    expect(screen.getByText("Balance now files 86% on its own.")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /more question/ })).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "2 single payments left" }));

    // The first in the same card, the other under Next, and no bar or promise above them: the
    // counter of what is left instead, and the share where it stood (her answer, 25 September).
    expect(screen.getByText("Fietsenmaker Stam")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Bakker de Vries/ })).toBeInTheDocument();
    expect(screen.queryByRole("img")).toBeNull();
    expect(screen.queryByText(/^Question /)).toBeNull();
    expect(screen.getByText("1 left")).toBeInTheDocument();
    expect(screen.getByText("Balance files 86% on its own now")).toBeInTheDocument();

    // An answer moves on to the next one.
    fireEvent.click(screen.getByRole("button", { name: "Personal care" }));
    expect(m.answer).toHaveBeenCalledWith(
      { id: "s1", rowIds: ["t8"], categoryId: "cat_personal_care" },
      expect.anything(),
    );
    m.overview = { ...end, questions: [two], remaining_single: 1 };
    rerender(<QuestionsPage />);
    expect(screen.getByText("Bakker de Vries")).toBeInTheDocument();
    expect(screen.queryByText("Fietsenmaker Stam")).toBeNull();

    // None left: the end as before, without the link.
    m.overview = { ...end, questions: [], remaining_single: 0 };
    rerender(<QuestionsPage />);
    expect(screen.getByText("Balance now files 86% on its own.")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /single payment/ })).toBeNull();
  });

  it("opens the single payments where Stop left them", () => {
    const one = question({ id: "s1", party: "Fietsenmaker Stam", rows: 1, row_ids: ["t8"] });
    const two = question({ id: "s2", party: "Bakker de Vries", rows: 1, row_ids: ["t9"] });
    m.overview = {
      ...view([one, two], { finished: true, answered: 20, ids: ["r1"] }),
      remaining_with_impact: 0,
      remaining_single: 2,
    };
    window.localStorage.setItem("balance.questions.singleAt", "s2");
    renderWithI18n(<QuestionsPage />);
    fireEvent.click(screen.getByRole("button", { name: "2 single payments left" }));
    expect(screen.getByText("Bakker de Vries")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Fietsenmaker Stam/ })).toBeInTheDocument();
  });

  it("leaves the single payments for a new round the end card offers", () => {
    const single = question({ id: "s1", party: "Fietsenmaker Stam", rows: 1, row_ids: ["t8"] });
    m.overview = {
      ...view([single], { finished: true, answered: 20, ids: ["r1"] }),
      remaining_with_impact: 0,
      remaining_single: 1,
    };
    const { rerender } = renderWithI18n(<QuestionsPage />);
    fireEvent.click(screen.getByRole("button", { name: "1 single payment left" }));
    expect(screen.getByText("Fietsenmaker Stam")).toBeInTheDocument();

    // The single one answered, and a sync brought a question with impact: the end offers it.
    const fresh = question({
      id: "r2",
      party: "Albert Heijn",
      rows: 3,
      row_ids: ["t1", "t2", "t3"],
    });
    m.overview = {
      ...view([fresh], { finished: true, answered: 20, ids: ["r1"] }),
      remaining_with_impact: 1,
      remaining_single: 0,
    };
    rerender(<QuestionsPage />);
    fireEvent.click(screen.getByRole("button", { name: "1 more question" }));
    expect(m.start).toHaveBeenCalled();

    // The new round is a round again: its bar and its position, not the single payments' counter.
    m.overview = {
      ...view([fresh], { finished: false, answered: 0, ids: ["r2"], size: 1 }),
      remaining_with_impact: 0,
      remaining_single: 0,
    };
    rerender(<QuestionsPage />);
    expect(screen.getByText("Albert Heijn")).toBeInTheDocument();
    expect(screen.getByRole("img")).toBeInTheDocument();
  });
});
