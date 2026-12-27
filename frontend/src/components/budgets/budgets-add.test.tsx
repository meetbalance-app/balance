import { renderWithI18n as render, screen, waitFor } from "@/test/render";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import * as useApi from "@/hooks/use-api";
import { BudgetsAdd } from "./budgets-add";
import { answerFetches, NO_ANSWER } from "@/test/network-brake";

// What its screens fetch beyond this file's mocks, answered by nothing, as in CI (#1907).
beforeEach(() => answerFetches({ "/api/v1/preferences/categorize.recent": NO_ANSWER }));

/**
 * Her V4: one button that is a PICKER FIRST and a maker second.
 *
 * Her reasoning is what the cases below pin. A picker alone strands someone on a category that does
 * not exist; a maker alone breeds duplicates, "want niemand onthoudt wat er al bestaat". Since her
 * answer A1 of 24 September 2026 the panel is the one category picker, with its own bottom row for
 * a typed name, and a category that already carries a budget is not offered at all — it is already
 * an envelope on the screen behind the panel.
 */
/* PARTIAL: `@/test/render` wraps every render in the real `UndoToastProvider`. */
const showUndo = vi.fn();
vi.mock("@/components/ui/undo-toast", async (importOriginal) => ({
  ...((await importOriginal()) as object),
  useUndoToast: () => showUndo,
}));

vi.mock("@/hooks/use-api", () => ({
  useBudgetEnvelopes: vi.fn(),
  useCategories: vi.fn(),
  useCategoryName: vi.fn(),
  useCreateCategory: vi.fn(),
  useUpdateCategory: vi.fn(),
}));

let update: ReturnType<typeof vi.fn>;
let create: ReturnType<typeof vi.fn>;

function categories(
  rows: {
    id: string;
    name: string;
    monthly_budget?: number;
    parent_id?: string | null;
    is_archived?: boolean;
    kind?: "income" | "expense";
  }[],
) {
  vi.mocked(useApi.useCategories).mockReturnValue({
    data: rows.map((r) => ({
      id: r.id,
      name: r.name,
      color: null,
      icon: null,
      monthly_budget: r.monthly_budget ?? 0,
      is_system: false,
      is_archived: r.is_archived ?? false,
      parent_id: r.parent_id ?? null,
      kind: r.kind ?? "expense",
    })),
  } as unknown as ReturnType<typeof useApi.useCategories>);
}

function board(items: { category_id: string; suggested_allocation: number }[]) {
  vi.mocked(useApi.useBudgetEnvelopes).mockReturnValue({
    data: { items },
  } as unknown as ReturnType<typeof useApi.useBudgetEnvelopes>);
}

beforeEach(() => {
  vi.clearAllMocks();
  update = vi.fn().mockResolvedValue({});
  create = vi.fn().mockResolvedValue({ id: "cat_new", name: "Childcare" });
  vi.mocked(useApi.useUpdateCategory).mockReturnValue({
    mutateAsync: update,
    isPending: false,
  } as never);
  vi.mocked(useApi.useCreateCategory).mockReturnValue({
    mutateAsync: create,
    isPending: false,
  } as never);
  vi.mocked(useApi.useCategoryName).mockReturnValue(
    ((_id: string, stored: string) => stored) as never,
  );
  categories([
    { id: "cat_clothing", name: "Clothing", monthly_budget: 200 },
    { id: "cat_books", name: "Books" },
    { id: "cat_pets", name: "Pets" },
    { id: "cat_living", name: "Living" },
    { id: "cat_rent", name: "Rent", parent_id: "cat_living" },
    { id: "cat_gone", name: "Gone", is_archived: true },
  ]);
  board([{ category_id: "cat_books", suggested_allocation: 45 }]);
  // The picker keeps a recents shelf; a choice in one case would otherwise draw a row twice in the next.
  window.localStorage.clear();
});

const openEnvelope = async () => {
  const user = userEvent.setup();
  render(<BudgetsAdd monthKey="2026-09" />);
  await user.click(screen.getByRole("button", { name: "+ Envelope" }));
  return user;
};

/** Her second step: the amount box only exists once an envelope has been chosen. */
const amountBox = () => screen.getByRole("textbox", { name: /amount/i });
const confirm = () => screen.getByRole("button", { name: "Make envelope" });

describe("+ Envelope is a picker first", () => {
  it("offers the categories with no budget, and not the ones that already have one", async () => {
    await openEnvelope();

    expect(await screen.findByRole("button", { name: /^Books/ })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /^Pets/ })).toBeInTheDocument();
    // Already an envelope on the board behind this panel.
    expect(screen.queryByRole("button", { name: /^Clothing/ })).toBeNull();
    // A group: it is where envelopes go, and it carries no money of its own. Its child is offered
    // under it, the group a kop above that chooses nothing (her answer C7 of 25 September 2026), so
    // the child's row drops the group's name.
    expect(screen.queryByRole("button", { name: /^Living$/ })).toBeNull();
    expect(screen.queryByRole("button", { name: /Living ›\s?Rent/ })).toBeNull();
    expect(screen.getByRole("button", { name: /^Rent/ })).toBeInTheDocument();
    expect(screen.getByText("Living").closest("[data-kop]")).not.toBeNull();
    expect(screen.queryByRole("button", { name: /^Gone/ })).toBeNull();
  });

  it("does not offer an income category, which is no envelope (#1955)", async () => {
    categories([
      { id: "cat_books", name: "Books" },
      { id: "cat_income", name: "Income", kind: "income" },
      { id: "cat_salary", name: "Salary", parent_id: "cat_income", kind: "income" },
    ]);
    await openEnvelope();

    expect(await screen.findByRole("button", { name: /^Books/ })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /^Salary/ })).toBeNull();
  });

  it("puts a budget on the chosen category, which is what makes it an envelope", async () => {
    const user = await openEnvelope();

    await user.click(await screen.findByRole("button", { name: /^Books/ }));
    /* HER SECOND STEP. Choosing no longer commits; it moves the panel on to one line that says
       what was chosen and asks the amount. Left empty, the suggestion still stands in. */
    await user.click(confirm());

    await waitFor(() =>
      expect(update).toHaveBeenCalledWith({ id: "cat_books", body: { monthly_budget: 45 } }),
    );
    // No budget is no envelope, so that is exactly what pressing undid.
    showUndo.mock.calls.at(-1)![0].onUndo();
    expect(update).toHaveBeenLastCalledWith({ id: "cat_books", body: { monthly_budget: 0 } });
  });

  it("lets a typed amount win over the suggestion", async () => {
    const user = await openEnvelope();

    await user.click(await screen.findByRole("button", { name: /^Books/ }));
    await user.type(amountBox(), "60");
    await user.click(confirm());

    await waitFor(() =>
      expect(update).toHaveBeenCalledWith({ id: "cat_books", body: { monthly_budget: 60 } }),
    );
  });

  it("cannot be confirmed for a category with no suggestion until a number is typed", async () => {
    /* HER V6, TAIL AND ALL, spelled out on 12 September: *"Staat er bedrag, dan is er geen
       voorstel, en dan blijft Envelop maken uit tot er een getal staat. Een leeg veld mag niet
       stil EUR 0 betekenen."* This used to press the button and read the error it produced — a
       weaker guarantee, because it tests that the refusal is EXPLAINED rather than that it is
       impossible. A disabled button cannot lie about what an empty field means. */
    const user = await openEnvelope();

    await user.click(await screen.findByRole("button", { name: /^Pets/ }));
    expect(amountBox()).toHaveAttribute("placeholder", "Amount");
    expect(confirm()).toBeDisabled();

    await user.type(amountBox(), "40");
    expect(confirm()).toBeEnabled();
    await user.click(confirm());

    await waitFor(() =>
      expect(update).toHaveBeenCalledWith({ id: "cat_pets", body: { monthly_budget: 40 } }),
    );
  });

  it("stands the suggestion in the field as grey text, so one press is enough", async () => {
    /* THE OTHER HALF OF THE SAME RULE: *"is er een voorstel, dan staat dat bedrag als grijze tekst
       in het veld, zodat één klik genoeg blijft."* A placeholder that is USED as a value has to be
       a proposal and never a hint — which is why the word only appears where there is nothing to
       propose, and the button is off in exactly that case. */
    const user = await openEnvelope();

    await user.click(await screen.findByRole("button", { name: /^Books/ }));
    const field = amountBox() as HTMLInputElement;

    expect(field.value, "no pre-filled VALUE — her rewritten 'empty on open'").toBe("");
    expect(field.getAttribute("placeholder")).toContain("45");
    expect(confirm(), "a proposal is something to confirm with").toBeEnabled();
  });

  it("offers the picker's own bottom row for a typed name, and makes nothing before the amount", async () => {
    /* HER ANSWER A1: "een naam die niet bestaat, maakt de onderste rij Nieuwe categorie '…'" — the
       offer the picker already has. Like a choice, it moves the panel on to the amount. */
    const user = await openEnvelope();
    expect(screen.queryByRole("button", { name: /new category/i })).toBeNull();

    await user.type(screen.getByRole("textbox"), "Childcare");
    await user.click(await screen.findByRole("button", { name: /new category “Childcare”/i }));

    expect(amountBox()).toBeInTheDocument();
    expect(create).not.toHaveBeenCalled();
  });

  it("makes a real category with the typed amount, and the undo takes it away again", async () => {
    const user = await openEnvelope();

    await user.type(screen.getByRole("textbox"), "Childcare");
    await user.click(await screen.findByRole("button", { name: /new category/i }));
    await user.type(amountBox(), "185");
    await user.click(confirm());

    await waitFor(() =>
      expect(create).toHaveBeenCalledWith({ name: "Childcare", monthly_budget: 185 }),
    );
    showUndo.mock.calls.at(-1)![0].onUndo();
    expect(update).toHaveBeenLastCalledWith({ id: "cat_new", body: { is_archived: true } });
  });

  it("asks for no amount until an envelope has been chosen — her whole decision", async () => {
    /* HER WORDS, and the reason the old shape was wrong: "Twee velden naast elkaar vragen de lezer
       te kiezen tussen twee velden voordat hij weet welke envelop het wordt, en een bedrag is pas
       een vraag als de envelop bekend is — het antwoord op hoeveel hangt af van wat." */
    const user = await openEnvelope();

    expect(screen.queryByRole("textbox", { name: /amount/i })).toBeNull();

    await user.click(await screen.findByRole("button", { name: /^Books/ }));
    expect(amountBox()).toBeInTheDocument();
  });

  it("puts the choice back when the chip's cross is pressed", async () => {
    /* The panel remembers what you picked, and the cross is the way to a different one without
       closing and reopening the whole thing. */
    const user = await openEnvelope();

    await user.click(await screen.findByRole("button", { name: /^Books/ }));
    await user.click(screen.getByRole("button", { name: "Clear" }));

    expect(screen.queryByRole("textbox", { name: /amount/i })).toBeNull();
    expect(await screen.findByRole("button", { name: /^Pets/ })).toBeInTheDocument();
  });

  it("gives the amount field her measures: 32 by 120", async () => {
    /* HER NUMBERS, LITERALLY — "Veld 32 × 120, leeg bij openen, Enter bevestigt." They are the one
       part of this panel that a tidy-up would round to a utility class without anybody noticing,
       so they are asserted rather than trusted. Emptiness is asserted here too; Enter is covered by
       the form's own submit in the cases above. */
    const user = await openEnvelope();

    await user.click(await screen.findByRole("button", { name: /^Books/ }));
    const field = amountBox();

    expect(field.className).toContain("h-[32px]");
    expect(field.className).toContain("w-[120px]");
    expect((field as HTMLInputElement).value, "empty on open, whatever the suggestion is").toBe("");
  });

  it("will not make a category with no amount, which would be a category and not an envelope", async () => {
    /* A NEW CATEGORY NEVER HAS A SUGGESTION — it has no history to suggest from — so this is the
       path where her tail always applies: the field says the word, and the button is off until a
       number is there. */
    const user = await openEnvelope();

    await user.type(screen.getByRole("textbox"), "Childcare");
    await user.click(await screen.findByRole("button", { name: /new category/i }));

    expect(amountBox()).toHaveAttribute("placeholder", "Amount");
    expect(confirm()).toBeDisabled();
    expect(create).not.toHaveBeenCalled();
  });
});

describe("+ Group is the second item under the same button", () => {
  it("makes a parent category with NO budget of its own", async () => {
    const user = await openEnvelope();

    await user.click(screen.getByRole("button", { name: "+ Group" }));
    await user.type(screen.getByRole("textbox", { name: "+ Group" }), "Fixed costs");
    await user.click(screen.getByRole("button", { name: /^add$/i }));

    // A group carrying money would refuse every envelope later moved into it: one budget per branch.
    await waitFor(() => expect(create).toHaveBeenCalledWith({ name: "Fixed costs" }));
  });

  it("says a group needs a name rather than making a nameless one", async () => {
    const user = await openEnvelope();

    await user.click(screen.getByRole("button", { name: "+ Group" }));
    await user.click(screen.getByRole("button", { name: /^add$/i }));

    expect(await screen.findByRole("alert")).toBeInTheDocument();
    expect(create).not.toHaveBeenCalled();
  });
});
