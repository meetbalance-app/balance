/**
 * A category reaches the reader by name, in their language, and never as an identifier.
 *
 * THE DEFECT, from a screenshot of the review instance on 7 September 2026. The card's title read
 * "Trends per categorie" — Dutch — while its rows read "Holiday", "Rent / Mortgage", "Groceries",
 * "Fuel" and `cat_shopping`. One omission produced both halves: the card built each row as
 * `name: it.category_name`, the DATABASE name, instead of asking `useCategoryName` for the
 * translation that `categoryNames.<id>` has held in all 22 locale files all along.
 *
 * THE FIXTURE IS THE ASSERTION, and the first version of this file got that wrong. It sent
 * `category_name: "Groceries"` and looked for "Groceries" — which the card renders either way, so
 * the test agreed with the bug. The database name here is a string that exists nowhere in any
 * locale file, so the row can only read correctly if the glossary was consulted, and only read
 * `RAW_DB_NAME` if it was not. It also fails whatever locale the suite runs in, which a
 * "Boodschappen|Groceries" alternation did not.
 *
 * The second test is the sharper half. A transaction whose category row is gone reaches the
 * endpoint's `cat_meta.get(cid, (cid, None))`, which uses the ID as the name — so a reader was
 * shown a database key. Looking up by id rescues every curated category even with no row at all;
 * the card's own guard catches whatever is left.
 *
 * THE MOCK CASTS TO `Record<string, unknown>` and stubs every export by name, which is this repo's
 * pattern for `use-api` (see `accounts/why-it-moved.test.tsx`). The typed `importOriginal` holds a
 * hand-built object against TanStack's full `UseQueryResult` and `tsc` refuses it.
 */
import { cleanup } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { renderWithI18n as render, screen } from "@/test/render";

/** A name no locale file contains, so rendering it proves the glossary was skipped. */
const RAW_DB_NAME = "Zzgroceries From The Database";

const months = (may: number) => {
  const m = Array.from({ length: 12 }, () => 0);
  m[4] = may;
  return m;
};

const ROWS = [
  {
    category_id: "cat_groceries",
    category_name: RAW_DB_NAME,
    color: null,
    months: months(120),
  },
  {
    // No glossary entry and no `categories` row: every fallback in the chain ends at the id.
    category_id: "cat_orphan_xyz",
    category_name: "cat_orphan_xyz",
    color: null,
    months: months(90),
  },
];

vi.mock("@/hooks/use-api", async (importOriginal) => {
  const stub = () => ({ data: undefined, isLoading: false, isFetching: false, mutate: vi.fn() });
  const actual = (await importOriginal()) as Record<string, unknown>;
  return {
    ...Object.fromEntries(Object.keys(actual).map((n) => [n, vi.fn(stub)])),
    // The real one — resolving `categoryNames.<id>` is the whole subject of this file.
    useCategoryName: actual.useCategoryName,
    useMultiCategoryTrend: (year: number) => ({
      data: year === new Date().getFullYear() ? ROWS : [],
      isFetching: false,
      isError: false,
      refetch: vi.fn(),
      dataUpdatedAt: 1,
    }),
  };
});

afterEach(cleanup);

describe("the trend card names its categories", () => {
  it("shows the reader's word, not the database's", async () => {
    const { CategoryTrendCard } = await import("./category-trend-card");
    render(<CategoryTrendCard />);

    /* ALL, not one. The name appears in the row's own `title` and again in the title of each of
       the twelve heat cells ("Boodschappen · mei: € 120"), so a single-match query throws on a
       card that is working. What the assertion needs is only that the localised name is present
       at all — and, decisively, that the database's own string is nowhere. */
    const localised = await screen.findAllByTitle(/groceries|boodschappen/i);
    expect(localised.length).toBeGreaterThan(0);
    expect(screen.queryByText(RAW_DB_NAME)).toBeNull();
    expect(screen.queryByTitle(RAW_DB_NAME)).toBeNull();
  });

  it("never prints a database key at a reader", async () => {
    const { CategoryTrendCard } = await import("./category-trend-card");
    render(<CategoryTrendCard />);
    await screen.findAllByTitle(/groceries|boodschappen/i);

    // A reader may meet a category with no name; they may not meet a schema key.
    expect(screen.queryByText("cat_orphan_xyz")).toBeNull();
    expect(screen.queryByTitle("cat_orphan_xyz")).toBeNull();
    expect(screen.queryByText(/^cat_[a-z0-9_]+$/)).toBeNull();
  });
});
