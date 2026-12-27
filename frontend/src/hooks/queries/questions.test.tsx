import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, renderHook, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";
import { describe, expect, it, vi } from "vitest";

vi.mock("@/lib/api", () => ({
  api: {
    transactions: {
      bulkCategorize: vi.fn(async () => ({})),
      linkTransferPartner: vi.fn(async () => ({})),
    },
    questions: { runProposals: vi.fn(async () => ({ started: true })), overview: vi.fn() },
  },
}));

import { api } from "@/lib/api";
import type { QuestionRead, QuestionsOverview } from "@/lib/types";

import {
  RETRY_POLL_MS,
  retryPollInterval,
  useAnswerQuestion,
  useLinkCardPayment,
  useQuestions,
  useRunProposals,
} from "./questions";

/**
 * AN ANSWER MOVES THE BUDGETS AND THE CATEGORY FIGURES (#1358). Filing a question's rows changes an
 * envelope's Spent and a category's totals, and the answer refreshed the questions, the rows and the
 * dashboard but left the budget board and the category lists on their old figures.
 */
describe("answering a question", () => {
  it("refreshes the budgets and the categories as well", async () => {
    const qc = new QueryClient();
    const spy = vi.spyOn(qc, "invalidateQueries");
    const wrapper = ({ children }: { children: ReactNode }) => (
      <QueryClientProvider client={qc}>{children}</QueryClientProvider>
    );
    const { result } = renderHook(() => useAnswerQuestion(), { wrapper });
    await act(async () => {
      await result.current.mutateAsync({ id: "q1", rowIds: ["t1"], categoryId: "cat_groceries" });
    });
    const keys = spy.mock.calls.map((call) => JSON.stringify(call[0]?.queryKey));
    expect(keys).toContain(JSON.stringify(["budgets"]));
    expect(keys).toContain(JSON.stringify(["categories"]));
  });
});

/** "Yes" to a card repayment (#1843) is the manual link, and the card leaves the questions. */
describe("linking a card repayment", () => {
  it("links the payment to the card's row and reads the questions and the rows again", async () => {
    const qc = new QueryClient();
    const spy = vi.spyOn(qc, "invalidateQueries");
    const wrapper = ({ children }: { children: ReactNode }) => (
      <QueryClientProvider client={qc}>{children}</QueryClientProvider>
    );
    const { result } = renderHook(() => useLinkCardPayment(), { wrapper });
    await act(async () => {
      await result.current.mutateAsync({ debitId: "pay-out", creditId: "pay-in" });
    });
    expect(api.transactions.linkTransferPartner).toHaveBeenCalledWith("pay-out", "pay-in");
    const keys = spy.mock.calls.map((call) => JSON.stringify(call[0]?.queryKey));
    for (const key of ["questions", "transactions", "categories", "budgets"]) {
      expect(keys).toContain(JSON.stringify([key]));
    }
  });
});

const question = (id: string): QuestionRead => ({
  id,
  kind: "category",
  party: id,
  rows: 3,
  row_ids: [`${id}-t1`],
  amount_total: null,
  amount_min: null,
  amount_max: null,
  currency: null,
  certain: false,
  candidates: [],
  reason: { source: "engine" },
  pattern: null,
  trip: null,
});

/** A round of two whose first question is answered already: q1 is the last one open. */
const overview = (): QuestionsOverview => ({
  share: 0.8,
  total_rows: 100,
  round: {
    size: 2,
    answered: 1,
    start_share: 0.7,
    goal_share: 0.85,
    finished: false,
    ids: ["q0", "q1"],
  },
  questions: [question("q1"), question("q2")],
  remaining_with_impact: 1,
  remaining_single: 0,
});

const answer = (id: string) => ({ id, rowIds: [`${id}-t1`], categoryId: "cat_groceries" });

const listed = (qc: QueryClient) =>
  qc.getQueryData<QuestionsOverview>(["questions", "overview"])?.questions.map((q) => q.id);

/**
 * THE NEXT QUESTION DOES NOT WAIT FOR THE NETWORK (#1525). The answered question leaves the list
 * before the bulk route has answered, and the round counts it as the server will; a failed answer
 * puts the list back. Two answers in flight read the list once, after the last is back.
 */
describe("answering a question, before the server has answered", () => {
  it("takes it off the list and into the round, and puts both back on a failure", async () => {
    const qc = new QueryClient();
    qc.setQueryData(["questions", "overview"], overview());
    let fail!: (error: Error) => void;
    const onItsWay = () =>
      new Promise<never>((_resolve, reject) => {
        fail = reject;
      });
    vi.mocked(api.transactions.bulkCategorize).mockImplementationOnce(onItsWay);
    const wrapper = ({ children }: { children: ReactNode }) => (
      <QueryClientProvider client={qc}>{children}</QueryClientProvider>
    );
    const { result } = renderHook(() => useAnswerQuestion(), { wrapper });

    act(() => result.current.mutate(answer("q1")));
    await waitFor(() => expect(api.transactions.bulkCategorize).toHaveBeenCalled());
    expect(listed(qc)).toEqual(["q2"]);
    // q1 was the round's last open question: the server finishes the round once it is gone.
    expect(qc.getQueryData<QuestionsOverview>(["questions", "overview"])?.round).toMatchObject({
      answered: 2,
      finished: true,
    });

    await act(async () => fail(new Error("offline")));
    await waitFor(() => expect(result.current.isError).toBe(true));
    expect(qc.getQueryData(["questions", "overview"])).toEqual(overview());
  });

  it("reads the list again once, after the last of two answers in flight", async () => {
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    vi.mocked(api.questions.overview).mockResolvedValue(overview());
    const back: Array<() => void> = [];
    const onItsWay = () =>
      new Promise<{ updated: number }>((resolve) => {
        back.push(() => resolve({ updated: 1 }));
      });
    const bulk = vi.mocked(api.transactions.bulkCategorize);
    bulk.mockImplementationOnce(onItsWay).mockImplementationOnce(onItsWay);
    const wrapper = ({ children }: { children: ReactNode }) => (
      <QueryClientProvider client={qc}>{children}</QueryClientProvider>
    );
    const { result } = renderHook(
      () => {
        useQuestions();
        return useAnswerQuestion();
      },
      { wrapper },
    );
    await waitFor(() => expect(listed(qc)).toEqual(["q1", "q2"]));

    act(() => result.current.mutate(answer("q1")));
    act(() => result.current.mutate(answer("q2")));
    await waitFor(() => expect(back).toHaveLength(2));
    expect(listed(qc)).toEqual([]);

    // The first is back while the second is on its way: a read now would bring q2 back.
    await act(async () => back[0]!());
    await waitFor(() => expect(qc.isMutating()).toBe(1));
    expect(api.questions.overview).toHaveBeenCalledTimes(1);
    expect(listed(qc)).toEqual([]);

    await act(async () => back[1]!());
    await waitFor(() => expect(api.questions.overview).toHaveBeenCalledTimes(2));
  });
});

/**
 * A RETRY READS THE PREVIEW AGAIN (#1383). The preview carries the last run's failure, so the line
 * under the Filing switch can only change when it is read again.
 */
describe("asking about the proposals now", () => {
  it("reads the preview again", async () => {
    const qc = new QueryClient();
    const spy = vi.spyOn(qc, "invalidateQueries");
    const wrapper = ({ children }: { children: ReactNode }) => (
      <QueryClientProvider client={qc}>{children}</QueryClientProvider>
    );
    const { result } = renderHook(() => useRunProposals(), { wrapper });
    await act(async () => {
      await result.current.mutateAsync();
    });
    const keys = spy.mock.calls.map((call) => JSON.stringify(call[0]?.queryKey));
    expect(keys).toContain(JSON.stringify(["questions", "proposals", "preview"]));
  });
});

describe("the poll while a retry runs (#1383)", () => {
  it("reads again while the failure stands, and stops once it is gone", () => {
    expect(retryPollInterval(true, "unreachable")).toBe(RETRY_POLL_MS);
    expect(retryPollInterval(true, null)).toBe(false);
    expect(retryPollInterval(true, undefined)).toBe(false);
    // No retry out: the preview keeps its ordinary staleness.
    expect(retryPollInterval(false, "unreachable")).toBe(false);
  });
});
