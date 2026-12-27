/**
 * The command palette opens the accounts panel through the header (#1077, F20).
 *
 * A savings goal is set on its account card in that panel, so a goal found in the palette asks for
 * the panel with a cancelable event. The header opens it and takes the event, which is how the
 * palette knows a door was there; where no header stands, as in the phone shell, the palette goes
 * to the dashboard instead.
 */
import { act } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { renderWithI18n, screen } from "@/test/render";

vi.mock("next/navigation", () => ({ usePathname: () => "/transactions" }));
vi.mock("@/lib/auth/context", () => ({
  useAuth: () => ({ status: { username: "m" }, logout: vi.fn() }),
}));
vi.mock("@/hooks/use-offline-status", () => ({ useOfflineStatus: () => false }));
vi.mock("@/hooks/queries/system", () => ({ useSystemVersion: () => ({ data: null }) }));
vi.mock("@/hooks/use-api", () => ({
  useRefreshOnSyncComplete: () => {},
  useSyncStatus: () => ({ data: null }),
  useSystemConfig: () => ({ data: null }),
  useTriggerSync: () => ({ isPending: false, mutate: vi.fn() }),
  useUpdateCheck: () => ({ data: null }),
}));
vi.mock("@/components/dashboard/accounts-panel", () => ({
  AccountsPanel: ({ open }: { open: boolean }) =>
    open ? <div data-testid="accounts-panel" /> : null,
}));
vi.mock("@/components/auth/change-password-panel", () => ({ ChangePasswordPanel: () => null }));

import { Header } from "@/components/layout/header";
import { answerFetches, NO_ANSWER } from "@/test/network-brake";

// What its screens fetch beyond this file's mocks, answered by nothing, as in CI (#1907).
beforeEach(() => answerFetches({ "/api/v1/activity/recent": NO_ANSWER }));

describe("the palette's way into the accounts panel (#1077, F20)", () => {
  it("opens the panel on the palette's event, and takes the event", () => {
    renderWithI18n(<Header />);
    expect(screen.queryByTestId("accounts-panel")).toBeNull();

    const event = new CustomEvent("kb:openAccounts", { cancelable: true });
    act(() => {
      window.dispatchEvent(event);
    });

    expect(screen.getByTestId("accounts-panel")).toBeInTheDocument();
    expect(event.defaultPrevented).toBe(true);
  });
});
