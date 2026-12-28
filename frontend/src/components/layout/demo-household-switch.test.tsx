/**
 * The Demo pill is the demo's menu of households (#2199). It offers both, checks the one on screen,
 * and a choice of the other one signs in at that household's backend, takes the previous
 * household's figures out of the browser, and only then loads the page naming it. The header draws
 * it in place of the plain pill, and only in the demo.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act, fireEvent } from "@testing-library/react";

import { renderWithI18n, screen } from "@/test/render";
import en from "@/lib/i18n/messages/en.json";

const state = vi.hoisted(() => ({
  region: undefined as { country: string } | undefined,
  status: {} as Record<string, unknown>,
  calls: [] as string[],
}));

vi.mock("@/hooks/queries/region", () => ({
  useInstallationRegion: () => ({ data: state.region }),
}));
vi.mock("@/lib/auth/sign-out-purge", () => ({
  purgeSignedInData: vi.fn(async () => {
    state.calls.push("purge");
  }),
}));
vi.mock("next/navigation", () => ({ usePathname: () => "/" }));
vi.mock("@/lib/auth/context", () => ({
  useAuth: () => ({ status: state.status, logout: vi.fn() }),
}));
vi.mock("@/hooks/use-offline-status", () => ({
  useOfflineStatus: () => ({ online: true, staleMinutes: null }),
}));
vi.mock("@/hooks/queries/system", () => ({ useSystemVersion: () => ({ data: null }) }));
vi.mock("@/hooks/use-api", () => ({
  useRefreshOnSyncComplete: () => {},
  useSyncStatus: () => ({ data: null }),
  useSystemConfig: () => ({ data: undefined }),
  useTriggerSync: () => ({ isPending: false, mutate: vi.fn() }),
  useUpdateCheck: () => ({ data: null }),
}));
vi.mock("@/components/dashboard/accounts-panel", () => ({ AccountsPanel: () => null }));
vi.mock("@/components/auth/change-password-panel", () => ({ ChangePasswordPanel: () => null }));

import { DemoHouseholdSwitch } from "@/components/layout/demo-household-switch";
import { Header } from "@/components/layout/header";
import { answerFetches, NO_ANSWER } from "@/test/network-brake";

const pills = () => screen.queryAllByTestId("demo-household-switch");
const item = (name: string) => screen.getByRole("menuitemradio", { name });

function openMenu() {
  fireEvent.click(pills()[0]!);
}

describe("the Demo pill's households", () => {
  beforeEach(() => {
    state.region = { country: "NL" };
    state.calls = [];
  });
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("says Demo, and opens a menu with both households", () => {
    renderWithI18n(<DemoHouseholdSwitch />);
    expect(pills()[0]).toHaveTextContent(en.header.demoBadge);
    expect(screen.queryByRole("menu")).toBeNull();
    openMenu();
    expect(item(en.header.demoSwitchToNl)).toBeInTheDocument();
    expect(item(en.header.demoSwitchToUs)).toBeInTheDocument();
  });

  it("checks the household on screen", () => {
    const { unmount } = renderWithI18n(<DemoHouseholdSwitch />);
    openMenu();
    expect(item(en.header.demoSwitchToNl)).toHaveAttribute("aria-checked", "true");
    expect(item(en.header.demoSwitchToUs)).toHaveAttribute("aria-checked", "false");
    unmount();
    state.region = { country: "US" };
    renderWithI18n(<DemoHouseholdSwitch />);
    openMenu();
    expect(item(en.header.demoSwitchToUs)).toHaveAttribute("aria-checked", "true");
  });

  it("checks neither on the recorded demo's third household, and lets both be chosen", async () => {
    document.documentElement.dataset.recordedHousehold = "tight";
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => new Response("{}", { status: 200 })),
    );
    const load = vi.fn();
    renderWithI18n(<DemoHouseholdSwitch load={load} />);
    openMenu();
    expect(item(en.header.demoSwitchToNl)).toHaveAttribute("aria-checked", "false");
    await act(async () => fireEvent.click(item(en.header.demoSwitchToNl)));
    delete document.documentElement.dataset.recordedHousehold;
    expect(load).toHaveBeenCalledWith(expect.stringContaining("household=nl"));
  });

  it("signs in at the other household, clears the previous one's figures, then loads the page", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async (url: string) => {
        state.calls.push(`fetch ${url}`);
        return new Response("{}", { status: 200 });
      }),
    );
    const load = vi.fn((url: string) => state.calls.push(`load ${url}`));

    renderWithI18n(<DemoHouseholdSwitch load={load} />);
    openMenu();
    await act(async () => {
      fireEvent.click(item(en.header.demoSwitchToUs));
    });

    expect(state.calls).toEqual([
      "fetch /api/v1/auth/demo-login?household=us",
      "purge",
      "load /?household=us",
    ]);
  });

  it("does nothing for the household already on screen", async () => {
    const fetchMock = vi.fn();
    vi.stubGlobal("fetch", fetchMock);
    const load = vi.fn();

    renderWithI18n(<DemoHouseholdSwitch load={load} />);
    openMenu();
    await act(async () => {
      fireEvent.click(item(en.header.demoSwitchToNl));
    });

    expect(fetchMock).not.toHaveBeenCalled();
    expect(load).not.toHaveBeenCalled();
    expect(screen.queryByRole("menu")).toBeNull();
  });

  it("names the household even before the one on screen is known", async () => {
    state.region = undefined;
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => new Response("{}", { status: 200 })),
    );
    const load = vi.fn();

    renderWithI18n(<DemoHouseholdSwitch load={load} />);
    openMenu();
    await act(async () => {
      fireEvent.click(item(en.header.demoSwitchToNl));
    });

    expect(load).toHaveBeenCalledWith("/?household=nl");
  });

  it("still loads the other household when the sign-in fails", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => {
        throw new Error("offline");
      }),
    );
    const load = vi.fn();

    renderWithI18n(<DemoHouseholdSwitch load={load} />);
    openMenu();
    await act(async () => {
      fireEvent.click(item(en.header.demoSwitchToUs));
    });

    expect(state.calls).toContain("purge");
    expect(load).toHaveBeenCalledWith("/?household=us");
  });
});

describe("the Demo pill in the header", () => {
  beforeEach(() => {
    state.region = { country: "NL" };
    answerFetches({ "/api/v1/activity/recent": NO_ANSWER });
  });

  it("is the one demo control in each of the header's two rows", () => {
    state.status = { demo_instance: true, username: "demo" };
    renderWithI18n(<Header />);
    expect(pills(), "one in each of the header's two rows").toHaveLength(2);
    expect(screen.queryAllByTitle(en.header.demoBadgeHint)).toHaveLength(2);
  });

  it("never shows outside the demo", () => {
    state.status = { demo_instance: false };
    renderWithI18n(<Header />);
    expect(pills()).toHaveLength(0);
  });
});
