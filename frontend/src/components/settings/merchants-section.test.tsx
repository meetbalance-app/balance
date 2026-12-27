import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { waitAtBoxPaceInEachTest } from "@/test/box-pace";
import { fireEvent, renderWithI18n, screen } from "@/test/render";

/**
 * A REFUSED ALIAS WRITE IS SAID ON THE SHOPS SCREEN (#1383). Since #1438 the API layer rejects a
 * 4xx or 5xx, but the screen passed no error handler, so a refused change or delete still showed
 * nothing and the select closed as if it had saved. The write hooks are the real ones here — only
 * the server is stubbed, answering 500 — so the way from the response to the sentence is measured.
 */

vi.mock("./settings-help", () => ({ SettingsHelp: () => null }));
vi.mock("@/components/ui/confirm-dialog", () => ({ useConfirm: () => async () => true }));
vi.mock("@/hooks/use-api", async (importOriginal) => {
  const actual = (await importOriginal()) as Record<string, unknown>;
  return {
    ...actual,
    useMerchantStats: () => ({
      data: {
        total_merchants: 1,
        total_aliases: 1,
        logos_cached: 0,
        by_source: {},
        by_category: {},
        db_size_bytes: 0,
      },
      isLoading: false,
    }),
    useMerchantSearch: () => ({
      data: [
        {
          alias_id: 7,
          search_string: "albert heijn",
          alias_type: "name",
          source: "places",
          category_id: "cat_groceries",
          merchant_id: 3,
          clean_name: "Albert Heijn",
        },
      ],
      isFetching: false,
    }),
    useCategories: () => ({
      data: [
        { id: "cat_groceries", name: "Groceries", parent_id: null },
        { id: "cat_health", name: "Health", parent_id: null },
      ],
    }),
    useCategoryName: () => (_id: string, fallback: string) => fallback,
  };
});

const { MerchantsSection } = await import("./merchants-section");

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

async function findAliasWhileTheServerRefuses() {
  vi.stubGlobal(
    "fetch",
    vi.fn(async () => new Response("{}", { status: 500 })),
  );
  renderWithI18n(<MerchantsSection />);
  fireEvent.change(screen.getByPlaceholderText("Search by name or alias…"), {
    target: { value: "albert" },
  });
  await screen.findByText("albert heijn");
}

describe("the Shops screen says a refused alias write", () => {
  waitAtBoxPaceInEachTest(); // its refusal went past the usual second under the full gate's load (#2703)
  it("shows the failure when a category change is refused", async () => {
    const user = userEvent.setup();
    await findAliasWhileTheServerRefuses();

    await user.click(screen.getByRole("button", { name: "Category" }));
    // The one picker (#1388): its trigger names the category the merchant has, its rows are buttons.
    await user.click(screen.getByRole("button", { name: "Groceries" }));
    fireEvent.click(await screen.findByRole("button", { name: /^Health/ }));

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Something went wrong. Please try again.",
    );
  });

  it("shows the failure when a delete is refused", async () => {
    const user = userEvent.setup();
    await findAliasWhileTheServerRefuses();

    await user.click(screen.getByRole("button", { name: "Delete" }));

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Something went wrong. Please try again.",
    );
  });
});
