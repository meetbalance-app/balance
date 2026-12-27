import { renderWithI18n as render, screen, fireEvent } from "@/test/render";
import { describe, expect, it, vi, beforeEach } from "vitest";

/**
 * A SEARCH RESULT MUST OPEN THE PAGE IT NAMES (#516).
 *
 * Deel 2 moved the result list out of the sidebar and into the main column, which is where an
 * answer belongs — and made it the ONLY thing the body could show while a query was live. Clicking
 * a result pushed `/help?p=<id>`, the URL changed, and the screen went on rendering the same list:
 * the reader clicked, something happened in the address bar, and the page in front of them did not
 * move. Every route was correct. Every help gate was green. The corpus was reachable by URL and
 * unreachable by hand.
 *
 * ONE FROM EACH OF THE FOUR GROUPS, because the rearrangement that caused it was a change to the
 * groups: if the group a page belongs to were the variable, some results would open and others
 * would not, and a single case would have proved whichever half it happened to land in.
 *
 * The router is a real one here — `push` writes the search params the next render reads — because
 * a mock that records the call and never re-renders asserts the click, which was never the broken
 * half.
 */
let params = new URLSearchParams("");
const push = vi.fn((url: string) => {
  params = new URLSearchParams(url.split("?")[1] ?? "");
});

// The help screen reads the deployment (#2874); these tests read the self-hosted help.
vi.mock("@/hooks/queries/system", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/hooks/queries/system")>()),
  useSystemConfig: () => ({ data: undefined }),
}));

vi.mock("next/navigation", () => ({
  usePathname: () => "/help",
  useRouter: () => ({ push, replace: vi.fn() }),
  useSearchParams: () => params,
}));

import { HelpScreen } from "./help-screen";

/** One page per group, with a query a reader would type to find it. */
const CASES = [
  { group: "accounts", query: "credit card", title: "Credit cards" },
  { group: "transactions", query: "duplicate", title: "Duplicates" },
  { group: "planning", query: "envelope", title: "Budgets and envelopes" },
  { group: "system", query: "backup", title: "Backups" },
];

describe("clicking a search result opens that page", () => {
  beforeEach(() => {
    params = new URLSearchParams("");
    push.mockClear();
  });

  for (const testCase of CASES) {
    it(`opens ${testCase.title} — the ${testCase.group} group`, () => {
      const view = render(<HelpScreen />);

      fireEvent.change(screen.getByRole("searchbox"), { target: { value: testCase.query } });

      // The result has to be there before the click means anything: a query that matches nothing
      // would make this test pass by finding no button and asserting nothing.
      const result = screen.getByRole("button", { name: new RegExp(testCase.title, "i") });
      fireEvent.click(result);

      expect(push).toHaveBeenCalledTimes(1);
      expect(push.mock.calls[0]![0], "the click asks for a page, not the index").toMatch(
        /^\/help\?p=[a-z0-9-]+$/,
      );
      view.rerender(<HelpScreen />);

      expect(
        screen.getByRole("heading", { level: 1 }).textContent,
        "after the click the article itself must be on screen, not the result list",
      ).toContain(testCase.title);
    });
  }
});
