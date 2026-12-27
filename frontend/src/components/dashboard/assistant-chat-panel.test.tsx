import { fireEvent, renderWithI18n, screen, waitFor } from "@/test/render";
import { describe, expect, it, vi, beforeEach } from "vitest";
import type { AssistantAnswer, ProposedAction } from "@/lib/types";

type StreamHandlers = {
  onToken: (t: string) => void;
  onActions: (a: ProposedAction[]) => void;
  onAnswer: (a: AssistantAnswer) => void;
  onDone: (source: string) => void;
};

const streamSpy = vi.fn();
const chatSpy = vi.fn();
const actSpy = vi.fn();
const status: { llm_enabled: boolean; provider: string | null } = {
  llm_enabled: false,
  provider: null,
};

vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: vi.fn(), replace: vi.fn() }),
}));

vi.mock("@/hooks/use-api", () => ({
  useAssistantChat: () => ({ mutateAsync: chatSpy, isPending: false }),
  useAssistantChatStream: () => streamSpy,
  useAssistantAct: () => ({ mutateAsync: actSpy, isPending: false }),
  useAssistantStatus: () => ({ data: status }),
  useAssistantSuggestions: () => ({
    data: [{ intent: "net_worth", example: "What is my net worth?" }],
  }),
  useAssistantConversations: () => ({ data: [] }),
  useAssistantDigest: () => ({ data: undefined }),
  useDeleteConversation: () => ({ mutate: vi.fn() }),
  useCategories: () => ({ data: [] }),
}));

import { AssistantChatPanel } from "./assistant-chat-panel";

beforeEach(() => {
  streamSpy.mockReset();
  chatSpy.mockReset();
  actSpy.mockReset();
  Object.assign(status, { llm_enabled: false, provider: null });
});

describe("AssistantChatPanel", () => {
  it("streams a local structured answer", async () => {
    streamSpy.mockImplementation(async (_m: unknown, _l: unknown, h: StreamHandlers) => {
      h.onAnswer({
        understood: true,
        intent: "net_worth",
        entity: null,
        period_label: null,
        date_from: null,
        date_to: null,
        value: 2500,
        currency: "EUR",
        rows: [],
        source: "local",
      });
      h.onDone("local");
    });

    renderWithI18n(<AssistantChatPanel onClose={() => {}} />);
    fireEvent.click(screen.getByRole("button", { name: "What is my net worth?" }));

    await waitFor(() => expect(streamSpy).toHaveBeenCalled());
    await waitFor(() => expect(screen.getByText(/2[.,]500/)).toBeInTheDocument());
  });

  it("streams a reply with a proposed action and applies it on confirm", async () => {
    streamSpy.mockImplementation(async (_m: unknown, _l: unknown, h: StreamHandlers) => {
      h.onToken("You could tighten your grocery budget.");
      h.onActions([
        {
          id: "act_0",
          kind: "set_category_budget",
          summary: "Set Groceries budget to 300",
          params: { category: "Groceries", monthly_amount: 300 },
        },
      ]);
      h.onDone("llm");
    });
    actSpy.mockResolvedValue({ ok: true, message: "Budget for Groceries set to 300." });

    renderWithI18n(<AssistantChatPanel onClose={() => {}} />);
    const input = screen.getByPlaceholderText(/ask about your money/i);
    fireEvent.change(input, { target: { value: "where can I save?" } });
    fireEvent.submit(input.closest("form")!);

    await waitFor(() =>
      expect(screen.getByText("Set Groceries budget to 300")).toBeInTheDocument(),
    );
    fireEvent.click(screen.getByRole("button", { name: /apply/i }));
    await waitFor(() =>
      expect(actSpy).toHaveBeenCalledWith({
        kind: "set_category_budget",
        params: { category: "Groceries", monthly_amount: 300 },
      }),
    );
  });

  it("shows the backend sentence when both the stream and the fallback fail (#442, #475)", async () => {
    const sentence = "You have reached the daily limit of 50 questions. It resets at midnight.";
    streamSpy.mockImplementation(async () => {
      throw new Error(sentence);
    });
    chatSpy.mockImplementation(async () => {
      throw new Error(sentence);
    });
    renderWithI18n(<AssistantChatPanel onClose={() => {}} />);
    const box = screen.getByRole("textbox");
    fireEvent.change(box, { target: { value: "wat is mijn saldo" } });
    fireEvent.keyDown(box, { key: "Enter" });
    await waitFor(() => expect(screen.getByText(sentence)).toBeInTheDocument());
    expect(screen.queryByText(/couldn't answer that|niet begrepen/i)).toBeNull();
  });

  it("says it cannot tell when a goal is reached while no pace was measured (#1453)", async () => {
    streamSpy.mockImplementation(async (_m: unknown, _l: unknown, h: StreamHandlers) => {
      h.onAnswer({
        understood: true,
        intent: "time_to_goal",
        entity: null,
        period_label: null,
        date_from: null,
        date_to: null,
        value: null,
        currency: "EUR",
        rows: [],
        source: "local",
      });
      h.onDone("local");
    });

    renderWithI18n(<AssistantChatPanel onClose={() => {}} />);
    fireEvent.click(screen.getByRole("button", { name: "What is my net worth?" }));

    await waitFor(() => expect(screen.getByText(/no pace to go by/i)).toBeInTheDocument());
    expect(screen.queryByText(/in about/i)).toBeNull();
  });

  it("says what every recurring expense comes to when no thing is named, with its rows (#2010)", async () => {
    // "How much are my recurring bills?" is `recurring_cost` with no entity: the sentence for one
    // named item read "Your  costs about …", and its breakdown was not drawn.
    streamSpy.mockImplementation(async (_m: unknown, _l: unknown, h: StreamHandlers) => {
      h.onAnswer({
        understood: true,
        intent: "recurring_cost",
        entity: null,
        period_label: "this_month",
        date_from: null,
        date_to: null,
        value: 915.99,
        currency: "EUR",
        rows: [
          { label: "Rent", amount: 900, key: null, unit: null },
          { label: "Netflix", amount: 15.99, key: null, unit: null },
        ],
        source: "local",
      });
      h.onDone("local");
    });

    renderWithI18n(<AssistantChatPanel onClose={() => {}} />);
    fireEvent.click(screen.getByRole("button", { name: "What is my net worth?" }));

    expect(
      await screen.findByText(/fixed costs and subscriptions come to about .*916 per month/),
    ).toBeInTheDocument();
    expect(screen.getByText("Rent")).toBeInTheDocument();
    expect(screen.queryByText(/Your\s+costs about/)).toBeNull();
  });

  it("draws a dash, not 0%, for a savings rate with no income (#2010)", async () => {
    streamSpy.mockImplementation(async (_m: unknown, _l: unknown, h: StreamHandlers) => {
      h.onAnswer({
        understood: true,
        intent: "savings_rate",
        entity: null,
        period_label: "this_month",
        date_from: null,
        date_to: null,
        value: null,
        currency: "EUR",
        rows: [],
        source: "local",
        unconvertible_currencies: [],
      });
      h.onDone("local");
    });

    renderWithI18n(<AssistantChatPanel onClose={() => {}} />);
    fireEvent.click(screen.getByRole("button", { name: "What is my net worth?" }));

    expect(await screen.findByText(/You're saving — of your income/)).toBeInTheDocument();
    expect(screen.queryByText(/0%/)).toBeNull();
  });

  it("names the remembered facts and the month's summary among what a provider receives (#1723)", async () => {
    // Every turn to a cloud provider carries up to 30 remembered facts and a short snapshot of
    // the month (`assistant_agent._prepare`); the list that says what it "only receives" names both.
    Object.assign(status, { llm_enabled: true, provider: "anthropic" });
    renderWithI18n(<AssistantChatPanel onClose={() => {}} />);
    fireEvent.click(screen.getByRole("button", { name: "What's sent" }));

    expect(await screen.findByText(/up to 30 facts it remembers about you/)).toBeInTheDocument();
    expect(screen.getByText(/a short summary of this month/i)).toBeInTheDocument();
  });

  it("says a count of recurring payments as a count of both tabs, not an amount (#2116)", async () => {
    streamSpy.mockImplementation(async (_m: unknown, _l: unknown, h: StreamHandlers) => {
      h.onAnswer({
        understood: true,
        intent: "recurring_expense_count",
        entity: null,
        period_label: "this_month",
        date_from: null,
        date_to: null,
        value: 2,
        currency: "EUR",
        rows: [],
        source: "local",
      });
      h.onDone("local");
    });

    renderWithI18n(<AssistantChatPanel onClose={() => {}} />);
    fireEvent.click(screen.getByRole("button", { name: "What is my net worth?" }));

    expect(
      await screen.findByText(
        "You have 2 active recurring payments: fixed costs and subscriptions together.",
      ),
    ).toBeInTheDocument();
  });

  it("says there is no full previous month yet instead of an empty heading (#2168)", async () => {
    // A withheld biggest change (the ledger has no whole month before this one) carries no rows
    // and no currency, and showed "Your biggest changes vs the previous month:" over nothing.
    streamSpy.mockImplementation(async (_m: unknown, _l: unknown, h: StreamHandlers) => {
      h.onAnswer({
        understood: true,
        intent: "biggest_change",
        entity: null,
        period_label: "this_month",
        date_from: null,
        date_to: null,
        value: null,
        currency: "EUR",
        rows: [],
        source: "local",
        unconvertible_currencies: [],
      });
      h.onDone("local");
    });

    renderWithI18n(<AssistantChatPanel onClose={() => {}} />);
    fireEvent.click(screen.getByRole("button", { name: "What is my net worth?" }));

    expect(
      await screen.findByText(
        "I can't name your biggest changes yet: your transactions don't cover a full previous month to compare with.",
      ),
    ).toBeInTheDocument();
    expect(screen.queryByText(/Your biggest changes vs the previous month/)).toBeNull();
  });

  it.each([
    ["transaction_count", 1, "You made 1 transaction this month."],
    ["merchant_count", 1, "You paid 1 merchant this month."],
    ["recurring_count", 1, "You have 1 active subscription."],
    ["recurring_count", 3, "You have 3 active subscriptions."],
    [
      "recurring_expense_count",
      1,
      "You have 1 active recurring payment: fixed costs and subscriptions together.",
    ],
  ])("says a count of one in the singular (#2147): %s %d", async (intent, value, sentence) => {
    // "You have 1 active subscriptions": the two count sentences had no singular.
    streamSpy.mockImplementation(async (_m: unknown, _l: unknown, h: StreamHandlers) => {
      h.onAnswer({
        understood: true,
        intent,
        entity: null,
        period_label: "this_month",
        date_from: null,
        date_to: null,
        value,
        currency: "EUR",
        rows: [],
        source: "local",
      });
      h.onDone("local");
    });

    renderWithI18n(<AssistantChatPanel onClose={() => {}} />);
    fireEvent.click(screen.getByRole("button", { name: "What is my net worth?" }));

    expect(await screen.findByText(sentence)).toBeInTheDocument();
  });
});
