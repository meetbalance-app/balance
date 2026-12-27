/**
 * The tester's label screen (#1563): the rows WITHOUT Balance's choice, one list of the categories
 * plus "I don't know" per row, each choice sent the moment it is made, and the two files as
 * downloads from the server.
 *
 * The blindness itself is the server's to prove (`test_tester_files.py` holds the response to no
 * category field); what this holds is that the screen adds nothing: a row reads its shop, its text,
 * its amount and its direction, and the list opens on "Choose a category".
 */
import { within } from "@testing-library/react";
import { renderWithI18n as render, screen, fireEvent } from "@/test/render";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { CategoryRead, TesterSample } from "@/lib/types";

const choose = vi.fn();
const draw = vi.fn();
const data: { sample: TesterSample } = { sample: { rows: [], answered: 0 } };

const CATEGORIES = [
  { id: "cat_groceries", name: "Groceries", parent_id: null, is_archived: false },
  { id: "cat_dining", name: "Dining out", parent_id: null, is_archived: false },
  { id: "cat_uncategorized", name: "Uncategorised", parent_id: null, is_archived: false },
] as unknown as CategoryRead[];

vi.mock("@/hooks/use-api", async (importOriginal) => {
  const stub = () => ({ data: undefined, isLoading: false, isPending: false, mutate: vi.fn() });
  const actual = (await importOriginal()) as Record<string, unknown>;
  return {
    ...Object.fromEntries(Object.keys(actual).map((name) => [name, vi.fn(stub)])),
    useTesterSample: () => ({ data: data.sample, isLoading: false }),
    useNewTesterSample: () => ({ mutate: draw, isPending: false }),
    useSetTesterChoice: () => ({ mutate: choose, isPending: false }),
    useCategories: () => ({ data: CATEGORIES }),
    useCategoryName: () => (_id: string, fallback: string) => fallback,
  };
});

import { TesterPage } from "./tester-page";

function sampleOf(choice: string | null, answered: number): TesterSample {
  return {
    rows: [
      {
        id: "shop",
        date: "2026-09-08",
        merchant: "Albert Heijn 1234",
        description: "weekly shop",
        amount: -37.4,
        currency: "EUR",
        direction: "out",
        choice: null,
      },
      {
        id: "salary",
        date: "2026-09-24",
        merchant: "Employer",
        description: "salary September",
        amount: 2500,
        currency: "EUR",
        direction: "in",
        choice,
      },
    ],
    answered,
  };
}

const row = (id: string) => document.querySelector(`[data-tester-row="${id}"]`) as HTMLElement;

beforeEach(() => {
  data.sample = sampleOf("dont_know", 1);
  choose.mockReset();
  draw.mockReset();
});

describe("the tester's label screen", () => {
  it("shows the shop, the text, the amount and the direction, and nothing of Balance's choice", () => {
    render(<TesterPage />);

    const shop = row("shop");
    expect(shop.textContent).toContain("Albert Heijn 1234");
    expect(shop.textContent).toContain("weekly shop");
    expect(shop.textContent).toMatch(/37[.,]40/);
    expect(shop.textContent).toContain("Paid");
    // The list opens on the question, not on an answer.
    expect(within(shop).getByRole("combobox").textContent).toContain("Choose a category");
    expect(shop.textContent).not.toMatch(/Groceries|Dining out/);
    expect(row("salary").textContent).toContain("Received");
    expect(screen.getByText("1 of 2 chosen")).toBeInTheDocument();
  });

  it("offers the categories and I don't know, and sends a choice the moment it is made", () => {
    render(<TesterPage />);

    fireEvent.click(within(row("shop")).getByRole("combobox"));
    const offered = screen.getAllByRole("option").map((o) => (o.textContent ?? "").trim());
    expect(offered).toEqual(["I don't know", "Groceries", "Dining out"]);
    fireEvent.click(screen.getByRole("option", { name: "I don't know" }));
    expect(choose).toHaveBeenLastCalledWith(
      { id: "shop", choice: "dont_know" },
      expect.any(Object),
    );

    fireEvent.click(within(row("shop")).getByRole("combobox"));
    fireEvent.click(screen.getByRole("option", { name: "Groceries" }));
    expect(choose).toHaveBeenLastCalledWith(
      { id: "shop", choice: "cat_groceries" },
      expect.any(Object),
    );
  });

  it("says so on the row when a choice was not saved", () => {
    choose.mockImplementation((_vars: unknown, options?: { onError?: () => void }) =>
      options?.onError?.(),
    );
    render(<TesterPage />);

    fireEvent.click(within(row("shop")).getByRole("combobox"));
    fireEvent.click(screen.getByRole("option", { name: "Groceries" }));

    expect(within(row("shop")).getByText("Not saved. Choose again.")).toBeInTheDocument();
    expect(within(row("salary")).queryByText("Not saved. Choose again.")).toBeNull();
  });

  it("keeps a row's warning when another row saves, and says it aloud", () => {
    choose.mockImplementation(
      (vars: { id: string }, options?: { onError?: () => void; onSuccess?: () => void }) =>
        vars.id === "shop" ? options?.onError?.() : options?.onSuccess?.(),
    );
    render(<TesterPage />);

    fireEvent.click(within(row("shop")).getByRole("combobox"));
    fireEvent.click(screen.getByRole("option", { name: "Groceries" }));
    fireEvent.click(within(row("salary")).getByRole("combobox"));
    fireEvent.click(screen.getByRole("option", { name: "Dining out" }));

    const warning = within(row("shop")).getByRole("alert");
    expect(warning.textContent).toBe("Not saved. Choose again.");
    expect(within(row("shop")).getByRole("combobox")).toHaveAttribute(
      "aria-describedby",
      warning.id,
    );
    expect(within(row("salary")).queryByRole("alert")).toBeNull();
  });

  it("writes both files through the server, as downloads", () => {
    render(<TesterPage />);

    expect(screen.getByRole("link", { name: "Write out labels" })).toHaveAttribute(
      "href",
      "/api/v1/tester/labels.csv",
    );
    expect(screen.getByRole("link", { name: "Anonymized export" })).toHaveAttribute(
      "href",
      "/api/v1/tester/export.csv",
    );
  });

  it("draws a new sample at once while nothing is chosen yet", () => {
    data.sample = sampleOf(null, 0);
    render(<TesterPage />);

    fireEvent.click(screen.getByRole("button", { name: "New sample" }));

    expect(draw).toHaveBeenCalledTimes(1);
  });
});
