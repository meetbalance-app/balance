import { renderWithI18n as render, screen, waitFor } from "@/test/render";
import { within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import * as useApi from "@/hooks/use-api";
import { BudgetsAssignBar } from "./budgets-assign-bar";
import { ApiError } from "@/lib/api";
import { answerFetches, NO_ANSWER } from "@/test/network-brake";

// What its screens fetch beyond this file's mocks, answered by nothing, as in CI (#1907).
beforeEach(() => answerFetches({ "/api/v1/preferences/categorize.recent": NO_ANSWER }));

/**
 * Her §5 assign bar, and every case here is about the VERB rather than the layout.
 *
 * The board this replaces asked the reader to type the sign: `Adjust (+/-)` with "-40" in the
 * amount field was how you took money back out of an envelope. Her three verbs each carry their own
 * direction and the amount is always positive, so the cases below are pairs the two readings would
 * answer differently — "take back 40" must reach the endpoint as MINUS forty, and the undo must
 * reach it as plus forty.
 */
/* PARTIAL, and the reason is worth a line: `@/test/render` wraps every render in the real
   `UndoToastProvider`, so a whole-module factory that returns only `useUndoToast` takes the
   provider away and every case in the file dies on the wrapper instead of on its own assertion. */
const showUndo = vi.fn();
vi.mock("@/components/ui/undo-toast", async (importOriginal) => ({
  ...((await importOriginal()) as object),
  useUndoToast: () => showUndo,
}));

vi.mock("@/hooks/use-api", () => ({
  useBudgetEnvelopes: vi.fn(),
  useAllocateEnvelopeBudget: vi.fn(),
  useAdjustEnvelopeBudget: vi.fn(),
  useMoveEnvelopeBudget: vi.fn(),
  useCategoryName: vi.fn(),
  useCategories: vi.fn(),
}));

/* The envelope pickers are the one category picker (her answer A1 of 24 September 2026), which
   counts its rows when it opens and holds the create mutation: both must exist, neither is asked. */
vi.mock("@/hooks/queries/categories", () => ({
  useCategoryName: () => (_id: string, fallback: string) => fallback,
  useCreateCategory: () => ({ mutateAsync: vi.fn(), isPending: false }),
  useCategoryUsage: () => ({ data: undefined }),
}));

let allocate: ReturnType<typeof vi.fn>;
let adjust: ReturnType<typeof vi.fn>;
let move: ReturnType<typeof vi.fn>;

function board(options: { openCount?: number; items?: { id: string; name: string }[] } = {}) {
  const items = options.items ?? [
    { id: "cat_clothing", name: "Clothing" },
    { id: "cat_groceries", name: "Groceries" },
  ];
  vi.mocked(useApi.useBudgetEnvelopes).mockReturnValue({
    data: {
      items: items.map((item) => ({ category_id: item.id, category_name: item.name })),
      open_count: options.openCount ?? items.length,
    },
    isLoading: false,
  } as unknown as ReturnType<typeof useApi.useBudgetEnvelopes>);
}

beforeEach(() => {
  vi.clearAllMocks();
  allocate = vi.fn().mockResolvedValue({});
  adjust = vi.fn().mockResolvedValue({});
  move = vi.fn().mockResolvedValue({});
  vi.mocked(useApi.useAllocateEnvelopeBudget).mockReturnValue({
    mutateAsync: allocate,
    isPending: false,
  } as never);
  vi.mocked(useApi.useAdjustEnvelopeBudget).mockReturnValue({
    mutateAsync: adjust,
    isPending: false,
  } as never);
  vi.mocked(useApi.useMoveEnvelopeBudget).mockReturnValue({
    mutateAsync: move,
    isPending: false,
  } as never);
  vi.mocked(useApi.useCategoryName).mockReturnValue(
    ((_id: string, stored: string) => stored) as never,
  );
  board();
  vi.mocked(useApi.useCategories).mockReturnValue({
    data: [
      { id: "cat_clothing", name: "Clothing", parent_id: null, is_archived: false },
      { id: "cat_groceries", name: "Groceries", parent_id: null, is_archived: false },
      // A category that is not an envelope: the board has no row for it.
      { id: "cat_living", name: "Living", parent_id: null, is_archived: false },
    ],
  } as unknown as ReturnType<typeof useApi.useCategories>);
  window.localStorage.clear();
});

/** Radix's select is a listbox in a portal; picking by its option text is the reader's own path. */
async function choose(user: ReturnType<typeof userEvent.setup>, trigger: string, option: string) {
  await user.click(screen.getByRole("combobox", { name: new RegExp(trigger, "i") }));
  await user.click(await screen.findByRole("option", { name: new RegExp(`^${option}$`, "i") }));
}

/** Her answer A1: an envelope is chosen in the one category picker, by the row's own name. */
async function pick(user: ReturnType<typeof userEvent.setup>, trigger: string, row: string) {
  await user.click(screen.getByRole("button", { name: new RegExp(trigger, "i") }));
  const dialog = await screen.findByRole("dialog", { name: /choose a category/i });
  await user.click(within(dialog).getByRole("button", { name: row }));
}

const rowsOf = (dialog: HTMLElement) =>
  within(dialog)
    .getAllByRole("button")
    .map((row) => row.textContent);

async function fillAmount(user: ReturnType<typeof userEvent.setup>, value: string) {
  await user.type(screen.getByRole("textbox", { name: /amount/i }), value);
}

describe("her assign bar", () => {
  it("assigns a positive amount and offers the way back", async () => {
    const user = userEvent.setup();
    render(<BudgetsAssignBar monthKey="2026-09" />);

    await fillAmount(user, "40");
    await user.click(screen.getByRole("button", { name: /apply/i }));

    await waitFor(() =>
      expect(allocate).toHaveBeenCalledWith({
        month_key: "2026-09",
        category_id: "cat_clothing",
        amount: 40,
        notes: null,
      }),
    );
    const pill = showUndo.mock.calls.at(-1)![0];
    expect(pill.message).toContain("Clothing");
    pill.onUndo();
    expect(adjust).toHaveBeenCalledWith({
      month_key: "2026-09",
      category_id: "cat_clothing",
      amount: -40,
      notes: null,
    });
  });

  it("sends TAKE BACK as a negative adjustment, which the reader never types", async () => {
    const user = userEvent.setup();
    render(<BudgetsAssignBar monthKey="2026-09" />);

    await choose(user, "what", "Take back");
    await fillAmount(user, "40");
    await user.click(screen.getByRole("button", { name: /apply/i }));

    await waitFor(() => expect(adjust).toHaveBeenCalled());
    expect(adjust).toHaveBeenCalledWith({
      month_key: "2026-09",
      category_id: "cat_clothing",
      amount: -40,
      notes: null,
    });
    // ...and back the other way, which is the half a "did it call the endpoint" test would miss.
    showUndo.mock.calls.at(-1)![0].onUndo();
    expect(allocate).toHaveBeenCalledWith({
      month_key: "2026-09",
      category_id: "cat_clothing",
      amount: 40,
      notes: null,
    });
  });

  it("shows the receiving envelope only for a move, and leaves the giver out of it", async () => {
    const user = userEvent.setup();
    render(<BudgetsAssignBar monthKey="2026-09" />);

    expect(screen.queryByRole("button", { name: /^to$/i })).toBeNull();
    await choose(user, "what", "Move to");

    await user.click(screen.getByRole("button", { name: /^to$/i }));
    const options = rowsOf(await screen.findByRole("dialog", { name: /choose a category/i }));
    expect(options).toContain("Groceries");
    expect(options).not.toContain("Clothing");
  });

  it("is the one category picker, offering only the envelopes and making none — her A1", async () => {
    const user = userEvent.setup();
    render(<BudgetsAssignBar monthKey="2026-09" />);

    await user.click(screen.getByRole("button", { name: "Envelope" }));
    const dialog = await screen.findByRole("dialog", { name: /choose a category/i });

    expect(rowsOf(dialog)).toEqual(expect.arrayContaining(["Clothing", "Groceries"]));
    expect(rowsOf(dialog)).not.toContain("Living");
    await user.type(within(dialog).getByRole("textbox"), "Holidays");
    expect(within(dialog).queryByRole("button", { name: /new category/i })).toBeNull();
  });

  it("moves between two envelopes, and the undo moves it straight back", async () => {
    const user = userEvent.setup();
    render(<BudgetsAssignBar monthKey="2026-09" />);

    await choose(user, "what", "Move to");
    await pick(user, "^to$", "Groceries");
    await fillAmount(user, "25");
    await user.click(screen.getByRole("button", { name: /apply/i }));

    await waitFor(() =>
      expect(move).toHaveBeenCalledWith({
        month_key: "2026-09",
        from_category_id: "cat_clothing",
        to_category_id: "cat_groceries",
        amount: 25,
        notes: null,
      }),
    );
    showUndo.mock.calls.at(-1)![0].onUndo();
    expect(move).toHaveBeenLastCalledWith({
      month_key: "2026-09",
      from_category_id: "cat_groceries",
      to_category_id: "cat_clothing",
      amount: 25,
      notes: null,
    });
  });

  it("refuses a move with no receiving envelope rather than posting half of one", async () => {
    const user = userEvent.setup();
    render(<BudgetsAssignBar monthKey="2026-09" />);

    await choose(user, "what", "Move to");
    await fillAmount(user, "25");
    await user.click(screen.getByRole("button", { name: /apply/i }));

    expect(await screen.findByRole("alert")).toBeInTheDocument();
    expect(move).not.toHaveBeenCalled();
  });

  it("refuses an amount that is not one, so nothing is posted on an empty field", async () => {
    const user = userEvent.setup();
    render(<BudgetsAssignBar monthKey="2026-09" />);

    await user.click(screen.getByRole("button", { name: /apply/i }));

    expect(await screen.findByRole("alert")).toBeInTheDocument();
    expect(allocate).not.toHaveBeenCalled();
  });

  it("takes a comma for a decimal point, because that is how half of Europe types money", async () => {
    const user = userEvent.setup();
    render(<BudgetsAssignBar monthKey="2026-09" />);

    await fillAmount(user, "12,50");
    await user.click(screen.getByRole("button", { name: /apply/i }));

    await waitFor(() => expect(allocate).toHaveBeenCalled());
    expect(allocate.mock.calls[0]![0].amount).toBeCloseTo(12.5, 2);
  });

  it("stays on the screen in a month whose envelopes are all closed", () => {
    /* HER §9 TURNED THIS ROUND, point 2 in her own words: *"De toewijsbalk blijft staan in een
       voorbije maand. Hij was daar weg omdat er niets te wijzigen was; nu is er wel wat te
       wijzigen."* This assertion used to be `toBeEmptyDOMElement`, and the reason was sound while
       it held — the endpoint refused a posting on a closed envelope, so a filled-in bar was a door
       onto a 422. A past month is fully editable now, so the form is the point rather than the
       problem. */
    board({ openCount: 0 });
    const { container } = render(<BudgetsAssignBar monthKey="2026-08" />);

    expect(container).not.toBeEmptyDOMElement();
    expect(screen.getByRole("button", { name: /apply/i })).toBeEnabled();
  });

  it("is on the screen in a month that simply has no envelopes yet", () => {
    board({ openCount: 0, items: [] });
    const { container } = render(<BudgetsAssignBar monthKey="2026-09" />);

    // An empty month reads as `open_count === 0` too, and it is not closed — it is empty. Hiding
    // the bar there would take the one control that could fill it.
    expect(container).not.toBeEmptyDOMElement();
  });

  it("says a posting did not land rather than leaving the field looking applied", async () => {
    allocate.mockRejectedValueOnce(new Error("nope"));
    const user = userEvent.setup();
    render(<BudgetsAssignBar monthKey="2026-09" />);

    await fillAmount(user, "40");
    await user.click(screen.getByRole("button", { name: /apply/i }));

    const alert = await screen.findByRole("alert");
    expect(alert.textContent).toMatch(/did not go through/i);
  });
});

/* THE BOARD'S REFUSAL SAYS WHY (#2227, item 2). Assigning to an envelope the month's board does not
   show, or adding a row to a closed month, is refused with a code beside the server's English
   sentence; the bar showed its generic line for every one, and its undo said nothing at all. */
describe("a posting the board refuses", () => {
  const refusal = (code: string) => new ApiError(422, "'Shoes' is not on the board", code);

  it("names the group that carries the budget, not the generic line", async () => {
    allocate.mockRejectedValueOnce(refusal("budgets.off_board.group_budgeted"));
    const user = userEvent.setup();
    render(<BudgetsAssignBar monthKey="2026-09" />);

    await fillAmount(user, "40");
    await user.click(screen.getByRole("button", { name: /apply/i }));

    const alert = await screen.findByRole("alert");
    expect(alert.textContent).toMatch(/assign to the group instead/i);
    expect(alert.textContent).not.toMatch(/did not go through/i);
    expect(showUndo).not.toHaveBeenCalled();
  });

  it("names a closed month", async () => {
    board({ openCount: 0 });
    allocate.mockRejectedValueOnce(refusal("budgets.month_closed"));
    const user = userEvent.setup();
    render(<BudgetsAssignBar monthKey="2026-08" />);

    await fillAmount(user, "40");
    await user.click(screen.getByRole("button", { name: /apply/i }));

    expect((await screen.findByRole("alert")).textContent).toMatch(/this month is closed/i);
  });

  it("says why when the undo of a take-back is refused", async () => {
    const user = userEvent.setup();
    render(<BudgetsAssignBar monthKey="2026-09" />);

    await choose(user, "what", "Take back");
    await fillAmount(user, "40");
    await user.click(screen.getByRole("button", { name: /apply/i }));
    await waitFor(() => expect(showUndo).toHaveBeenCalled());

    allocate.mockRejectedValueOnce(refusal("budgets.off_board.no_budget"));
    showUndo.mock.calls.at(-1)![0].onUndo();

    expect((await screen.findByRole("alert")).textContent).toMatch(/has no budget/i);
  });
});
