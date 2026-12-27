/**
 * #2025: the rules Balance ships are Balance's, and a save that ran out of time says so.
 *
 * The engine lets every rule of the reader's answer before one Balance ships, whatever the
 * priorities (ADR-0026, the #1925 amendment), while the list ranked all of them by number alone
 * and said "the higher number goes first". Now the list draws the engine's order: the reader's own
 * rules, then Balance's under a heading of their own. And a save whose re-file ran out of time
 * answered "Nothing moved"; the server now says `timed_out`, and so does the card.
 */
import { renderWithI18n as render, screen, fireEvent, waitFor } from "@/test/render";
import { beforeEach, describe, expect, it, vi } from "vitest";
import type { CategoryRead, RuleRead } from "@/lib/types";

function rule(partial: Partial<RuleRead> & { id: number; pattern: string }): RuleRead {
  return {
    match_field: "counterparty_name",
    category_id: "cat_groceries",
    priority: 100,
    is_active: true,
    amount_min: null,
    amount_max: null,
    created_at: "2026-09-01T00:00:00Z",
    updated_at: "2026-09-01T00:00:00Z",
    shipped: false,
    ...partial,
  };
}

const RULES: RuleRead[] = [
  rule({ id: 1, pattern: "albert\\s*heijn|jumbo", priority: 100, shipped: true }),
  rule({ id: 2, pattern: "ovpay|arriva", priority: 80, shipped: true }),
  rule({ id: 11, pattern: "streamco", priority: 50 }),
  rule({ id: 12, pattern: "bakker de vries", priority: 100 }),
];

const CATS: CategoryRead[] = [
  {
    id: "cat_groceries",
    name: "Groceries",
    color: null,
    icon: "cart",
    base_currency: "EUR",
    monthly_budget: 0,
    is_system: false,
  },
];

const createMutateAsync = vi.fn();

vi.mock("@/hooks/use-api", async (importOriginal) => {
  const stub = () => ({ data: undefined, isLoading: false, isPending: false, mutate: vi.fn() });
  const actual = (await importOriginal()) as Record<string, unknown>;
  return {
    ...Object.fromEntries(Object.keys(actual).map((name) => [name, vi.fn(stub)])),
    useRules: () => ({ data: RULES, isLoading: false }),
    useCategories: () => ({ data: CATS, isLoading: false }),
    useCategoryName: () => (_id: string, fallback: string) => fallback,
    useCreateRule: () => ({ mutateAsync: createMutateAsync, mutate: vi.fn(), isPending: false }),
    useUpdateRule: () => ({ mutateAsync: vi.fn(), mutate: vi.fn(), isPending: false }),
    useDeleteRule: () => ({ mutate: vi.fn(), isPending: false }),
    useTestRule: () => ({ mutateAsync: vi.fn(), mutate: vi.fn(), isPending: false }),
  };
});
vi.mock("@/hooks/queries/categories", async (importOriginal) => {
  const actual = (await importOriginal()) as Record<string, unknown>;
  return { ...actual, useCategoryUsage: () => ({ data: undefined }) };
});

import { RulesSection } from "./rules-section";
import { answerFetches, NO_ANSWER } from "@/test/network-brake";

beforeEach(() => answerFetches({ "/api/v1/preferences/categorize.recent": NO_ANSWER }));

beforeEach(() => {
  createMutateAsync.mockReset();
});

function rowOrder(): string[] {
  return Array.from(document.querySelectorAll("[data-rule-row]")).map(
    (el) => el.getAttribute("data-rule-row") ?? "",
  );
}

describe("the rules Balance ships, and a save that ran out of time", () => {
  it("lists the reader's own rules first and Balance's after them, under their own heading", () => {
    render(<RulesSection />);
    expect(rowOrder()).toEqual(["12", "11", "1", "2"]);
    const heading = screen.getByText(/^Balance's rules/);
    const first = document.querySelector('[data-rule-row="1"]')!;
    const own = document.querySelector('[data-rule-row="11"]')!;
    expect(heading.compareDocumentPosition(first) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(heading.compareDocumentPosition(own) & Node.DOCUMENT_POSITION_PRECEDING).toBeTruthy();
    expect(screen.getByText(/^Your own rules go first, then Balance's/)).toBeTruthy();
  });

  it("says a save ran out of time instead of saying nothing moved", async () => {
    createMutateAsync.mockResolvedValue({
      rule: RULES[2],
      matched: 0,
      recategorized: 0,
      timed_out: true,
    });
    const onClose = vi.fn();
    render(
      <RulesSection
        dialog={{
          prefill: { pattern: "streamco", field: "counterparty_name", category: "cat_groceries" },
          onClose,
        }}
      />,
    );
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(onClose).toHaveBeenCalledTimes(1));
    const said = String(onClose.mock.calls[0]![0]);
    expect(said).toMatch(/took too long/);
    expect(said).toMatch(/next sync/);
    expect(said).not.toMatch(/Nothing moved/);
  });
});
