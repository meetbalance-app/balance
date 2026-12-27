import { renderWithI18n as render } from "@/test/render";
import { describe, expect, it } from "vitest";

import { BudgetEnvelopesCounterpart } from "./budget-envelopes-counterpart";

describe("the Budgets card's counterpart line (#909)", () => {
  it("is a plain text link to the board that names this month's envelopes", () => {
    const { container } = render(<BudgetEnvelopesCounterpart />);
    const link = container.querySelector("a");
    expect(link?.getAttribute("href")).toBe("/budgets");
    expect(link?.textContent).toBe("this month · Envelopes");
    expect(container.querySelector("button")).toBeNull();
  });
});
