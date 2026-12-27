/**
 * #1338 — a recurring payment is on the same tab on the desktop card, on the phone, in the report
 * and in the copilot: the reader's choice, then fixed cost, then subscription, and neither is fixed.
 */
import { describe, expect, it } from "vitest";

import { recurringTab } from "./recurring-tab";

const row = (over: {
  tab_override?: string | null;
  is_fixed_cost?: boolean;
  is_subscription?: boolean;
}) => ({
  tab_override: null,
  is_fixed_cost: false,
  is_subscription: false,
  ...over,
});

describe("recurringTab", () => {
  it("files by the reader's choice first", () => {
    expect(recurringTab(row({ tab_override: "subscriptions", is_fixed_cost: true }))).toBe(
      "subscriptions",
    );
    expect(recurringTab(row({ tab_override: "fixed", is_subscription: true }))).toBe("fixed");
  });

  it("then by the fixed-cost flag, then by the subscription flag", () => {
    expect(recurringTab(row({ is_fixed_cost: true, is_subscription: true }))).toBe("fixed");
    expect(recurringTab(row({ is_subscription: true }))).toBe("subscriptions");
  });

  it("files a payment with neither flag under fixed costs, where the card has always put it", () => {
    expect(recurringTab(row({}))).toBe("fixed");
  });

  it("takes a choice the screen holds before the server has it", () => {
    expect(recurringTab(row({ is_subscription: true }), "fixed")).toBe("fixed");
  });
});
