import { renderWithI18n as render, screen, fireEvent } from "@/test/render";
import { describe, expect, it, vi } from "vitest";
import type { CategoryRead, RuleRead } from "@/lib/types";

/**
 * HER 1a/1b/2a OF 18 SEPTEMBER 2026, and her answer of the 19th with the fourth case.
 *
 * The form stood permanently open beside the list and took a third of the page to show empty
 * fields; three of eighteen patterns were cut off because of it. Now the form is closed until
 * asked for, opens at the top of the list (new) or on the rule's own row (edit), and the list
 * stays visible under it. The priority is a band head instead of a column: eighteen figures
 * with four values are four bands. A rule on an IBAN carries the party behind the number.
 */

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
    ...partial,
  };
}

const RULES: RuleRead[] = [
  rule({ id: 1, pattern: "(?i)hypotheek|mortgage", match_field: "description", priority: 110 }),
  rule({ id: 2, pattern: "(?i)acme.corp|werkgever", priority: 110, is_active: false }),
  rule({ id: 3, pattern: "(?i)netflix", priority: 105 }),
  rule({ id: 4, pattern: "(?i)albert.heijn|jumbo", priority: 100 }),
  // 2a — the four cases.
  rule({
    id: 5,
    pattern: "NL44RABO0123456789",
    match_field: "counterparty_iban",
    priority: 100,
    single_iban: true,
    counterparty_name: "Voorbeeld Lease",
  }),
  rule({
    id: 6,
    pattern: "NL20INGB0001234567",
    match_field: "counterparty_iban",
    priority: 100,
    single_iban: true,
    counterparty_name: null,
  }),
  rule({
    id: 7,
    pattern: "(?i)NL44RABO0123456789|NL91ABNA0417164300",
    match_field: "counterparty_iban",
    priority: 100,
    single_iban: false,
    counterparty_name: null,
  }),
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

vi.mock("@/hooks/use-api", async (importOriginal) => {
  const stub = () => ({ data: undefined, isLoading: false, isPending: false, mutate: vi.fn() });
  const actual = (await importOriginal()) as Record<string, unknown>;
  return {
    ...Object.fromEntries(Object.keys(actual).map((name) => [name, vi.fn(stub)])),
    useRules: () => ({ data: RULES, isLoading: false }),
    useCategories: () => ({ data: CATS, isLoading: false }),
    useCategoryName: () => (_id: string, fallback: string) => fallback,
    useCreateRule: () => ({ mutateAsync: vi.fn(), mutate: vi.fn(), isPending: false }),
    useUpdateRule: () => ({ mutateAsync: vi.fn(), mutate: vi.fn(), isPending: false }),
    useDeleteRule: () => ({ mutate: vi.fn(), isPending: false }),
    useTestRule: () => ({ mutateAsync: vi.fn(), mutate: vi.fn(), isPending: false }),
  };
});

import { RulesSection } from "./rules-section";

function row(id: number): HTMLElement {
  const el = document.querySelector(`[data-rule-row="${id}"]`);
  if (!el) throw new Error(`no row for ${id}`);
  return el as HTMLElement;
}

describe("the rules list — bands, a closed form, the name beside an IBAN", () => {
  it("groups the rules in bands by priority, the top band saying it beats the rest", () => {
    render(<RulesSection />);
    const bands = Array.from(document.querySelectorAll("[data-rule-band]")).map((b) =>
      b.getAttribute("data-rule-band"),
    );
    expect(bands).toEqual(["110", "105", "100"]);
    const top = document.querySelector('[data-rule-band="110"]')!;
    expect(top.textContent).toContain("beats everything below");
    expect(top.textContent).toContain("2 rules");
    expect(document.querySelector('[data-rule-band="105"]')!.textContent).toContain("1 rule");
    expect(document.querySelector('[data-rule-band="105"]')!.textContent).not.toContain(
      "beats everything below",
    );
    // No column head over a column that is now a band head.
    expect(screen.queryByText("Prio")).toBeNull();
  });

  it("names the field as a word and marks only the rule that is off", () => {
    render(<RulesSection />);
    expect(row(1).textContent).toContain("Description");
    expect(row(3).textContent).toContain("Counterparty");
    expect(row(2).textContent).toContain("off");
    expect(row(1).textContent).not.toContain("off");
    expect(row(3).textContent).not.toContain("on");
  });

  it("keeps the form closed, opens it at the top on New rule at priority 100, and closes it on Escape", () => {
    render(<RulesSection />);
    expect(document.querySelector("[data-rule-form]")).toBeNull();
    fireEvent.click(screen.getByText("New rule"));
    const form = document.querySelector('[data-rule-form="new"]')!;
    expect(form).not.toBeNull();
    // At the top: the form precedes the first band.
    const top = document.querySelector('[data-rule-band="110"]')!;
    expect(form.compareDocumentPosition(top) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect((screen.getByLabelText("Priority") as HTMLInputElement).value).toBe("100");
    expect(form.textContent).toContain("Nothing tried yet. Type a pattern, or press Test.");
    // The list is still there under it.
    expect(document.querySelectorAll("[data-rule-row]")).toHaveLength(7);
    fireEvent.keyDown(document, { key: "Escape" });
    expect(document.querySelector("[data-rule-form]")).toBeNull();
  });

  it("opens an existing rule on its own row, with its fields filled", () => {
    render(<RulesSection />);
    fireEvent.click(row(4));
    const form = document.querySelector('[data-rule-form="4"]')!;
    expect(form).not.toBeNull();
    expect(document.querySelector('[data-rule-row="4"]')).toBeNull();
    expect((screen.getByLabelText("Pattern") as HTMLInputElement).value).toBe(
      "(?i)albert.heijn|jumbo",
    );
    // Inside its band, not at the top.
    expect(document.querySelector('[data-rule-band="100"] [data-rule-form="4"]')).not.toBeNull();
    // One at a time: opening another closes it.
    fireEvent.click(row(3));
    expect(document.querySelector('[data-rule-form="4"]')).toBeNull();
    expect(document.querySelector('[data-rule-form="3"]')).not.toBeNull();
  });

  it("puts the party before the number on an IBAN rule — and says the right thing in each of the four cases", () => {
    render(<RulesSection />);
    // (1) the ledger knows the party: name in the reading ink, number behind it.
    expect(row(5).textContent).toContain("Voorbeeld Lease");
    expect(row(5).textContent).toContain("NL44RABO0123456789");
    expect(row(5).textContent!.indexOf("Voorbeeld Lease")).toBeLessThan(
      row(5).textContent!.indexOf("NL44RABO0123456789"),
    );
    // (3) Balance looked and found nothing: the number leads, one quiet line says so.
    expect(row(6).textContent).toContain("NL20INGB0001234567");
    expect(row(6).textContent).toContain("no transaction with this number yet");
    // (4) more than one number: the pattern, and nothing said.
    expect(row(7).textContent).toContain("(?i)NL44RABO0123456789|NL91ABNA0417164300");
    expect(row(7).textContent).not.toContain("no transaction with this number yet");
    expect(row(7).textContent).not.toContain("Voorbeeld Lease");
  });

  it("speaks plain words — a pattern, and the higher number going first — with regex only on the field's explanation (#1313)", () => {
    render(<RulesSection />);
    expect(screen.getByText(/^Your own rules go first/)).toBeTruthy();
    // "Priority bands" was the jargon the audit named (#1313): drawn as bands, never named.
    expect(document.body.textContent).not.toMatch(/\bband\b/i);
    fireEvent.click(screen.getByText("New rule"));
    const form = document.querySelector('[data-rule-form="new"]')!;
    const pattern = screen.getByLabelText("Pattern") as HTMLInputElement;
    expect(pattern.placeholder).toBe("what to look for");
    expect(form.textContent).not.toMatch(/regex/i);
    // Kept for the reader who knows the word, and for the settings search that must still find it.
    expect(pattern.title).toContain("(regex)");
  });

  it("opens the rule a link names, `?rule=<id>`, as its form — and drops the address after (#1889)", () => {
    window.history.replaceState({}, "", "/settings/rules?rule=3");
    render(<RulesSection />);
    const form = document.querySelector('[data-rule-form="3"]');
    expect(form).not.toBeNull();
    expect((screen.getByLabelText("Pattern") as HTMLInputElement).value).toBe("(?i)netflix");
    expect(window.location.search).toBe("");
  });
});
