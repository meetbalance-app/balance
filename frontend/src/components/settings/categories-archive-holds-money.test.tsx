import { renderWithI18n as render, fireEvent, waitFor } from "@/test/render";
import { describe, expect, it, vi, beforeEach } from "vitest";
import type { CategoryRead } from "@/lib/types";

/**
 * #1257, HER RULING OF 20 SEPTEMBER 2026: an archived category is no row on the board, so what
 * its envelope held goes back to Ready to assign — and that is said to the reader before it
 * happens. A category whose envelope holds money gets her dialog ("Vakantie houdt € 120. Dat
 * bedrag gaat terug naar Nog te verdelen."); one whose envelope holds nothing is archived on the
 * spot as before (R14: an undo, not a dialog). The undo pill names the amount that went back.
 *
 * The board is read through its own query, on the click: this screen mounts no board of its own.
 */

const CATS: CategoryRead[] = [
  {
    id: "cat_holiday",
    name: "Holiday",
    color: null,
    icon: "tag",
    base_currency: "EUR",
    monthly_budget: 0,
    is_system: false,
  },
  {
    id: "cat_empty",
    name: "Empty",
    color: null,
    icon: "tag",
    base_currency: "EUR",
    monthly_budget: 0,
    is_system: false,
  },
];

// Hoisted: `vi.mock` factories run before the module body, so the mocks they close over must be too.
const { deleteMock, confirmMock, showUndo, envelopesMock } = vi.hoisted(() => ({
  deleteMock: vi.fn(),
  confirmMock: vi.fn(),
  showUndo: vi.fn(),
  envelopesMock: vi.fn(),
}));

vi.mock("@/hooks/use-api", async (importOriginal) => {
  const stub = () => ({ data: undefined, isLoading: false, isPending: false, mutate: vi.fn() });
  const actual = (await importOriginal()) as Record<string, unknown>;
  return {
    ...Object.fromEntries(Object.keys(actual).map((name) => [name, vi.fn(stub)])),
    useCategories: () => ({ data: CATS, isLoading: false }),
    useUpdateCategory: () => ({ mutate: vi.fn(), isPending: false }),
    useCreateCategory: () => ({ mutateAsync: vi.fn(), isPending: false }),
    useDeleteCategory: () => ({ mutate: deleteMock, isPending: false }),
    useCategoryName: () => (_id: string, fallback: string) => fallback,
  };
});

vi.mock("@/hooks/queries/budgets", () => ({
  useBudgetEnvelopes: () => ({ data: undefined }),
}));

vi.mock("@/components/ui/confirm-dialog", async (importOriginal) => ({
  ...((await importOriginal()) as object),
  useConfirm: () => confirmMock,
}));

vi.mock("@/components/ui/undo-toast", async (importOriginal) => ({
  ...((await importOriginal()) as object),
  useUndoToast: () => showUndo,
}));

vi.mock("@/lib/api", async (importOriginal) => {
  const actual = (await importOriginal()) as { api: Record<string, unknown> };
  return {
    ...actual,
    api: {
      ...actual.api,
      budgets: { ...(actual.api.budgets as object), envelopes: envelopesMock },
    },
  };
});

import { CategoriesSection } from "./categories-section";

function board(rows: Array<{ category_id: string; available_amount: number }>) {
  return { month_key: "2026-09", items: rows, hidden: [] };
}

function openAndDelete(id: string) {
  const chip = document.querySelector(`[data-category-chip="${id}"]`) as HTMLElement | null;
  if (!chip) throw new Error(`no chip for ${id}`);
  fireEvent.click(chip);
  const editor = document.querySelector(`[data-category-editor="${id}"]`) as HTMLElement | null;
  if (!editor) throw new Error(`no editor for ${id}`);
  const remove = Array.from(editor.querySelectorAll("button")).find(
    (b) => b.textContent === "Delete",
  );
  if (!remove) throw new Error("no delete button");
  fireEvent.click(remove);
}

beforeEach(() => {
  deleteMock.mockReset();
  confirmMock.mockReset();
  showUndo.mockReset();
  envelopesMock.mockReset();
});

describe("archiving a category whose envelope still holds money (#1257)", () => {
  it("asks first, in her words, and names the amount that goes back to Ready to assign", async () => {
    envelopesMock.mockResolvedValue(board([{ category_id: "cat_holiday", available_amount: 120 }]));
    confirmMock.mockResolvedValue(true);
    render(<CategoriesSection />);
    openAndDelete("cat_holiday");

    await waitFor(() => expect(confirmMock).toHaveBeenCalledTimes(1));
    const options = confirmMock.mock.calls[0]![0];
    expect(options.title).toBe("Archive Holiday?");
    expect(options.detail).toBe(
      "The category disappears from every picker. Existing transactions keep it.",
    );
    expect(options.message).toBe("Holiday holds €120. That amount goes back to Ready to assign.");
    expect(options.confirmLabel).toBe("Archive");
    await waitFor(() => expect(deleteMock).toHaveBeenCalledWith("cat_holiday"));
    expect(showUndo).toHaveBeenCalledTimes(1);
    expect(showUndo.mock.calls[0]![0].message).toBe(
      "Holiday archived · €120 back to Ready to assign",
    );
  });

  it("does nothing when the reader cancels", async () => {
    envelopesMock.mockResolvedValue(board([{ category_id: "cat_holiday", available_amount: 120 }]));
    confirmMock.mockResolvedValue(false);
    render(<CategoriesSection />);
    openAndDelete("cat_holiday");

    await waitFor(() => expect(confirmMock).toHaveBeenCalledTimes(1));
    expect(deleteMock).not.toHaveBeenCalled();
    expect(showUndo).not.toHaveBeenCalled();
  });

  it("archives on the spot, without a dialog, when the envelope holds nothing (R14)", async () => {
    envelopesMock.mockResolvedValue(board([{ category_id: "cat_empty", available_amount: 0 }]));
    render(<CategoriesSection />);
    openAndDelete("cat_empty");

    await waitFor(() => expect(deleteMock).toHaveBeenCalledWith("cat_empty"));
    expect(confirmMock).not.toHaveBeenCalled();
    expect(showUndo.mock.calls[0]![0].message).toBe("Empty removed");
  });

  it("archives a red envelope on the spot: it gives Ready to assign nothing back (#2117)", async () => {
    // Ready to assign is accounts minus what the envelopes hold minus what they overspent, so a
    // row at -30 nets to nothing there; "€ -30 goes back" was false. The board's Delete agrees.
    envelopesMock.mockResolvedValue(board([{ category_id: "cat_holiday", available_amount: -30 }]));
    render(<CategoriesSection />);
    openAndDelete("cat_holiday");

    await waitFor(() => expect(deleteMock).toHaveBeenCalledWith("cat_holiday"));
    expect(confirmMock).not.toHaveBeenCalled();
    expect(showUndo.mock.calls[0]![0].message).toBe("Holiday removed");
  });

  it("archives on the spot when the category is no row on the board at all", async () => {
    envelopesMock.mockResolvedValue(board([]));
    render(<CategoriesSection />);
    openAndDelete("cat_empty");

    await waitFor(() => expect(deleteMock).toHaveBeenCalledWith("cat_empty"));
    expect(confirmMock).not.toHaveBeenCalled();
  });
});
