/**
 * THE ACCOUNT MENU CLOSES WHEN IT HAS DONE ITS JOB (#1387). Every row closed it except Settings,
 * which only carried an href: the page changed under a menu that stayed open, because the header is
 * mounted once and a click on a link inside the menu is a click inside it. The row closes it now,
 * and so does any change of route, so the next link without a handler cannot repeat it.
 */
import { describe, expect, it, vi } from "vitest";

import { fireEvent, renderWithI18n, screen } from "@/test/render";

const nav = vi.hoisted(() => ({ path: "/" }));

vi.mock("next/navigation", () => ({ usePathname: () => nav.path }));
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

function openMenu() {
  const trigger = screen
    .getAllByRole("button")
    .find(
      (b) =>
        b.getAttribute("aria-haspopup") === "true" && b.getAttribute("aria-expanded") === "false",
    );
  if (!trigger) throw new Error("no closed account-menu trigger in the header");
  fireEvent.click(trigger);
}

const menu = () => document.querySelector('[role="menu"]');

describe("the account menu closes (#1387)", () => {
  it("when Settings is clicked", () => {
    nav.path = "/";
    renderWithI18n(<Header />);
    openMenu();
    expect(menu()).not.toBeNull();

    fireEvent.click(screen.getByRole("menuitem", { name: /^Settings$/ }));
    expect(menu()).toBeNull();
  });

  it("when the route changes without a click on one of its rows", () => {
    nav.path = "/";
    const view = renderWithI18n(<Header />);
    openMenu();
    expect(menu()).not.toBeNull();

    nav.path = "/transactions";
    view.rerender(<Header />);
    expect(menu()).toBeNull();
  });
});
