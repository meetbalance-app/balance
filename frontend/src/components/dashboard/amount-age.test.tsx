import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { renderWithI18n as render } from "@/test/render";
import type { AccountRead } from "@/lib/types";

// As German, Danish and a dozen more languages write it.
vi.mock("@/lib/utils", async (original) => ({
  ...(await original<object>()),
  formatRelativeTime: () => "19. Dez.",
}));

import { AmountBehind } from "./amount-age";

describe("the warning under Safe to spend", () => {
  beforeEach(() => {
    vi.useFakeTimers({ toFake: ["Date"] });
    vi.setSystemTime(new Date(2026, 11, 28, 12));
  });
  afterEach(() => vi.useRealTimers());

  it("closes its sentence with one full stop where a date ends in one", () => {
    const account = {
      id: "a1",
      name: "Girokonto",
      is_active: true,
      is_manual: false,
      currency: "EUR",
      last_synced: "2026-12-19T08:00:00Z",
    } as unknown as AccountRead;
    const { container } = render(<AmountBehind accounts={[account]} />);
    expect(container.textContent).toMatch(/19\. Dez\. [A-Z]/);
  });
});
