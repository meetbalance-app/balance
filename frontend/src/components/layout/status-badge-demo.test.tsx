/**
 * THE DEMO PILL STANDS ON THE DEMO DASHBOARD, AND ONLY THERE (#2072).
 *
 * It read `demo_mode` from `GET /system/config`, and the demo's own process answers that route
 * 404, so the pill never showed on the dashboard it describes. It showed on the reader's own one
 * instead, while a demo ran beside it, with the hint "generated sample data, not your real
 * finances" above real figures. It now reads `demo_instance` from the auth status, which only the
 * demo's process answers true.
 *
 * The header draws the status slot twice (the wide row and the phone's row), so every assertion
 * reads every occurrence: a pill dropped from one row and kept in the other is still a pill.
 */
import { beforeEach, describe, expect, it, vi } from "vitest";

import { renderWithI18n, screen } from "@/test/render";
import en from "@/lib/i18n/messages/en.json";

const state = vi.hoisted(() => ({
  status: {} as Record<string, unknown>,
  config: {} as Record<string, unknown>,
  offline: { online: true, staleMinutes: null } as { online: boolean; staleMinutes: number | null },
}));

vi.mock("next/navigation", () => ({ usePathname: () => "/" }));
vi.mock("@/lib/auth/context", () => ({
  useAuth: () => ({ status: state.status, logout: vi.fn() }),
}));
vi.mock("@/hooks/use-offline-status", () => ({ useOfflineStatus: () => state.offline }));
vi.mock("@/hooks/queries/system", () => ({ useSystemVersion: () => ({ data: null }) }));
// The household switch beside the pill (#2199) reads the region; not what this file measures.
vi.mock("@/hooks/queries/region", () => ({ useInstallationRegion: () => ({ data: undefined }) }));
vi.mock("@/hooks/use-api", () => ({
  useRefreshOnSyncComplete: () => {},
  useSyncStatus: () => ({ data: null }),
  useSystemConfig: () => state.config,
  useTriggerSync: () => ({ isPending: false, mutate: vi.fn() }),
  useUpdateCheck: () => ({ data: null }),
}));
vi.mock("@/components/dashboard/accounts-panel", () => ({ AccountsPanel: () => null }));
vi.mock("@/components/auth/change-password-panel", () => ({ ChangePasswordPanel: () => null }));

import { Header } from "@/components/layout/header";
import { answerFetches, NO_ANSWER } from "@/test/network-brake";

beforeEach(() => {
  answerFetches({ "/api/v1/activity/recent": NO_ANSWER });
  state.offline = { online: true, staleMinutes: null };
});

const demoPills = () => screen.queryAllByTitle(en.header.demoBadgeHint);

describe("the Demo pill", () => {
  it("stands on the demo dashboard, where the system config answers 404", () => {
    state.status = { demo_instance: true, username: "demo" };
    state.config = { data: undefined, isError: true };
    renderWithI18n(<Header />);

    const pills = demoPills();
    expect(pills, "one pill in each of the header's two rows").toHaveLength(2);
    for (const pill of pills) expect(pill).toHaveTextContent(en.header.demoBadge);
  });

  it("stays off your own dashboard while a demo runs beside it", () => {
    state.status = { demo_instance: false };
    state.config = { data: { demo_mode: true } };
    renderWithI18n(<Header />);

    expect(demoPills()).toHaveLength(0);
  });

  it("still gives way to Offline, the first in the slot's order", () => {
    state.status = { demo_instance: true, username: "demo" };
    state.config = { data: undefined, isError: true };
    state.offline = { online: false, staleMinutes: 5 };
    renderWithI18n(<Header />);

    expect(screen.getAllByText(en.offline.headerBadge)).toHaveLength(2);
    expect(demoPills()).toHaveLength(0);
  });
});
