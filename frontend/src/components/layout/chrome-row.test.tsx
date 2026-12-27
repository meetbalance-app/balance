/**
 * The chrome row is the SHELL's, and nothing page-dependent stands in it (designer, 9 September).
 *
 * WHY THIS FILE EXISTS. Her complete header ends the row at the language and the avatar, and puts
 * the board's state one band lower, on the page head. Her sentence for it — "de kopbalk zelf is nu
 * op elk scherm gelijk" — is true because the Zen switch LEFT the row, and it was first read the
 * other way round: the switch was moved INTO the chrome row and the whole suite stayed green,
 * 1808 tests, because the desktop header had no test file at all.
 *
 * So these pin the shape rather than a control: the row carries exactly one rule, and the board's
 * state is not in it. A move nothing asserts can be made twice.
 */
import { beforeEach, describe, expect, it, vi } from "vitest";

import { renderWithI18n, screen } from "@/test/render";

vi.mock("next/navigation", () => ({ usePathname: () => "/settings" }));
vi.mock("@/lib/auth/context", () => ({
  useAuth: () => ({ status: { username: "m" }, logout: vi.fn() }),
}));
vi.mock("@/hooks/use-offline-status", () => ({ useOfflineStatus: () => false }));
vi.mock("@/hooks/queries/system", () => ({ useSystemVersion: () => ({ data: null }) }));
/* THE HOOKS THE HEADER ACTUALLY CALLS, named one by one rather than blanket-stubbed. A factory
   that returns a bare `vi.fn()` for everything hands back `undefined` where the header expects a
   query object, and the first `.data` throws inside a render — which reads as a broken component
   rather than as a missing mock. */
vi.mock("@/hooks/use-api", () => ({
  useRefreshOnSyncComplete: () => {},
  useSyncStatus: () => ({ data: null }),
  useSystemConfig: () => ({ data: null }),
  useTriggerSync: () => ({ isPending: false, mutate: vi.fn() }),
  useUpdateCheck: () => ({ data: null }),
}));
/* The two panels the header can open are whole screens of their own and neither is under test;
   stubbing the components rather than the module keeps the header's own tree real. */
vi.mock("@/components/dashboard/accounts-panel", () => ({ AccountsPanel: () => null }));
vi.mock("@/components/auth/change-password-panel", () => ({ ChangePasswordPanel: () => null }));

import { Header } from "@/components/layout/header";
import { answerFetches, NO_ANSWER } from "@/test/network-brake";

// What its screens fetch beyond this file's mocks, answered by nothing, as in CI (#1907).
beforeEach(() => answerFetches({ "/api/v1/activity/recent": NO_ANSWER }));

describe("the chrome row", () => {
  it("carries nothing that belongs to a page — the board's state is not in it", () => {
    /* `/settings` on purpose: whatever this row draws, it draws on every screen. The switch that
       used to reach it through `HeaderPortal slot="state"` now stands on the dashboard's own page
       head, where the notices about that board already are. */
    const { unmount } = renderWithI18n(<Header />);
    expect(
      screen.queryByLabelText(/dashboard detail/i),
      "the board's state does not stand in the app's chrome",
    ).toBeNull();
    unmount();
  });

  it("carries exactly one rule, and it is the one help stands behind", () => {
    /* ONE, not two. A second rule was added here while the switch was, and it went with it: the
       rule that separates the app's notices from the board's state belongs beside them, on the
       page head. This one says something else — help changes where you are, everything to its
       right changes what you are looking at. */
    const { container, unmount } = renderWithI18n(<Header />);
    const row = container.querySelector("div.hidden.md\\:flex");
    expect(row, "the wide chrome row is rendered").not.toBeNull();
    const rules = row!.querySelectorAll("span.bg-border-strong");
    expect(rules.length, "exactly one rule in the wide row").toBe(1);
    // 25 since her table of 11 September took the chrome up a notch — three short of the 28 box,
    // where it used to be two short of 24. The relationship is hers; only the pair moved.
    expect(rules[0]!.className, "25px, three short of the 28px box").toContain("h-[25px]");
    expect(rules[0]!.className, "and one pixel wide").toContain("w-px");
    unmount();
  });

  it("draws the avatar's letter at 500 — her K4, initials and badges", () => {
    /* "Initialen en badges → 500 … de avatar in de kopbalk", her card-and-weight decision of 12
       September: the hierarchy sat in weight instead of size, "en dan schreeuwt alles even hard".
       The avatar carried 600 for three days after the amounts and the micro-labels had moved. */
    const { unmount } = renderWithI18n(<Header />);
    const avatar = screen.getByRole("button", { name: "m" });
    expect(avatar.className).toContain("font-medium");
    expect(avatar.className).not.toContain("font-semibold");
    unmount();
  });
});
