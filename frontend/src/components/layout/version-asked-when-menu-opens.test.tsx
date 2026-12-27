/**
 * THE VERSION IS ASKED FOR WHEN THE MENU OPENS (#2673). The account menu is the one place the
 * header shows it, and the header asked for it on every load and every minute after, shut or open.
 */
import { describe, expect, it, vi } from "vitest";

import { fireEvent, renderWithI18n, screen } from "@/test/render";

const useSystemVersion = vi.hoisted(() =>
  vi.fn((enabled?: boolean) => ({ data: enabled ? { app_version: "9.8.7+abc" } : undefined })),
);

vi.mock("next/navigation", () => ({ usePathname: () => "/" }));
vi.mock("@/lib/auth/context", () => ({
  useAuth: () => ({ status: { username: "m" }, logout: vi.fn() }),
}));
vi.mock("@/hooks/use-offline-status", () => ({ useOfflineStatus: () => false }));
vi.mock("@/hooks/queries/system", () => ({ useSystemVersion }));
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

describe("the header's version (#2673)", () => {
  it("is not asked for while the menu is shut, and is asked for and shown once it opens", () => {
    renderWithI18n(<Header />);
    expect(useSystemVersion).toHaveBeenCalled();
    expect(useSystemVersion.mock.calls.every(([enabled]) => enabled === false)).toBe(true);

    const trigger = screen
      .getAllByRole("button")
      .find(
        (b) =>
          b.getAttribute("aria-haspopup") === "true" && b.getAttribute("aria-expanded") === "false",
      );
    if (!trigger) throw new Error("no closed account-menu trigger in the header");
    fireEvent.click(trigger);

    expect(useSystemVersion).toHaveBeenLastCalledWith(true);
    expect(screen.getByText(/v9\.8\.7/)).toBeInTheDocument();
  });
});
