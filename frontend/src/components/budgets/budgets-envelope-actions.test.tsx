import { renderWithI18n as render, screen, waitFor } from "@/test/render";
import { within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import * as useApi from "@/hooks/use-api";
import { BudgetsEnvelopeActions } from "./budgets-envelope-actions";
import { ConfirmProvider } from "@/components/ui/confirm-dialog";
import { DEFAULT_REGION, setInstallationRegion } from "@/lib/installation-region";
import type { BudgetEnvelopeBoard } from "@/lib/types";
import { formatEur } from "@/lib/utils";
import { ApiError } from "@/lib/api";
import { answerFetches, NO_ANSWER } from "@/test/network-brake";

// What its screens fetch beyond this file's mocks, answered by nothing, as in CI (#1907).
beforeEach(() => answerFetches({ "/api/v1/preferences/categorize.recent": NO_ANSWER }));

/**
 * Her §7 action row, and every case is about what a press actually reaches.
 *
 * Four of the five write through `PATCH /categories`, which is the same endpoint with a different
 * field each time — so "it called update" proves nothing. Each case below asserts the FIELD, and
 * the undo that comes back with it: an archive that cannot be un-archived is a delete wearing a
 * pill.
 */
/* PARTIAL: `@/test/render` wraps every render in the real `UndoToastProvider`, so a whole-module
   factory returning only `useUndoToast` takes the provider away and the file dies on the wrapper. */
const showUndo = vi.fn();
/* One case sets `toast.real` and gets the real bar, because the refusal of an undo is only worth
   anything if a reader can see it after the row that raised it has gone (#2227's review). */
const toast = vi.hoisted(() => ({ real: false }));
vi.mock("@/components/ui/undo-toast", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@/components/ui/undo-toast")>();
  return { ...actual, useUndoToast: () => (toast.real ? actual.useUndoToast() : showUndo) };
});
/* THE DIALOG'S ANSWER IS THE TEST'S TO GIVE. No provider is mounted here, and the real context
   answers "no" without one, so every Delete on an envelope that holds money would cancel itself.
   One case sets `dialog.real` and mounts the real provider, because an options object can hold a
   line the real dialog never draws (#2058's review). */
const confirm = vi.fn();
const dialog = vi.hoisted(() => ({ real: false }));
vi.mock("@/components/ui/confirm-dialog", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@/components/ui/confirm-dialog")>();
  return { ...actual, useConfirm: () => (dialog.real ? actual.useConfirm() : confirm) };
});

vi.mock("@/hooks/use-api", () => ({
  useBudgetEnvelopes: vi.fn(),
  useCategories: vi.fn(),
  useCategoryName: vi.fn(),
  useUpdateCategory: vi.fn(),
  useDeleteCategory: vi.fn(),
  useAllocateEnvelopeBudget: vi.fn(),
  useAdjustEnvelopeBudget: vi.fn(),
  useMoveEnvelopeBudget: vi.fn(),
  /* A WHOLE-MODULE FACTORY MUST LIST EVERY EXPORT THE COMPONENT IMPORTS, and it fails on the first
     one missing -- taking the entire file with it, which reads like the component broke rather than
     the mock. This is the fourth time that has bitten in this directory; adding a hook to a
     component is also a change to its tests. */
  useReorderCategories: vi.fn(),
}));

/* The pickers are the one category picker now (her answers A1 and A2 of 24 September 2026), which
   counts its rows when it opens and holds the create mutation: both must exist, neither is asked. */
vi.mock("@/hooks/queries/categories", () => ({
  useCategoryName: () => (_id: string, fallback: string) => fallback,
  useCreateCategory: () => ({ mutateAsync: vi.fn(), isPending: false }),
  useCategoryUsage: () => ({ data: undefined }),
}));

type Row = BudgetEnvelopeBoard["items"][number];

const ROW = {
  envelope_id: "env_clothing",
  month_key: "2026-09",
  category_id: "cat_clothing",
  category_name: "Clothing",
  parent_id: null,
  parent_name: null,
  available_amount: 120,
  budgeted_amount: 200,
  spent_amount: 80,
} as unknown as Row;

let update: ReturnType<typeof vi.fn>;
let remove: ReturnType<typeof vi.fn>;
let allocate: ReturnType<typeof vi.fn>;
let adjust: ReturnType<typeof vi.fn>;
let move: ReturnType<typeof vi.fn>;
let reorder: ReturnType<typeof vi.fn>;

function categories(
  rows: {
    id: string;
    name: string;
    monthly_budget?: number;
    parent_id?: string | null;
    is_shipped?: boolean;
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
      is_archived: false,
      parent_id: r.parent_id ?? null,
      is_shipped: r.is_shipped,
    })),
  } as unknown as ReturnType<typeof useApi.useCategories>);
}

beforeEach(() => {
  vi.clearAllMocks();
  confirm.mockResolvedValue(true);
  update = vi.fn().mockResolvedValue({});
  remove = vi.fn().mockResolvedValue(undefined);
  allocate = vi.fn().mockResolvedValue({});
  adjust = vi.fn().mockResolvedValue({});
  move = vi.fn().mockResolvedValue({});
  reorder = vi.fn().mockResolvedValue(undefined);
  vi.mocked(useApi.useUpdateCategory).mockReturnValue({
    mutateAsync: update,
    isPending: false,
  } as never);
  vi.mocked(useApi.useDeleteCategory).mockReturnValue({
    mutateAsync: remove,
    isPending: false,
  } as never);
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
  vi.mocked(useApi.useReorderCategories).mockReturnValue({
    mutateAsync: reorder,
    isPending: false,
  } as never);
  vi.mocked(useApi.useCategoryName).mockReturnValue(
    ((_id: string, stored: string) => stored) as never,
  );
  vi.mocked(useApi.useBudgetEnvelopes).mockReturnValue({
    data: {
      items: [
        { category_id: "cat_clothing", category_name: "Clothing" },
        { category_id: "cat_groceries", category_name: "Groceries" },
      ],
    },
  } as unknown as ReturnType<typeof useApi.useBudgetEnvelopes>);
  categories([
    { id: "cat_living", name: "Living" },
    { id: "cat_fixed", name: "Fixed costs", monthly_budget: 1200 },
    { id: "cat_fuel", name: "Fuel", parent_id: "cat_transport" },
    { id: "cat_clothing", name: "Clothing" },
    { id: "cat_groceries", name: "Groceries", monthly_budget: 150 },
  ]);
  window.localStorage.clear();
});

const draw = (row: Row = ROW, monthKey = "2026-09") =>
  render(<BudgetsEnvelopeActions row={row} name="Clothing" monthKey={monthKey} />);

/** Her answer A1: a side of the move is chosen in the one category picker, by the row's name. */
async function pick(user: ReturnType<typeof userEvent.setup>, trigger: RegExp, row: string) {
  await user.click(screen.getByRole("button", { name: trigger }));
  const dialog = await screen.findByRole("dialog", { name: /choose a category/i });
  await user.click(within(dialog).getByRole("button", { name: row }));
}

/** The group panel's picker. Its label is the action's own words, so it is told apart by what it
 *  opens. */
const groupPicker = () =>
  screen
    .getAllByRole("button", { name: "To another group" })
    .find((button) => button.getAttribute("aria-haspopup") === "dialog")!;

describe("her five actions", () => {
  it("offers all five, and delete is not coloured — her own correction of 9 September", async () => {
    draw();

    for (const label of ["Move money", "Rename", "To another group", "Put aside", "Delete"]) {
      expect(screen.getByRole("button", { name: label })).toBeInTheDocument();
    }
    /* HER CORRECTION, and this assertion used to say the opposite. Danger ink promises that a
       press cannot be undone; this one archives softly and puts an undo pill under the row, so
       the red was a warning the screen could not keep. Delete stays LAST and keeps the pill —
       both are asserted elsewhere in this file — and it wears the same ink as its four
       neighbours. */
    expect(screen.getByRole("button", { name: "Delete" }).className).not.toContain("expense");
    expect(screen.getByRole("button", { name: "Delete" }).className).toContain(
      "text-text-secondary",
    );
  });

  it("renames the category, and the pill puts the old name back", async () => {
    const user = userEvent.setup();
    draw();

    await user.click(screen.getByRole("button", { name: "Rename" }));
    const field = screen.getByRole("textbox", { name: /rename/i });
    await user.clear(field);
    await user.type(field, "Wardrobe");
    await user.click(screen.getByRole("button", { name: /save/i }));

    await waitFor(() =>
      expect(update).toHaveBeenCalledWith({ id: "cat_clothing", body: { name: "Wardrobe" } }),
    );
    showUndo.mock.calls.at(-1)![0].onUndo();
    expect(update).toHaveBeenLastCalledWith({ id: "cat_clothing", body: { name: "Clothing" } });
  });

  it("does not write an empty name, which would leave a row with nothing to click", async () => {
    const user = userEvent.setup();
    draw();

    await user.click(screen.getByRole("button", { name: "Rename" }));
    await user.clear(screen.getByRole("textbox", { name: /rename/i }));
    await user.click(screen.getByRole("button", { name: /save/i }));

    expect(update).not.toHaveBeenCalled();
  });

  it("offers only groups the move can land in — one budget per branch", async () => {
    const user = userEvent.setup();
    draw();

    await user.click(screen.getByRole("button", { name: "To another group" }));
    await user.click(groupPicker());
    const dialog = await screen.findByRole("dialog", { name: /choose a category/i });
    const options = within(dialog)
      .getAllByRole("button")
      .map((o) => o.textContent);

    // HER GROUP PICKER (answer A2): the upper layer only, as one block.
    expect(within(dialog).getByText("all groups")).toBeInTheDocument();
    expect(options).toContain("Living");
    expect(options).toContain("No group");
    // Carries a budget of its own: the server answers 422, so the door is not offered.
    expect(options).not.toContain("Fixed costs");
    // Already a child — a group is one level deep.
    expect(options).not.toContain("Fuel");
    // Itself.
    expect(options).not.toContain("Clothing");
  });

  it("moves the envelope into a group, and the pill puts it back where it stood", async () => {
    const user = userEvent.setup();
    draw({ ...ROW, parent_id: "cat_old", parent_name: "Old group" } as Row);

    await user.click(screen.getByRole("button", { name: "To another group" }));
    await user.click(groupPicker());
    const dialog = await screen.findByRole("dialog", { name: /choose a category/i });
    await user.click(within(dialog).getByRole("button", { name: "Living" }));

    await waitFor(() =>
      expect(update).toHaveBeenCalledWith({
        id: "cat_clothing",
        body: { parent_id: "cat_living" },
      }),
    );
    showUndo.mock.calls.at(-1)![0].onUndo();
    expect(update).toHaveBeenLastCalledWith({
      id: "cat_clothing",
      body: { parent_id: "cat_old" },
    });
  });

  it("deletes through the archive, and the undo un-archives rather than re-creating", async () => {
    const user = userEvent.setup();
    draw();

    await user.click(screen.getByRole("button", { name: "Delete" }));

    await waitFor(() => expect(remove).toHaveBeenCalledWith("cat_clothing"));
    showUndo.mock.calls.at(-1)![0].onUndo();
    expect(update).toHaveBeenLastCalledWith({
      id: "cat_clothing",
      body: { is_archived: false },
    });
  });

  it("puts the envelope aside and brings it back", async () => {
    const user = userEvent.setup();
    draw();

    await user.click(screen.getByRole("button", { name: "Put aside" }));

    await waitFor(() =>
      expect(update).toHaveBeenCalledWith({
        id: "cat_clothing",
        body: { is_hidden_from_budgets: true },
      }),
    );
    showUndo.mock.calls.at(-1)![0].onUndo();
    expect(update).toHaveBeenLastCalledWith({
      id: "cat_clothing",
      body: { is_hidden_from_budgets: false },
    });
  });
});

/* HER A6 OF 25 SEPTEMBER 2026, "ja, weg — Instellingen heeft gelijk", and the owner's
   decision 5 (#1359). A category Balance ships shows its translated name on every screen, so
   Rename wrote a name nobody would see, and Settings → Categories offers neither Rename nor Delete
   on one. Every other case in this file draws an envelope the API does not mark as shipped: the
   reader's own. */
describe("an envelope Balance ships", () => {
  it("offers neither Rename nor Delete, and keeps what moves it or its money", () => {
    categories([
      { id: "cat_living", name: "Living" },
      { id: "cat_clothing", name: "Clothing", is_shipped: true },
      { id: "cat_groceries", name: "Groceries", monthly_budget: 150 },
    ]);
    draw();

    expect(screen.queryByRole("button", { name: "Rename" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Delete" })).toBeNull();
    // The row closes up around the two it lost: no dot stands where a button went.
    expect(screen.getByRole("button", { name: "Move money" }).parentElement!.textContent).toBe(
      "Move money·To another group·Move up·Move down·Put aside",
    );
  });
});

/* #1257, THE OWNER'S DECISION OF 20 SEPTEMBER 2026, adopting her answer that names this row (§7):
   archiving an envelope that holds money asks first, naming the amount, because that amount goes
   back to Ready to assign. Settings → Categories asked; the board's Delete archived on the spot and
   its pill named no amount (#2058). Everything else is still archived at once with the undo. */
describe("deleting an envelope that holds money", () => {
  it("asks first, naming the amount, and archives nothing before the answer", async () => {
    let answer!: (ok: boolean) => void;
    confirm.mockReturnValueOnce(new Promise<boolean>((resolve) => (answer = resolve)));
    const user = userEvent.setup();
    draw();

    await user.click(screen.getByRole("button", { name: "Delete" }));

    await waitFor(() => expect(confirm).toHaveBeenCalledTimes(1));
    const asked = confirm.mock.calls[0]![0];
    expect(asked.title).toBe("Archive Clothing?");
    expect(asked.detail).toMatch(/disappears from every picker/);
    expect(asked.message).toBe(
      `Clothing holds ${formatEur(120, "row")}. That amount goes back to Ready to assign.`,
    );
    expect(asked.confirmLabel).toBe("Archive");
    // Nothing is lost, so nothing is painted red: the danger tone is a promise this cannot keep.
    expect(asked.tone).toBeUndefined();
    expect(remove).not.toHaveBeenCalled();

    answer(true);
    await waitFor(() => expect(remove).toHaveBeenCalledWith("cat_clothing"));
  });

  it("draws the amount in the real dialog, in the quiet ink, and archives on its button", async () => {
    dialog.real = true;
    try {
      const user = userEvent.setup();
      render(
        <ConfirmProvider>
          <BudgetsEnvelopeActions row={ROW} name="Clothing" monthKey="2026-09" />
        </ConfirmProvider>,
      );

      await user.click(screen.getByRole("button", { name: "Delete" }));

      const open = await screen.findByRole("dialog", { name: "Archive Clothing?" });
      expect(open).toHaveTextContent(/disappears from every picker/);
      const line = within(open).getByText(
        `Clothing holds ${formatEur(120, "row")}. That amount goes back to Ready to assign.`,
      );
      expect(line.className).toContain("text-text-secondary");
      expect(line.className).not.toContain("danger");
      expect(remove).not.toHaveBeenCalled();

      await user.click(within(open).getByRole("button", { name: "Archive" }));
      await waitFor(() => expect(remove).toHaveBeenCalledWith("cat_clothing"));
    } finally {
      dialog.real = false;
    }
  });

  it("archives nothing and says nothing when the reader cancels", async () => {
    confirm.mockResolvedValueOnce(false);
    const user = userEvent.setup();
    draw();

    await user.click(screen.getByRole("button", { name: "Delete" }));

    await waitFor(() => expect(confirm).toHaveBeenCalledTimes(1));
    expect(remove).not.toHaveBeenCalled();
    expect(showUndo).not.toHaveBeenCalled();
  });

  it("archives on yes, names the amount in the pill, and the undo un-archives", async () => {
    const user = userEvent.setup();
    draw(ROW, "2099-01");

    await user.click(screen.getByRole("button", { name: "Delete" }));

    await waitFor(() => expect(remove).toHaveBeenCalledWith("cat_clothing"));
    await waitFor(() => expect(showUndo).toHaveBeenCalled());
    expect(showUndo.mock.calls.at(-1)![0].message).toBe(
      `Clothing archived · ${formatEur(120, "row")} back to Ready to assign`,
    );
    showUndo.mock.calls.at(-1)![0].onUndo();
    expect(update).toHaveBeenLastCalledWith({ id: "cat_clothing", body: { is_archived: false } });
  });

  /* NOTHING TO GIVE BACK, NOTHING TO ASK. A red envelope gives nothing back either: the pool is
     accounts minus what the envelopes hold minus what they overspent, so its row nets nothing into
     Ready to assign, and a dialog promising "€ -30 goes back" would be false. */
  it.each([
    ["holds nothing", 0],
    ["holds a crumb under half a cent", 0.004],
    ["is withheld", null],
    ["is red", -30],
  ])("archives at once, with the undo, when the envelope %s", async (_case, available) => {
    const user = userEvent.setup();
    draw({ ...ROW, available_amount: available } as Row, "2099-01");

    await user.click(screen.getByRole("button", { name: "Delete" }));

    await waitFor(() => expect(remove).toHaveBeenCalledWith("cat_clothing"));
    expect(confirm).not.toHaveBeenCalled();
    await waitFor(() => expect(showUndo).toHaveBeenCalled());
    expect(showUndo.mock.calls.at(-1)![0].message).toBe("Clothing deleted");
    showUndo.mock.calls.at(-1)![0].onUndo();
    expect(update).toHaveBeenLastCalledWith({ id: "cat_clothing", body: { is_archived: false } });
  });
});

describe("move money is three handlings behind one form", () => {
  it("opens pre-filled on a red envelope, from Ready to assign for exactly the shortfall", async () => {
    const user = userEvent.setup();
    draw({ ...ROW, available_amount: -29 } as Row);

    await user.click(screen.getByRole("button", { name: "Move money" }));

    expect(screen.getByRole("textbox", { name: /amount/i })).toHaveValue("29");
    await user.click(screen.getByRole("button", { name: /^move$/i }));

    // Ready to assign is not an envelope, so covering from it is an allocation, not a move.
    await waitFor(() =>
      expect(allocate).toHaveBeenCalledWith({
        month_key: "2026-09",
        category_id: "cat_clothing",
        amount: 29,
        notes: null,
      }),
    );
    expect(move).not.toHaveBeenCalled();
  });

  it("names where a red envelope's repair comes from on the From picker", async () => {
    const user = userEvent.setup();
    draw({ ...ROW, available_amount: -29 } as Row);

    await user.click(screen.getByRole("button", { name: "Move money" }));

    expect(screen.getByRole("button", { name: /^from$/i })).toHaveTextContent("Ready to assign");
  });

  it("puts Ready to assign above the envelopes as a block of one, on both sides — her A1", async () => {
    const user = userEvent.setup();
    draw();
    await user.click(screen.getByRole("button", { name: "Move money" }));

    for (const side of [/^from$/i, /^to$/i]) {
      await user.click(screen.getByRole("button", { name: side }));
      const dialog = await screen.findByRole("dialog", { name: /choose a category/i });
      const rows = within(dialog).getAllByRole("button");

      expect(rows[0]).toHaveTextContent(/^Ready to assign$/);
      // A block and not a category: no family square in front of it.
      expect(rows[0]!.querySelector("i")).toBeNull();
      // Only envelopes below it: Fixed costs carries a budget but has no row on this board.
      expect(within(dialog).queryByText("Fixed costs")).toBeNull();
      await user.keyboard("{Escape}");
      await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    }
  });

  it("opens empty-handed on an envelope that is not red", async () => {
    const user = userEvent.setup();
    draw();

    await user.click(screen.getByRole("button", { name: "Move money" }));

    expect(screen.getByRole("textbox", { name: /amount/i })).toHaveValue("");
  });

  it("sends money back to Ready to assign as a negative adjustment", async () => {
    const user = userEvent.setup();
    draw();

    await user.click(screen.getByRole("button", { name: "Move money" }));
    await pick(user, /^to$/i, "Ready to assign");
    await user.type(screen.getByRole("textbox", { name: /amount/i }), "40");
    await user.click(screen.getByRole("button", { name: /^move$/i }));

    await waitFor(() =>
      expect(adjust).toHaveBeenCalledWith({
        month_key: "2026-09",
        category_id: "cat_clothing",
        amount: -40,
        notes: null,
      }),
    );
  });

  it("between two envelopes it is one move, and the undo moves it straight back", async () => {
    const user = userEvent.setup();
    draw();

    await user.click(screen.getByRole("button", { name: "Move money" }));
    await pick(user, /^to$/i, "Groceries");
    await user.type(screen.getByRole("textbox", { name: /amount/i }), "25");
    await user.click(screen.getByRole("button", { name: /^move$/i }));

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

  it("refuses the same place on both sides rather than posting a move onto itself", async () => {
    const user = userEvent.setup();
    draw();

    await user.click(screen.getByRole("button", { name: "Move money" }));
    await pick(user, /^to$/i, "Clothing");
    await user.type(screen.getByRole("textbox", { name: /amount/i }), "25");
    await user.click(screen.getByRole("button", { name: /^move$/i }));

    expect(await screen.findByRole("alert")).toBeInTheDocument();
    expect(move).not.toHaveBeenCalled();
  });

  it("says a press did not land rather than leaving the row looking changed", async () => {
    remove.mockRejectedValueOnce(new Error("nope"));
    const user = userEvent.setup();
    draw();

    await user.click(screen.getByRole("button", { name: "Delete" }));

    const alert = await screen.findByRole("alert");
    expect(alert.textContent).toMatch(/did not go through/i);
    expect(showUndo).not.toHaveBeenCalled();
  });
});

/* HER ROW, TWO ENTRIES LONGER. The board needed a way to be reordered at all: auto-assign fills in
   board order until Ready to assign is gone, so that order IS the priority when the pot is short —
   and until 9 September it was `Category.name.asc()` with nothing anywhere to change it with.
   Boodschappen was funded before Huur because B comes before H.

   THE FORM IS THE OWNER'S CALL, taken on 10 September: two text actions in the row she already
   drew, rather than a drag handle she has not. A new affordance on every row is a drawing decision;
   two more words in an existing row is her own grammar. */
describe("putting an envelope where the reader wants it", () => {
  it("sends the WHOLE board in its new order, not the one move", async () => {
    /* The endpoint writes position-in-list, so a partial list would renumber from 0 and lift those
       rows above everything else. What the reader saw is what lands. */
    draw();

    await userEvent.click(screen.getByRole("button", { name: "Move down" }));

    expect(reorder).toHaveBeenCalledWith(["cat_groceries", "cat_clothing"]);
  });

  it("leaves every other group where it was — measured with two of them", async () => {
    /* FOUND BY FALSIFYING, and it is the reason this case exists at all. The first version of these
       tests had one group, so sending only that group and sending the whole board produced the SAME
       list: breaking the code left the suite green. Two groups is the smallest fixture where the
       two answers differ, and sending only the group would renumber it from 0 and lift it above
       everything else on the board. */
    vi.mocked(useApi.useBudgetEnvelopes).mockReturnValue({
      data: {
        items: [
          { category_id: "cat_rent", category_name: "Rent", parent_id: "cat_fixed" },
          { category_id: "cat_clothing", category_name: "Clothing", parent_id: null },
          { category_id: "cat_groceries", category_name: "Groceries", parent_id: null },
        ],
      },
    } as unknown as ReturnType<typeof useApi.useBudgetEnvelopes>);

    draw();
    await userEvent.click(screen.getByRole("button", { name: "Move down" }));

    expect(reorder).toHaveBeenCalledWith(["cat_rent", "cat_groceries", "cat_clothing"]);
  });

  it("will not move the top one up, because there is nowhere for it to go", async () => {
    draw();

    expect(screen.getByRole("button", { name: "Move up" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Move down" })).toBeEnabled();
  });

  it("offers neither where the envelope has no neighbour to trade with", () => {
    /* One envelope under a heading cannot be ordered against anything, and two dead words in her
       row would be worse than none. */
    vi.mocked(useApi.useBudgetEnvelopes).mockReturnValue({
      data: { items: [{ category_id: "cat_clothing", category_name: "Clothing" }] },
    } as unknown as ReturnType<typeof useApi.useBudgetEnvelopes>);

    draw();

    expect(screen.queryByRole("button", { name: "Move up" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Move down" })).toBeNull();
  });
});

describe("how far a change to a month that has been reaches", () => {
  /* HER §9 POINT 4, CORRECTED BY HER ON 10 SEPTEMBER. The first build read "elke handeling"
     literally and then narrowed it to the actions with money in their name; both were wrong. Her
     rule is the one measured here: *"Een handeling krijgt de bereikzin zodra er geld door
     verschuift — ongeacht of dat het doel van de handeling was."*

     THE MONTHS ARE 2020 AND 2099 SO THE CASES CANNOT AGE. Past and future are decided against the
     clock, and a key two months out stops being what the case is about in another quarter. */
  it("says so when putting an envelope aside takes a balance off the board", async () => {
    const user = userEvent.setup();
    draw(ROW, "2020-01");

    await user.click(screen.getByRole("button", { name: "Put aside" }));

    await waitFor(() => expect(showUndo).toHaveBeenCalled());
    expect(showUndo.mock.calls.at(-1)![0].message).toContain("from February on");
  });

  it("says nothing when the envelope it takes off the board holds nothing", async () => {
    /* An empty envelope moves no money, so there is no reach to name. This is the half that makes
       the rule a test on the FIGURE rather than on the name of the handling — the same press, the
       same month, a different sentence. */
    const user = userEvent.setup();
    draw({ ...ROW, available_amount: 0 } as Row, "2020-01");

    await user.click(screen.getByRole("button", { name: "Put aside" }));

    await waitFor(() => expect(showUndo).toHaveBeenCalled());
    expect(showUndo.mock.calls.at(-1)![0].message).not.toContain("recalculated");
  });

  it("says so when deleting releases a balance", async () => {
    const user = userEvent.setup();
    draw(ROW, "2020-01");

    await user.click(screen.getByRole("button", { name: "Delete" }));

    await waitFor(() => expect(showUndo).toHaveBeenCalled());
    expect(showUndo.mock.calls.at(-1)![0].message).toContain("from February on");
  });

  it("leaves renaming alone, because a rename recomputes nothing", async () => {
    const user = userEvent.setup();
    draw(ROW, "2020-01");

    await user.click(screen.getByRole("button", { name: "Rename" }));
    const field = screen.getByRole("textbox", { name: /rename/i });
    await user.clear(field);
    await user.type(field, "Coats");
    await user.click(screen.getByRole("button", { name: /save/i }));

    await waitFor(() => expect(showUndo).toHaveBeenCalled());
    expect(showUndo.mock.calls.at(-1)![0].message).not.toContain("recalculated");
  });

  it("says nothing on a month that has not been, whatever moves", async () => {
    const user = userEvent.setup();
    draw(ROW, "2099-01");

    await user.click(screen.getByRole("button", { name: "Put aside" }));

    await waitFor(() => expect(showUndo).toHaveBeenCalled());
    expect(showUndo.mock.calls.at(-1)![0].message).not.toContain("recalculated");
  });
});

/* THE SHORTFALL ON THE GRID OF THE BASE (#1906). The field opened on the shortfall rounded to the
   cent whatever the base: a dinar envelope 1.234 short opened on 1.23, and covering it left the
   envelope a fil in the red. A yen envelope opens on whole yen. */
describe("the shortfall the form opens on", () => {
  afterEach(() => setInstallationRegion(DEFAULT_REGION));

  it("keeps a dinar shortfall's fils", async () => {
    setInstallationRegion({ ...DEFAULT_REGION, chosen: true, baseCurrency: "KWD" });
    const user = userEvent.setup();
    draw({ ...ROW, available_amount: -1.234 } as Row);
    await user.click(screen.getByRole("button", { name: "Move money" }));
    // In the reader's own decimal sign: the installation's country writes the notation.
    expect((screen.getByRole("textbox", { name: /amount/i }) as HTMLInputElement).value).toMatch(
      /^1[.,]234$/,
    );
    await user.click(screen.getByRole("button", { name: /^move$/i }));
    await waitFor(() =>
      expect(allocate).toHaveBeenCalledWith({
        month_key: "2026-09",
        category_id: "cat_clothing",
        amount: 1.234,
        notes: null,
      }),
    );
  });

  it("opens a yen shortfall in whole yen", async () => {
    setInstallationRegion({ ...DEFAULT_REGION, chosen: true, baseCurrency: "JPY" });
    const user = userEvent.setup();
    draw({ ...ROW, available_amount: -1234 } as Row);
    await user.click(screen.getByRole("button", { name: "Move money" }));
    expect(screen.getByRole("textbox", { name: /amount/i })).toHaveValue("1234");
  });
});

/* THE BOARD'S REFUSAL SAYS WHY (#2227, item 1). Allocate, adjust and move refuse an envelope the
   month's board does not show, and a new row in a closed month, with a code beside the server's
   English sentence. The row answered every one of them with its generic line, so the reader never
   learned why; it now says the reason in the reader's language, and the undo does too. */
describe("a write the board refuses", () => {
  const refusal = (code: string) => new ApiError(422, "'Clothing' is not on the board", code);

  it("names a closed month when covering a red envelope there is refused", async () => {
    allocate.mockRejectedValueOnce(refusal("budgets.month_closed"));
    const user = userEvent.setup();
    draw({ ...ROW, available_amount: -29 } as Row, "2026-08");

    await user.click(screen.getByRole("button", { name: "Move money" }));
    await user.click(screen.getByRole("button", { name: /^move$/i }));

    const alert = await screen.findByRole("alert");
    expect(alert.textContent).toMatch(/this month is closed/i);
    expect(alert.textContent).not.toMatch(/did not go through/i);
    expect(showUndo).not.toHaveBeenCalled();
  });

  it("names an envelope that is off the board when a move is refused", async () => {
    move.mockRejectedValueOnce(refusal("budgets.off_board.put_aside"));
    const user = userEvent.setup();
    draw();

    await user.click(screen.getByRole("button", { name: "Move money" }));
    await pick(user, /^to$/i, "Groceries");
    await user.type(screen.getByRole("textbox", { name: /amount/i }), "25");
    await user.click(screen.getByRole("button", { name: /^move$/i }));

    expect((await screen.findByRole("alert")).textContent).toMatch(/put aside on budgets/i);
  });

  it("says why when the undo of a move is refused, on the bar rather than the row", async () => {
    const user = userEvent.setup();
    const { unmount } = draw();

    await user.click(screen.getByRole("button", { name: "Move money" }));
    await pick(user, /^to$/i, "Groceries");
    await user.type(screen.getByRole("textbox", { name: /amount/i }), "25");
    await user.click(screen.getByRole("button", { name: /^move$/i }));
    await waitFor(() => expect(showUndo).toHaveBeenCalled());

    // The move emptied the row's own envelope, so the board drops the row before the undo runs.
    unmount();
    move.mockRejectedValueOnce(refusal("budgets.off_board.no_budget"));
    showUndo.mock.calls.at(-1)![0].onUndo();

    await waitFor(() => expect(showUndo.mock.calls.at(-1)![0].message).toMatch(/has no budget/i));
    expect(showUndo.mock.calls.at(-1)![0].onUndo).toBeUndefined();
  });

  /* THE OTHER FOUR UNDOS WROTE AND FORGOT (#2240, item 1): a refused PATCH was an unhandled
     rejection, so the pill had gone and the reader saw nothing. Each now answers as the move's. */
  it.each([
    ["rename", "Rename"],
    ["move to another group", "To another group"],
    ["put aside", "Put aside"],
    ["delete", "Delete"],
  ])("says so when the undo of %s is refused", async (_case, action) => {
    const user = userEvent.setup();
    draw({ ...ROW, parent_id: "cat_old", parent_name: "Old group" } as Row);

    await user.click(screen.getByRole("button", { name: action }));
    if (action === "Rename") {
      await user.type(screen.getByRole("textbox", { name: /rename/i }), "s");
      await user.click(screen.getByRole("button", { name: /save/i }));
    } else if (action === "To another group") {
      await user.click(groupPicker());
      const dialog = await screen.findByRole("dialog", { name: /choose a category/i });
      await user.click(within(dialog).getByRole("button", { name: "Living" }));
    }
    await waitFor(() => expect(showUndo).toHaveBeenCalled());

    update.mockRejectedValueOnce(new Error("offline"));
    showUndo.mock.calls.at(-1)![0].onUndo();

    await waitFor(() =>
      expect(showUndo.mock.calls.at(-1)![0].message).toMatch(/did not go through/i),
    );
    expect(showUndo.mock.calls.at(-1)![0].onUndo).toBeUndefined();
  });

  it("shows that refusal to the reader after the row has left the board", async () => {
    /* THE CASE THE REVIEW NAMED: the move form starts from the row's own envelope, the move empties
       it, the row unmounts, and the undo is refused. The real bar outlives the row. */
    toast.real = true;
    try {
      const user = userEvent.setup();
      const Board = ({ withRow }: { withRow: boolean }) =>
        withRow ? <BudgetsEnvelopeActions row={ROW} name="Clothing" monthKey="2026-09" /> : null;
      const { rerender } = render(<Board withRow />);

      await user.click(screen.getByRole("button", { name: "Move money" }));
      await pick(user, /^to$/i, "Groceries");
      await user.type(screen.getByRole("textbox", { name: /amount/i }), "25");
      await user.click(screen.getByRole("button", { name: /^move$/i }));
      const undo = await screen.findByRole("button", { name: /undo/i });

      rerender(<Board withRow={false} />);
      expect(screen.queryByRole("button", { name: "Move money" })).toBeNull();
      move.mockRejectedValueOnce(refusal("budgets.off_board.no_budget"));
      await user.click(undo);

      await waitFor(() => expect(screen.getByRole("status").textContent).toMatch(/has no budget/i));
      expect(screen.queryByRole("button", { name: /undo/i })).toBeNull();
    } finally {
      toast.real = false;
    }
  });

  it("keeps its own line for a refusal that names no reason it knows", async () => {
    move.mockRejectedValueOnce(refusal("budgets.something_new"));
    const user = userEvent.setup();
    draw();

    await user.click(screen.getByRole("button", { name: "Move money" }));
    await pick(user, /^to$/i, "Groceries");
    await user.type(screen.getByRole("textbox", { name: /amount/i }), "25");
    await user.click(screen.getByRole("button", { name: /^move$/i }));

    expect((await screen.findByRole("alert")).textContent).toMatch(/did not go through/i);
  });
});
