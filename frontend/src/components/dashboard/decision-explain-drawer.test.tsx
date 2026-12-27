/**
 * THE EXPLANATION IS IN THE READER'S WORDS (#1313). The drawer printed a confidence
 * percentage and a bar, the category's `cat_*` id, the transaction id twice, and the policy id when
 * a version had no label; it named stages in hard-coded English ("Bank MCC code") or by their
 * internal name, and reasons by their code with the underscores taken out; and a row the engine
 * held back read "Hard rule" while it waited in Uncategorised. Each of those is held here.
 */
import type { ReactNode } from "react";

import { renderWithI18n as render, screen } from "@/test/render";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { DecisionExplainResponse } from "@/lib/types";

// Render motion elements as plain tags so the drawer mounts synchronously.
vi.mock("framer-motion", async () => {
  const React = await import("react");
  const motion = new Proxy(
    {},
    {
      get: (_target, key) => {
        const tag = typeof key === "string" ? key : "div";
        return ({ children, ...props }: { children?: ReactNode; [key: string]: unknown }) =>
          React.createElement(tag, props, children);
      },
    },
  );
  return { AnimatePresence: ({ children }: { children: ReactNode }) => <>{children}</>, motion };
});

const mocks = vi.hoisted(() => ({ data: null as DecisionExplainResponse | null }));

vi.mock("@/hooks/use-api", () => ({
  useCategorizationExplain: () => ({
    data: mocks.data,
    isLoading: false,
    isError: false,
    refetch: vi.fn(),
  }),
  useCategories: () => ({ data: [{ id: "cat_groceries", name: "Groceries" }] }),
  useCategoryName: () => (_id: string, fallback: string) => fallback,
}));

import { DecisionExplainDrawer } from "./decision-explain-drawer";

const DECISION: DecisionExplainResponse = {
  transaction_id: "txn_8f3a91",
  selected_stage: "dictionary",
  category_id: "cat_groceries",
  confidence: 0.92,
  policy_version_id: "pol_7c2e",
  policy_version_label: null,
  decided_at: "2026-09-20T08:00:00Z",
  stage_trace: [
    {
      stage: "rule",
      matched: false,
      category_id: null,
      source: null,
      confidence: null,
      detail: { reason: "no_rule_match" },
    },
    {
      stage: "description",
      matched: false,
      category_id: null,
      source: null,
      confidence: null,
      detail: { reason: "no_description_hint" },
    },
    {
      stage: "dictionary",
      matched: true,
      category_id: "cat_groceries",
      source: "dictionary",
      confidence: 0.92,
      detail: null,
    },
  ],
};

beforeEach(() => {
  mocks.data = DECISION;
});

function panel(waiting?: boolean): HTMLElement {
  const { container } = render(
    <DecisionExplainDrawer open transactionId="txn_8f3a91" waiting={waiting} onClose={vi.fn()} />,
  );
  return container.querySelector("aside") as HTMLElement;
}

describe("the category explanation", () => {
  it("shows no percentage and no id, and the category by its name", () => {
    const text = panel().textContent ?? "";

    expect(text).not.toContain("%");
    expect(text).not.toContain("txn_8f3a91");
    expect(text).not.toContain("cat_groceries");
    expect(text).not.toContain("pol_7c2e");
    expect(text).toContain("Groceries");
  });

  it("names every step and every reason in words, never in code", () => {
    const text = panel().textContent ?? "";

    expect(screen.getByText("Words in the description")).toBeInTheDocument();
    expect(screen.getByText("None of your rules matched")).toBeInTheDocument();
    expect(text).not.toMatch(/_|no rule match|Bank MCC/);
  });

  it("says a held row waits, and calls its category a proposal", () => {
    mocks.data = {
      ...DECISION,
      selected_stage: "txn_code",
      stage_trace: [
        {
          stage: "txn_code",
          matched: true,
          category_id: "cat_groceries",
          source: "txn_code",
          confidence: 0.9,
          detail: null,
        },
      ],
    };
    panel(true);

    expect(screen.getByText("Waiting for you")).toBeInTheDocument();
    expect(screen.getByText("Proposed category")).toBeInTheDocument();
    expect(screen.queryByText("Hard rule")).toBeNull();
  });

  it("does not print the engine's policy version (#1590)", () => {
    // "v1-default" named the engine's own bookkeeping, and no screen changes the policy any more.
    mocks.data = { ...DECISION, policy_version_label: "v1-default" };
    const text = panel().textContent ?? "";

    expect(text).not.toContain("v1-default");
    expect(text).not.toContain("Policy");
  });

  it("names a rule Balance ships as Balance's, not the reader's (#1925)", () => {
    const rule = (detail: Record<string, unknown>) => ({
      stage: "rule",
      matched: true,
      category_id: "cat_groceries",
      source: "rule",
      confidence: 0.95,
      detail,
    });
    mocks.data = {
      ...DECISION,
      selected_stage: "rule",
      stage_trace: [rule({ rule_id: 1, match_field: "counterparty_name", shipped: "jumbo" })],
    };
    panel(true);

    expect(screen.getByText("One of Balance's built-in rules matched")).toBeInTheDocument();
    expect(screen.queryByText("One of your rules matched")).toBeNull();
  });

  it("still calls the reader's own rule theirs", () => {
    mocks.data = {
      ...DECISION,
      selected_stage: "rule",
      stage_trace: [
        {
          stage: "rule",
          matched: true,
          category_id: "cat_groceries",
          source: "rule",
          confidence: 0.95,
          detail: { rule_id: 2, match_field: "counterparty_name" },
        },
      ],
    };
    panel();

    expect(screen.getByText("One of your rules matched")).toBeInTheDocument();
  });

  it("calls the model's answer a proposal, never a filing (#1982)", () => {
    // Since the cut of #1310 the model files nothing: its answer waits as a proposal. One under
    // its bar is still the picker's suggestion, but Questions does not offer it.
    mocks.data = {
      ...DECISION,
      selected_stage: "ml",
      stage_trace: [
        {
          stage: "ml",
          matched: false,
          category_id: null,
          source: null,
          confidence: 0.41,
          detail: { reason: "below_threshold" },
        },
      ],
    };
    panel(true);

    expect(screen.getAllByText("Model's proposal")).toHaveLength(2);
    expect(
      screen.getByText(
        "The model's answer was under its confidence bar, so it is not offered on Questions",
      ),
    ).toBeInTheDocument();
  });
});
