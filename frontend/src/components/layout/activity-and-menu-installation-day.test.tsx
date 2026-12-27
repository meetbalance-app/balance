/**
 * THE ACTIVITY LIST'S "TODAY" AND THE ACCOUNT MENU'S YEAR ARE THE INSTALLATION'S (#2157).
 *
 * The list printed a clock time alone for a job that ended today and asked
 * `at.toDateString() === new Date().toDateString()`; the menu's foot printed
 * `new Date().getFullYear()`. Both read the browser's calendar, so a reader in another zone than
 * the installation (and the runner, in UTC) stood on the other side of midnight, or of New Year.
 * Here the installation is in New York and the browser's clock is past UTC midnight.
 */
import { afterEach, describe, expect, it, vi } from "vitest";

import { fireEvent, renderWithI18n, screen } from "@/test/render";
import { DEFAULT_REGION, setInstallationRegion } from "@/lib/installation-region";
import { formatTimeOfDay } from "@/lib/utils";

vi.mock("next/navigation", () => ({ usePathname: () => "/" }));
vi.mock("@/lib/auth/context", () => ({
  useAuth: () => ({ status: { username: "m" }, logout: vi.fn() }),
}));
vi.mock("@/hooks/use-offline-status", () => ({ useOfflineStatus: () => false }));
vi.mock("@/hooks/queries/system", () => ({ useSystemVersion: () => ({ data: null }) }));
vi.mock("@/hooks/queries/activity", () => ({ useRecentActivity: () => ({ data: undefined }) }));
vi.mock("@/hooks/use-api", () => ({
  useRefreshOnSyncComplete: () => {},
  useSyncStatus: () => ({ data: null }),
  useSystemConfig: () => ({ data: null }),
  useTriggerSync: () => ({ isPending: false, mutate: vi.fn() }),
  useUpdateCheck: () => ({ data: null }),
}));
vi.mock("@/components/dashboard/accounts-panel", () => ({ AccountsPanel: () => null }));
vi.mock("@/components/auth/change-password-panel", () => ({ ChangePasswordPanel: () => null }));

import { Header } from "@/components/layout/header";
import { ActivityList } from "@/components/layout/activity-row";

function inNewYork(now: string) {
  vi.useFakeTimers({ toFake: ["Date"] });
  vi.setSystemTime(new Date(now));
  setInstallationRegion({ ...DEFAULT_REGION, timeZone: "America/New_York", chosen: true });
}

afterEach(() => {
  setInstallationRegion(DEFAULT_REGION);
  vi.useRealTimers();
});

describe("the installation's day in the header (#2157)", () => {
  it("lists a job that ended today in New York with its clock time alone", () => {
    // 23:30 on 30 September in New York; the sync ended at 17:00 that day, which in UTC (and in
    // Amsterdam) was 30 September while now is 1 October.
    inNewYork("2026-10-01T03:30:00Z");
    const finishedAt = "2026-09-30T21:00:00Z";
    const activity = {
      running: [],
      finished: [{ id: "s1", kind: "sync", finished_at: finishedAt, failed: false, detail: {} }],
      syncing: false,
    } as unknown as Parameters<typeof ActivityList>[0]["activity"];
    const { container } = renderWithI18n(<ActivityList activity={activity} onSyncNow={() => {}} />);
    const row = container.querySelector("[data-activity-outcome='sync']");
    expect(row?.lastElementChild?.textContent).toBe(formatTimeOfDay(new Date(finishedAt)));
  });

  it("dates the account menu's foot in the installation's year", () => {
    // 20:30 on 31 December 2026 in New York, already 2027 in UTC (and in Amsterdam).
    inNewYork("2027-01-01T01:30:00Z");
    renderWithI18n(<Header />);
    const trigger = screen
      .getAllByRole("button")
      .find((b) => b.getAttribute("aria-haspopup") === "true");
    if (!trigger) throw new Error("no account-menu trigger in the header");
    fireEvent.click(trigger);
    const menu = document.querySelector('[role="menu"]');
    expect(menu?.textContent).toContain("© 2026");
    expect(menu?.textContent).not.toContain("© 2027");
  });
});
