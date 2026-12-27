/**
 * The palette's help group — the app's existing search box, pointed at the help corpus.
 *
 * WHY THIS IS TESTED AND THE OTHER FOUR GROUPS ARE NOT. The help pages reach the palette through
 * generated content (`src/lib/help/content.json`, written by `scripts/gen-help.mjs`), so the wiring
 * can rot in two directions no type-check would notice: the generator can stop emitting the fields
 * the palette matches on, or the palette can stop reading them. `knip` caught the first version of
 * this file having no consumer at all — that is exactly the failure mode.
 *
 * The load-bearing assertion is the SECOND one: a query that appears only in a page's keyword
 * line, never in its title, still finds the page. Matching titles alone would look like it works.
 */
import { renderWithI18n as render, screen, waitFor, fireEvent } from "@/test/render";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { CommandPalette } from "./command-palette";

const push = vi.fn();

// The palette reads the deployment for its help pages (#2874).
const config = vi.hoisted(() => ({ deployment: undefined as "cloud" | "selfhost" | undefined }));
vi.mock("@/hooks/queries/system", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/hooks/queries/system")>()),
  useSystemConfig: () => ({
    data: config.deployment ? { deployment: config.deployment } : undefined,
  }),
}));

vi.mock("next/navigation", () => ({
  useRouter: () => ({ push }),
}));

vi.mock("next-themes", () => ({
  useTheme: () => ({ setTheme: vi.fn(), resolvedTheme: "light" }),
}));

vi.mock("@/hooks/use-api", () => ({
  useAccounts: () => ({ data: [] }),
  useCategories: () => ({ data: [] }),
  useCategoryName: () => (id: string) => id,
  useTriggerSync: () => ({ mutate: vi.fn() }),
  useSavingsGoals: () => ({ data: [] }),
  useManualAssets: () => ({ data: [] }),
  usePaletteTransactions: () => ({ data: undefined }),
}));

function openPalette() {
  render(<CommandPalette />);
  fireEvent(window, new CustomEvent("kb:openPalette"));
}

function type(value: string) {
  const input = screen.getByRole("combobox", { hidden: true }) ?? screen.getByRole("textbox");
  fireEvent.change(input, { target: { value } });
}

describe("CommandPalette — the help group", () => {
  beforeEach(() => {
    push.mockClear();
  });

  it("finds a help page by its title", async () => {
    openPalette();
    type("credit");

    await waitFor(() => {
      expect(screen.getByText("Credit cards")).toBeInTheDocument();
    });
  });

  it("finds a help page by a word that appears only in its keywords", async () => {
    // "settlement" is in the credit-cards page's keyword line and in its body; it is not in the
    // title. A palette that matched labels only would return nothing here.
    openPalette();
    type("settlement");

    await waitFor(() => {
      expect(screen.getByText("Credit cards")).toBeInTheDocument();
    });
  });

  /**
   * A SUBSEQUENCE MATCHER OVER A CORPUS WITH MASS RETURNS NEARLY EVERYTHING (#482).
   *
   * `fuzzyMatch` answers true when the query's letters appear IN ORDER anywhere in the haystack,
   * and the haystack for a help row is the title plus the summary plus the whole keyword line.
   * Over 28 pages of prose almost any query's letters appear in order somewhere, so "settlement"
   * returned 25 of the 28 — in corpus order, with the page it is actually about somewhere in the
   * middle.
   *
   * `searchHelp` was repaired in #453 for exactly this and the palette kept the old matcher. The
   * test beside this one asserts only that Credit cards is PRESENT, which passes while 24 other
   * pages are present beside it — which is why this one counts and orders instead.
   */
  it("ranks the page it is about first, and does not return the corpus", async () => {
    openPalette();
    type("settlement");

    await waitFor(() => expect(screen.getByText("Credit cards")).toBeInTheDocument());

    const rows = screen.getAllByRole("option").map((el) => el.textContent?.trim() ?? "");
    expect(rows.length, `the palette offered ${rows.length} rows for one word`).toBeLessThanOrEqual(
      8,
    );
    expect(rows[0], "the page the word is about comes first").toContain("Credit cards");
  });

  it("opens the page it matched", async () => {
    openPalette();
    type("credit");

    await waitFor(() => expect(screen.getByText("Credit cards")).toBeInTheDocument());
    fireEvent.click(screen.getByText("Credit cards"));

    expect(push).toHaveBeenCalledWith("/help?p=credit-cards");
  });

  it.each([
    ["cloud", false],
    ["selfhost", true],
    [undefined, true],
  ] as const)(
    "with deployment %s offers the self-hosting pages: %s",
    async (deployment, offered) => {
      config.deployment = deployment;
      try {
        openPalette();
        type("configuration reference");
        await waitFor(() => {
          expect(screen.queryByText("Credit cards")).not.toBeInTheDocument();
        });
        expect(screen.queryByText("Configuration reference") !== null).toBe(offered);
      } finally {
        config.deployment = undefined;
      }
    },
  );

  it("offers nothing from the help group for a query no page carries", async () => {
    openPalette();
    type("zzzzznotaword");

    await waitFor(() => {
      expect(screen.queryByText("Credit cards")).not.toBeInTheDocument();
    });
  });
});

/**
 * THE PAGES REPORTS BECAME (her brief of 25 September 2026). Insights took the Reports screen's
 * place under a name of its own, so the old word has to keep finding it — a rename otherwise loses
 * the search — and the builder moved to an address of its own.
 */
describe("CommandPalette — Insights and the report builder", () => {
  beforeEach(() => {
    push.mockClear();
  });

  it("opens Insights for a reader who still types the old name", async () => {
    openPalette();
    type("reports");

    await waitFor(() => expect(screen.getByText("Insights")).toBeInTheDocument());
    fireEvent.click(screen.getByText("Insights"));

    expect(push).toHaveBeenCalledWith("/insights");
  });

  it("opens the report builder on its new address", async () => {
    openPalette();
    type("report builder");

    await waitFor(() => expect(screen.getByText("Report builder")).toBeInTheDocument());
    fireEvent.click(screen.getByText("Report builder"));

    expect(push).toHaveBeenCalledWith("/insights/builder");
  });
});
