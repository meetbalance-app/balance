import { beforeEach, describe, expect, it, vi } from "vitest";

import { fireEvent, renderWithI18n as render, screen, waitFor } from "@/test/render";
import type { RecurringDuplicate } from "@/lib/types";

import { DuplicateBillQuestion } from "./duplicate-bill-question";

const chooseRecurringDuplicate = vi.fn();

vi.mock("@/lib/api", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@/lib/api")>();
  return {
    ...actual,
    api: {
      ...actual.api,
      dashboard: {
        ...actual.api.dashboard,
        chooseRecurringDuplicate: (...args: unknown[]) => chooseRecurringDuplicate(...args),
      },
    },
  };
});

const asked: RecurringDuplicate = {
  key_kind: "iban",
  key_value: "NL11PLAN2991101",
  streams: "monthly:0:0:,monthly:0:0:",
  state: "suspected",
};

describe("DuplicateBillQuestion (#2991)", () => {
  beforeEach(() => {
    chooseRecurringDuplicate.mockReset();
    chooseRecurringDuplicate.mockResolvedValue({ ...asked, choice: null });
  });

  it("asks whether the payee's bills are one, and says each stays set aside until then", () => {
    render(<DuplicateBillQuestion duplicate={asked} />);
    expect(screen.getByText(/more than one bill/)).toHaveTextContent("each stays set aside");
    expect(screen.getByRole("button", { name: "Same bill, merge" })).toBeEnabled();
    expect(screen.getByRole("button", { name: "Different bills, keep both" })).toBeEnabled();
  });

  it.each([
    ["Same bill, merge", "same", "Merged into one bill"],
    ["Different bills, keep both", "separate", "Kept as separate bills"],
  ])("%s stores the answer for these bills, and Undo asks again", async (button, choice, done) => {
    render(<DuplicateBillQuestion duplicate={asked} />);
    fireEvent.click(screen.getByRole("button", { name: button }));
    await waitFor(() => expect(chooseRecurringDuplicate).toHaveBeenCalledWith(asked, choice));
    expect(await screen.findByText(done)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /undo/i }));
    await waitFor(() => expect(chooseRecurringDuplicate).toHaveBeenLastCalledWith(asked, null));
  });

  it.each([
    ["same" as const, "Set aside as one bill, at its highest amount."],
    ["separate" as const, "Set aside as separate bills."],
  ])("an answer %s is shown, and Change asks again", async (state, shown) => {
    const answered = { ...asked, state };
    render(<DuplicateBillQuestion duplicate={answered} />);
    expect(screen.getByText(shown)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Same bill, merge" })).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Change" }));
    await waitFor(() => expect(chooseRecurringDuplicate).toHaveBeenCalledWith(answered, null));
  });
});
