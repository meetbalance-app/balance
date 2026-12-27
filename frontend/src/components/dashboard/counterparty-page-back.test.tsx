/**
 * THE COUNTERPARTY PAGE'S BACK BUTTON LEADS SOMEWHERE WHEN THERE IS NOTHING TO GO BACK TO (#2169,
 * item 2).
 *
 * It was a bare `router.back()`. A `/counterparty/<name>` link opened in a new tab or window has
 * no entry behind it, so the button did nothing. With history it is still the browser's own step
 * back; without, it leads to the transactions, where every route to this page starts. The shape of
 * the phone settings' bar (#2158, item 2).
 */
import { fireEvent, renderWithI18n as render, screen } from "@/test/render";
import { beforeEach, describe, expect, it, vi } from "vitest";

const { overviewMock, router } = vi.hoisted(() => ({
  overviewMock: vi.fn(),
  router: { push: vi.fn(), replace: vi.fn(), back: vi.fn() },
}));

vi.mock("next/navigation", () => ({
  usePathname: () => "/counterparty/Albert%20Heijn",
  useRouter: () => router,
  useSearchParams: () => new URLSearchParams(""),
}));

vi.mock("@/lib/api", async (importOriginal) => {
  const actual = (await importOriginal()) as { api: Record<string, unknown> };
  return { ...actual, api: { ...actual.api, counterparties: { overview: overviewMock } } };
});

vi.mock("@/components/dashboard/transaction-table", () => ({
  TransactionTable: () => <div />,
}));

import { CounterpartyPage } from "./counterparty-page";

/** Open the page with this many entries in the window's history, and press Back. */
function pressBack(entries: number) {
  overviewMock.mockReturnValue(new Promise(() => {}));
  vi.spyOn(window.history, "length", "get").mockReturnValue(entries);
  render(<CounterpartyPage name="Albert Heijn" />);
  fireEvent.click(screen.getByRole("button", { name: "Back" }));
}

describe("the counterparty page's Back", () => {
  beforeEach(() => {
    router.push.mockReset();
    router.replace.mockReset();
    router.back.mockReset();
  });

  it("leads to the transactions in a fresh window, where back() has nowhere to go", () => {
    pressBack(1);
    expect(router.back).not.toHaveBeenCalled();
    expect(router.replace).toHaveBeenCalledWith("/transactions");
  });

  it("steps back with history behind it", () => {
    pressBack(3);
    expect(router.back).toHaveBeenCalledTimes(1);
    expect(router.replace).not.toHaveBeenCalled();
    expect(router.push).not.toHaveBeenCalled();
  });
});
