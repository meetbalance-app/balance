import { renderWithI18n as render, screen, waitFor } from "@/test/render";
import { within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { CategoryMultiPickerButton, CategoryPickerButton } from "./category-picker";
import type { CategoryRead } from "@/lib/types";

/**
 * The two triggers that open the one category picker, and the roads her answers of 24 September
 * 2026 added to them: the multi-select's "Boodschappen +2" (A2), the one-row block on the trigger
 * (A1), a picker that makes nothing, and the row above the groups that chooses nothing.
 */
vi.mock("@/hooks/queries/categories", () => ({
  useCategoryName: () => (_id: string, fallback: string) => fallback,
  useCreateCategory: () => ({ mutateAsync: vi.fn(), isPending: false }),
  useCategoryUsage: () => ({ data: undefined }),
}));

const cat = (id: string, name: string, parent_id: string | null = null): CategoryRead =>
  ({ id, name, parent_id, icon: "tag", monthly_budget: 0, is_archived: false }) as CategoryRead;

const CATEGORIES = [
  cat("c_food", "Groceries"),
  cat("c_super", "Supermarket", "c_food"),
  cat("c_rent", "Rent"),
  cat("c_fun", "Leisure"),
];

beforeEach(() => {
  window.localStorage.clear();
});

describe("the multi-select trigger — her answer A2", () => {
  it("reads the first choice plus how many more: Groceries +2", () => {
    render(
      <CategoryMultiPickerButton
        categories={CATEGORIES}
        value={["c_food", "c_rent", "c_fun"]}
        onChange={() => {}}
        placeholder="Categories (0)"
        className="flex"
      />,
    );

    expect(screen.getByRole("button", { name: "Groceries +2" })).toBeInTheDocument();
  });

  it("counts per family: a family ticked whole is one — her answer C7", () => {
    // Groceries with its one child is ONE choice, so Rent and Leisure make it "+2", not "+3".
    render(
      <CategoryMultiPickerButton
        categories={CATEGORIES}
        value={["c_food", "c_super", "c_rent", "c_fun"]}
        onChange={() => {}}
        placeholder="Categories (0)"
        className="flex"
      />,
    );

    expect(screen.getByRole("button", { name: "Groceries +2" })).toBeInTheDocument();
  });

  it("reads the placeholder with nothing chosen, and the one choice alone when there is one", () => {
    const { rerender } = render(
      <CategoryMultiPickerButton
        categories={CATEGORIES}
        value={[]}
        onChange={() => {}}
        placeholder="Categories (0)"
        className="flex"
      />,
    );
    expect(screen.getByRole("button", { name: "Categories (0)" })).toBeInTheDocument();

    rerender(
      <CategoryMultiPickerButton
        categories={CATEGORIES}
        value={["c_super"]}
        onChange={() => {}}
        placeholder="Categories (0)"
        className="flex"
      />,
    );
    // The parent comes with a child here too, as on the single trigger: "Overig" alone says nothing.
    expect(screen.getByRole("button", { name: "Groceries › Supermarket" })).toBeInTheDocument();
  });

  it("stays open while ticking, and Done closes it", async () => {
    const onChange = vi.fn();
    const user = userEvent.setup();
    render(
      <CategoryMultiPickerButton
        categories={CATEGORIES}
        value={[]}
        onChange={onChange}
        placeholder="Categories (0)"
        className="flex"
      />,
    );

    await user.click(screen.getByRole("button", { name: "Categories (0)" }));
    const dialog = await screen.findByRole("dialog", { name: /choose a category/i });
    await user.click(within(dialog).getByRole("checkbox", { name: /^Rent/ }));

    expect(onChange).toHaveBeenCalledWith(["c_rent"]);
    expect(screen.getByRole("dialog", { name: /choose a category/i })).toBeInTheDocument();

    await user.click(within(dialog).getByRole("button", { name: "Done" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  });

  it("cannot be opened while it is disabled", () => {
    render(
      <CategoryMultiPickerButton
        categories={CATEGORIES}
        value={[]}
        onChange={() => {}}
        placeholder="Categories (0)"
        className="flex"
        disabled
      />,
    );

    expect(screen.getByRole("button", { name: "Categories (0)" })).toBeDisabled();
  });
});

describe("the single trigger's new roads", () => {
  it("names her one-row block on the trigger when it is the value — her answer A1", () => {
    render(
      <CategoryPickerButton
        categories={CATEGORIES}
        value="__pool__"
        onChange={() => {}}
        placeholder="Pick an envelope"
        pool={{ id: "__pool__", label: "Ready to assign" }}
      />,
    );

    expect(screen.getByRole("button", { name: "Ready to assign" })).toBeInTheDocument();
  });

  it("offers no new category where the choice must be one that exists", async () => {
    const user = userEvent.setup();
    render(
      <CategoryPickerButton
        categories={CATEGORIES}
        value=""
        onChange={() => {}}
        placeholder="Pick an envelope"
        creatable={false}
      />,
    );

    await user.click(screen.getByRole("button", { name: "Pick an envelope" }));
    const dialog = await screen.findByRole("dialog", { name: /choose a category/i });
    await user.type(within(dialog).getByRole("textbox"), "Holidays");

    expect(within(dialog).queryByRole("button", { name: /new category/i })).toBeNull();
  });

  it("chooses nothing from the row above the groups", async () => {
    const onChange = vi.fn();
    const user = userEvent.setup();
    render(
      <CategoryPickerButton
        categories={CATEGORIES}
        value="c_food"
        onChange={onChange}
        placeholder="No group"
        levels="top"
        noneLabel="No group"
        ariaLabel="Group"
      />,
    );

    await user.click(screen.getByRole("button", { name: "Group" }));
    const dialog = await screen.findByRole("dialog", { name: /choose a category/i });
    // The upper layer only: the child is not a group.
    expect(within(dialog).queryByRole("button", { name: /Supermarket/ })).toBeNull();
    await user.click(within(dialog).getByRole("button", { name: "No group" }));

    expect(onChange).toHaveBeenCalledWith("");
  });
});
