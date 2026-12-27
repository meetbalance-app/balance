/**
 * `/budgets` on a phone carries the open-month line too (#2186): it was mounted on the large
 * screen's head alone, so a phone never said that a past month was still open, or why.
 */
import { renderWithI18n as render, waitFor } from "@/test/render";
import { beforeEach, describe, expect, it, vi } from "vitest";

const { unclosedMock } = vi.hoisted(() => ({ unclosedMock: vi.fn() }));

vi.mock("@/lib/api", async (importOriginal) => {
  const actual = (await importOriginal()) as { api: Record<string, unknown> };
  return {
    ...actual,
    api: {
      ...actual.api,
      budgets: { ...(actual.api.budgets as object), unclosedMonths: unclosedMock },
    },
  };
});

// The board below the line reads its own queries; it is not what this file is about.
vi.mock("@/components/mobile/screens/mobile-settings", () => ({
  Envelopes: () => <div data-envelopes-board />,
}));

import { MobileBudgets } from "./mobile-budgets";

beforeEach(() => unclosedMock.mockReset());

describe("the phone's budgets screen", () => {
  it("names the oldest open month with its year and why, above the board", async () => {
    unclosedMock.mockResolvedValue([
      { month_key: "2026-09", reason: "no_rate", currencies: ["AED"] },
    ]);
    const { container } = render(<MobileBudgets />);

    const line = await waitFor(() => {
      const el = container.querySelector("[data-open-month-line]");
      if (!el) throw new Error("no line yet");
      return el;
    });
    expect(line.textContent).toBe(
      "September 2026 is still open · no exchange rate for AED yet; Balance closes it by itself " +
        "once there is one",
    );
    const board = container.querySelector("[data-envelopes-board]");
    expect(board).not.toBeNull();
    expect(
      line.compareDocumentPosition(board as Node) & Node.DOCUMENT_POSITION_FOLLOWING,
    ).toBeTruthy();
  });

  it("draws no line when no past month is open", async () => {
    unclosedMock.mockResolvedValue([]);
    const { container } = render(<MobileBudgets />);

    await waitFor(() => expect(unclosedMock).toHaveBeenCalledTimes(1));
    expect(container.querySelector("[data-open-month-line]")).toBeNull();
  });
});
