import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup } from "@testing-library/react";

import { fireEvent, renderWithI18n, screen } from "@/test/render";
import type { QuestionRead, QuestionsOverview, QuestionsStrip as StripData } from "@/lib/types";

/**
 * The questions pill in the month row — the designer's brief of 23 September 2026 (6a/6b): the
 * pill at rest, the card it opens with today's share large and the goal small (#1892) and the real
 * first question, and the times it is not there.
 */

const question = (over: Partial<QuestionRead>): QuestionRead => ({
  id: "q1",
  kind: "category",
  party: "Bakkerij Jansen",
  rows: 4,
  row_ids: ["t1", "t2", "t3", "t4"],
  amount_total: -43.2,
  amount_min: -12,
  amount_max: -9,
  currency: "EUR",
  certain: false,
  candidates: ["cat_groceries", "cat_household"],
  reason: { source: "engine" },
  pattern: null,
  trip: null,
  ...over,
});

const m = vi.hoisted(() => ({
  strip: null as StripData | null,
  overview: null as QuestionsOverview | null,
  syncing: false,
  lastSuccess: "2026-09-23T06:00:00Z" as string | null,
  start: vi.fn(),
  seen: vi.fn(),
  refetch: vi.fn(),
  answer: vi.fn(),
  push: vi.fn(),
}));

vi.mock("next/navigation", () => ({ useRouter: () => ({ push: m.push }) }));
vi.mock("@/components/dashboard/category-command-picker", () => ({
  CategoryCommandPicker: () => <div data-testid="picker" />,
}));
vi.mock("@/hooks/use-api", () => ({
  useQuestionsStrip: () => ({ data: m.strip, refetch: m.refetch }),
  useQuestions: () => ({ data: m.overview }),
  useStartRound: () => ({ mutate: m.start, isPending: false }),
  useStripSeen: () => ({ mutate: m.seen }),
  useSyncStatus: () => ({ data: { is_syncing: m.syncing, last_success_at: m.lastSuccess } }),
  useAnswerQuestion: () => ({ mutate: m.answer, isPending: false }),
  useCategories: () => ({
    data: [
      { id: "cat_groceries", name: "Groceries" },
      { id: "cat_household", name: "Household" },
    ],
  }),
  useCategoryName: () => (_id: string, fallback: string) => fallback,
}));

const { QuestionsPill } = await import("./questions-pill");

afterEach(() => {
  cleanup();
  vi.clearAllMocks();
  m.overview = null;
  m.syncing = false;
  m.lastSuccess = "2026-09-23T06:00:00Z";
});

describe("QuestionsPill", () => {
  it("rests as one pill that names its questions, and opens a card with today's share large", () => {
    m.strip = { state: "begin", share: 0.76, goal: 0.84, questions: 20, open_with_impact: 34 };
    renderWithI18n(<QuestionsPill />);

    const pill = screen.getByRole("button", { name: "20 questions to answer" });
    expect(screen.queryByText("Transactions sorted")).toBeNull();

    fireEvent.click(pill);
    expect(screen.getByText("Transactions sorted")).toBeInTheDocument();
    // The owner's decision of 2 October 2026 (#1892): the eye reads the large figure as where you
    // stand, so the large figure IS where you stand, and the goal is the small line beside it. Her
    // A2 of 5 October 2026 sets it at 52, in Newsreader through .num.
    expect(screen.getByText("76%")).toHaveClass("num", "text-[52px]");
    expect(screen.getByText("→ 84% after 20 questions")).not.toHaveClass("text-[52px]");
    expect(screen.queryByText("84%")).toBeNull();
    // No sentence under them: it said the same again (her A2 of 5 October 2026).
    expect(screen.queryByText(/Balance sorted/)).toBeNull();
  });

  it("inks the bar up to today's share and fills it muted on to the goal (her A2)", () => {
    m.strip = { state: "begin", share: 0.76, goal: 0.84, questions: 20, open_with_impact: 34 };
    renderWithI18n(<QuestionsPill />);
    fireEvent.click(screen.getByRole("button", { name: "20 questions to answer" }));

    const ink = document.querySelector<HTMLElement>("span.bg-text-primary");
    const muted = document.querySelector<HTMLElement>("span.bg-text-muted");
    expect(ink?.style.width).toBe("76%");
    expect(muted?.style.width).toBe("84%");
    // The muted span is drawn first, so the ink lies over it.
    expect(muted!.compareDocumentPosition(ink!) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  });

  it("writes the percent sign with no space in German too (her follow-up of 5 October 2026)", async () => {
    window.localStorage.setItem("balance.locale", "de");
    try {
      m.strip = { state: "begin", share: 0.76, goal: 0.84, questions: 20, open_with_impact: 34 };
      renderWithI18n(<QuestionsPill />);

      fireEvent.click(await screen.findByRole("button", { name: "20 Fragen zu beantworten" }));
      expect(screen.getByText("76%")).toHaveClass("text-[52px]");
      expect(screen.getByText("→ 84% nach 20 Fragen")).toBeInTheDocument();
    } finally {
      window.localStorage.removeItem("balance.locale");
    }
  });

  it("names one question in the singular", () => {
    m.strip = { state: "resume", share: 0.82, goal: 0.84, questions: 1, open_with_impact: 3 };
    renderWithI18n(<QuestionsPill />);

    fireEvent.click(screen.getByRole("button", { name: "1 question to answer" }));
    expect(screen.getByText("82%")).toHaveClass("text-[52px]");
    expect(screen.getByText("→ 84% after 1 question")).toBeInTheDocument();
  });

  it("Do all opens the round and the question screen, as Start did", () => {
    m.strip = { state: "begin", share: 0.76, goal: 0.84, questions: 20, open_with_impact: 34 };
    m.start.mockImplementation((_v, opts) => opts?.onSuccess?.());
    renderWithI18n(<QuestionsPill />);

    fireEvent.click(screen.getByRole("button", { name: "20 questions to answer" }));
    fireEvent.click(screen.getByRole("button", { name: /Do all 20/ }));
    expect(m.start).toHaveBeenCalled();
    expect(m.push).toHaveBeenCalledWith("/questions");
  });

  it("shows the real first question of the round, skips a trip, and a chip answers it", () => {
    m.strip = { state: "resume", share: 0.8, goal: 0.84, questions: 12, open_with_impact: 30 };
    m.overview = {
      share: 0.8,
      total_rows: 100,
      round: {
        size: 3,
        answered: 1,
        start_share: 0.76,
        goal_share: 0.84,
        finished: false,
        ids: ["trip1", "q1", "q2"],
      },
      questions: [
        question({ id: "trip1", kind: "trip", party: "Card abroad" }),
        question({ id: "q1" }),
        question({ id: "q2", party: "Somebody else" }),
      ],
      remaining_with_impact: 0,
      remaining_single: 0,
    };
    renderWithI18n(<QuestionsPill />);

    fireEvent.click(screen.getByRole("button", { name: "12 questions to answer" }));
    expect(screen.getByText("First question")).toBeInTheDocument();
    expect(screen.getByText("Bakkerij Jansen")).toBeInTheDocument();
    expect(screen.queryByText("Card abroad")).toBeNull();

    fireEvent.click(screen.getByRole("button", { name: "Household" }));
    expect(m.answer).toHaveBeenCalledWith({
      id: "q1",
      rowIds: ["t1", "t2", "t3", "t4"],
      categoryId: "cat_household",
    });

    fireEvent.click(screen.getByRole("button", { name: "Something else" }));
    expect(screen.getByTestId("picker")).toBeInTheDocument();
  });

  it("offers only Something else for a first question nothing knows (#1890)", () => {
    m.strip = { state: "resume", share: 0.8, goal: 0.84, questions: 12, open_with_impact: 30 };
    m.overview = {
      share: 0.8,
      total_rows: 100,
      round: {
        size: 1,
        answered: 0,
        start_share: 0.76,
        goal_share: 0.84,
        finished: false,
        ids: ["q1"],
      },
      questions: [question({ id: "q1", party: "Qwertyuiop Advies", candidates: [] })],
      remaining_with_impact: 0,
      remaining_single: 0,
    };
    renderWithI18n(<QuestionsPill />);

    fireEvent.click(screen.getByRole("button", { name: "12 questions to answer" }));
    expect(screen.getByText("Qwertyuiop Advies")).toBeInTheDocument();
    // The pill has no I don't know: the card's only answer is Something else.
    for (const name of ["Groceries", "Household", "I don't know"]) {
      expect(screen.queryByRole("button", { name })).toBeNull();
    }
    fireEvent.click(screen.getByRole("button", { name: "Something else" }));
    expect(screen.getByTestId("picker")).toBeInTheDocument();
  });

  it("skips a question nothing knows while one with chips is in its pool (her A1, 5 October 2026)", () => {
    m.strip = { state: "resume", share: 0.8, goal: 0.84, questions: 12, open_with_impact: 30 };
    m.overview = {
      share: 0.8,
      total_rows: 100,
      round: {
        size: 2,
        answered: 0,
        start_share: 0.76,
        goal_share: 0.84,
        finished: false,
        ids: ["q1", "q2"],
      },
      questions: [
        question({ id: "q1", party: "Qwertyuiop Advies", candidates: [] }),
        question({ id: "q2", party: "Bakkerij Jansen", candidates: ["cat_groceries"] }),
      ],
      remaining_with_impact: 0,
      remaining_single: 0,
    };
    renderWithI18n(<QuestionsPill />);

    // The card is for a question one click answers; the count still holds the one it skipped.
    fireEvent.click(screen.getByRole("button", { name: "12 questions to answer" }));
    expect(screen.getByText("Bakkerij Jansen")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Groceries" })).toBeInTheDocument();
    expect(screen.queryByText("Qwertyuiop Advies")).toBeNull();
    expect(screen.getByRole("button", { name: "12 questions to answer" })).toBeInTheDocument();
    cleanup();

    // The same without a round: the ranked list is the pool.
    m.overview = { ...m.overview, round: null };
    renderWithI18n(<QuestionsPill />);
    fireEvent.click(screen.getByRole("button", { name: "12 questions to answer" }));
    expect(screen.getByText("Bakkerij Jansen")).toBeInTheDocument();
    expect(screen.queryByText("Qwertyuiop Advies")).toBeNull();
  });

  it("skips a card repayment too: it is a link, answered on the question screen (#1843)", () => {
    m.strip = { state: "resume", share: 0.8, goal: 0.84, questions: 12, open_with_impact: 30 };
    m.overview = {
      share: 0.8,
      total_rows: 100,
      round: {
        size: 2,
        answered: 0,
        start_share: 0.76,
        goal_share: 0.84,
        finished: false,
        ids: ["card1", "q1"],
      },
      questions: [
        question({ id: "card1", kind: "card_payment", party: "Rewards Visa", candidates: [] }),
        question({ id: "q1" }),
      ],
      remaining_with_impact: 0,
      remaining_single: 0,
    };
    renderWithI18n(<QuestionsPill />);

    fireEvent.click(screen.getByRole("button", { name: "12 questions to answer" }));
    expect(screen.getByText("Bakkerij Jansen")).toBeInTheDocument();
    expect(screen.queryByText("Rewards Visa")).toBeNull();
  });

  it("is not there with nothing to ask, during the first sync, or after a round — which it lets go", () => {
    m.strip = { state: "none", share: 0.9, goal: 0.9, questions: 0, open_with_impact: 0 };
    const none = renderWithI18n(<QuestionsPill />);
    expect(none.container).toBeEmptyDOMElement();
    none.unmount();

    m.strip = { state: "begin", share: 0.5, goal: 0.9, questions: 20, open_with_impact: 40 };
    m.syncing = true;
    m.lastSuccess = null;
    const syncing = renderWithI18n(<QuestionsPill />);
    expect(syncing.container).toBeEmptyDOMElement();
    syncing.unmount();

    m.syncing = false;
    m.strip = { state: "done", share: 0.91, goal: 0.93, questions: 0, open_with_impact: 14 };
    m.seen.mockImplementation((_v, opts) => opts?.onSuccess?.());
    const done = renderWithI18n(<QuestionsPill />);
    expect(done.container).toBeEmptyDOMElement();
    expect(m.seen).toHaveBeenCalledTimes(1);
    expect(m.refetch).toHaveBeenCalled();
  });
});
