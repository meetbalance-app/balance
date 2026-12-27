import { act } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { fireEvent, renderWithI18n, screen, waitFor } from "@/test/render";
import type { QuestionRead, QuestionsOverview } from "@/lib/types";

/**
 * THE NEXT QUESTION DOES NOT WAIT FOR THE NETWORK (#1525). An answer files its rows through the
 * bulk route, 0.2 to 42 s on production, and the next question used to come only after it and a
 * fresh read of the list — with the answered question's buttons back on in the meantime. The real
 * hooks run here, against an API that has not answered yet.
 */

const m = vi.hoisted(() => ({ overview: vi.fn(), bulkCategorize: vi.fn() }));

vi.mock("@/lib/api", async (importOriginal) => {
  const actual = (await importOriginal()) as Record<string, unknown>;
  return {
    ...actual,
    api: {
      questions: { overview: m.overview },
      transactions: { bulkCategorize: m.bulkCategorize },
      categories: { list: async () => [] },
    },
  };
});
vi.mock("@/components/dashboard/category-command-picker", () => ({
  CategoryCommandPicker: () => null,
}));

const { QuestionsPage } = await import("./questions-page");

const question = (id: string, party: string, category: string): QuestionRead => ({
  id,
  kind: "category",
  party,
  rows: 12,
  row_ids: [`${id}-t1`],
  amount_total: 120,
  amount_min: null,
  amount_max: null,
  currency: "EUR",
  certain: true,
  candidates: [category],
  reason: { source: "engine" },
  pattern: null,
  trip: null,
});

const FIRST = question("q1", "Albert Heijn", "cat_groceries");
const SECOND = question("q2", "NS Reizigers", "cat_transport");

const overview = (questions: QuestionRead[], answered: number): QuestionsOverview => ({
  share: 0.8,
  total_rows: 1000,
  round: {
    size: 2,
    answered,
    start_share: 0.78,
    goal_share: 0.84,
    finished: false,
    ids: ["q1", "q2"],
  },
  questions,
  remaining_with_impact: 0,
  remaining_single: 0,
});

describe("the question screen after an answer", () => {
  it("shows the next question while the answer is still on its way", async () => {
    let answered!: () => void;
    const onItsWay = () =>
      new Promise((resolve) => {
        answered = () => resolve({ updated: 1 });
      });
    m.bulkCategorize.mockImplementation(onItsWay);
    m.overview.mockResolvedValueOnce(overview([FIRST, SECOND], 0));
    m.overview.mockResolvedValue(overview([SECOND], 1));
    renderWithI18n(<QuestionsPage />);

    fireEvent.click(await screen.findByRole("button", { name: "Groceries" }));

    // The next question, answerable, before the server has said anything.
    expect(await screen.findByRole("button", { name: "Transport" })).toBeEnabled();
    expect(screen.queryByRole("button", { name: "Groceries" })).toBeNull();
    expect(screen.getByText("Question 2 of 2")).toBeInTheDocument();
    await waitFor(() => expect(m.bulkCategorize).toHaveBeenCalled());
    expect(m.bulkCategorize).toHaveBeenCalledWith(["q1-t1"], "cat_groceries", true);
    expect(m.overview).toHaveBeenCalledTimes(1);

    await act(async () => answered());
    await waitFor(() => expect(m.overview).toHaveBeenCalledTimes(2));
    expect(screen.getByRole("button", { name: "Transport" })).toBeInTheDocument();
  });
});
