/**
 * Start over is one collapsed row over two — her answer of 22 September 2026.
 *
 * Three things she decided, and each of them is a way the screen can go wrong:
 *   1. the two ways of clearing are NOT on the page when you arrive — the extra click IS the
 *      ranking treatment, so a row that is merely invisible (`hidden`, height 0) would give the
 *      danger back its reach through a keyboard tab and a find-in-page;
 *   2. the click brings both of them, under their own names;
 *   3. with nothing to measure the collapsed row is not there either — there is nothing to clear.
 *
 * The rows are matched on the English source strings rather than on a test id: what this guards
 * is what the reader is shown.
 */
import { describe, it, expect, vi } from "vitest";
import { renderWithI18n, screen, waitFor } from "@/test/render";
import userEvent from "@testing-library/user-event";

const overview = {
  transactions: 1238,
  sorted_by_balance: 1164,
  waiting: 74,
  hand_filed: 286,
  engine_ran: true,
  rules: 12,
  learned: 373,
};
const metrics = vi.fn(() => ({ data: { overview }, isLoading: false }));

vi.mock("@/lib/api", () => ({ api: {} }));
// The opt-in row for the external model has its own test (model-proposals-row.test.tsx);
// here it would only need four more hooks mocked for nothing this file asserts.
vi.mock("../model-proposals-row", () => ({ ModelProposalsRow: () => null }));
vi.mock("@/lib/auth/context", () => ({
  useAuth: () => ({ status: { demo_instance: false } }),
}));
vi.mock("@/hooks/use-api", () => ({
  useCategorizationMetrics: () => metrics(),
  useStartTask: () => ({ mutate: vi.fn(), isPending: false }),
  useTask: () => undefined,
  useInvalidateAfterTask: () => vi.fn(),
}));

import { CategorizationGovernanceSection } from "./categorization-governance";

describe("start over, behind a click", () => {
  it("keeps both ways of clearing off the page until the row is opened", async () => {
    renderWithI18n(<CategorizationGovernanceSection />);

    expect(await screen.findByText("Two ways to clear something.")).toBeTruthy();
    expect(screen.queryByText("Clear all filing")).toBeNull();
    expect(screen.queryByText("Forget what Balance learned from you")).toBeNull();

    /* THE ROW IS THE BUTTON — her reversal of 22 September. The name a screen reader says is the
       row's own heading, so that is what this asks for; a glyph-only control would have no name
       here at all, and that is the defect this guards. */
    const row = screen.getByRole("button", { name: /Start over/i });
    expect(row.getAttribute("aria-expanded")).toBe("false");
    await userEvent.click(row);
    expect(row.getAttribute("aria-expanded")).toBe("true");

    expect(await screen.findByText("Clear all filing")).toBeTruthy();
    expect(screen.getByText("Forget what Balance learned from you")).toBeTruthy();
    // Her lines say what the button does AND what it leaves standing.
    expect(screen.getByText(/Every rule you made is deleted/)).toBeTruthy();
    // Clearing all filing forgets what Balance learned as well, and the line says so (#1590).
    expect(screen.getByText(/everything Balance learned from you is forgotten/)).toBeTruthy();
    expect(screen.getByText(/What is filed now stays filed/)).toBeTruthy();
  });

  it("does not offer to clear anything when there is nothing to measure", async () => {
    metrics.mockReturnValueOnce({
      data: {
        overview: {
          ...overview,
          transactions: 0,
          sorted_by_balance: 0,
          waiting: 0,
          engine_ran: false,
        },
      },
      isLoading: false,
    });
    renderWithI18n(<CategorizationGovernanceSection />);

    await waitFor(() => expect(screen.getByText(/nothing to sort yet/i)).toBeTruthy());
    expect(screen.queryByText("Two ways to clear something.")).toBeNull();
  });
});
