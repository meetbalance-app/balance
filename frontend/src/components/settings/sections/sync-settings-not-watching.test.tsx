import { renderWithI18n as render, screen } from "@/test/render";
import { beforeEach, describe, expect, it, vi } from "vitest";
import type { BankSessionsList } from "@/lib/types";

/**
 * "BALANCE IS NOT LOOKING" NEEDS A BANK THAT SHOULD BE LOOKED AT (#1296, reopened).
 * "Last" is the durable last success now and it outlives a disconnect — the activity
 * log keeps the newest success past its thirty days — while the scheduler parks the sync when no
 * bank is linked, so a null next run is the right answer there. Read from the date alone, the
 * notice fired on an install that was correctly not syncing, and the topic still promised a
 * schedule.
 */

const LINKED: BankSessionsList = {
  sessions: [
    {
      session_id: "sess-1",
      accounts: [],
      valid_until: "2026-12-01T00:00:00Z",
      reconnect_required: false,
      no_accounts_from_bank: false,
      aspsp_name: "Test Bank",
      aspsp_country: "NL",
      psu_type: "personal",
      can_disconnect: true,
      source: "session",
    },
  ],
  total: 1,
};
const DISCONNECTED: BankSessionsList = { sessions: [], total: 0 };
const sessions = { current: DISCONNECTED };

vi.mock("@/hooks/use-api", async (importOriginal) => {
  const stub = () => ({
    data: undefined,
    isLoading: false,
    isPending: false,
    mutate: vi.fn(),
    mutateAsync: vi.fn(),
  });
  const actual = (await importOriginal()) as Record<string, unknown>;
  return {
    ...Object.fromEntries(Object.keys(actual).map((name) => [name, vi.fn(stub)])),
    useSystemConfig: () => ({ data: { sync_interval_hours: 6 } }),
    // The scheduler has no next run: parked, or gone.
    useSystemHealth: () => ({ data: { next_sync_at: null } }),
    useSyncStatus: () => ({
      data: { last_success_at: "2026-09-20T06:00:00Z", last_attempt_failed_at: null },
    }),
    useSyncSessions: () => ({ data: sessions.current }),
  };
});

import { SyncSettingsSection } from "./sync-settings";
import { SettingsChromeProvider } from "../settings-chrome";

type Chrome = Parameters<typeof SettingsChromeProvider>[0]["value"];

function chrome(setTopicState: Chrome["setTopicState"]): Chrome {
  return {
    headless: false,
    actionHost: null,
    intro: null,
    hostRef: () => {},
    helpHost: null,
    helpHostRef: () => {},
    topicState: null,
    setTopicState,
    introOverride: null,
    setIntroOverride: () => {},
  };
}

beforeEach(() => {
  sessions.current = DISCONNECTED;
});

describe("the sync screen's watch notice waits for a linked bank", () => {
  it("stays silent after a disconnect, however recent the last success", () => {
    render(<SyncSettingsSection />);
    expect(screen.queryByText("Balance is not looking")).toBeNull();
  });

  it("speaks when a linked bank has no next run", () => {
    sessions.current = LINKED;
    render(<SyncSettingsSection />);
    expect(screen.getByText("Balance is not looking")).toBeInTheDocument();
  });

  it("promises no schedule in the topic head after a disconnect", () => {
    const setTopicState = vi.fn();
    render(
      <SettingsChromeProvider value={chrome(setTopicState)}>
        <SyncSettingsSection />
      </SettingsChromeProvider>,
    );
    expect(setTopicState.mock.calls.filter(([state]) => state !== null)).toEqual([]);
  });

  it("names the interval in the topic head while a bank is linked", () => {
    sessions.current = LINKED;
    const setTopicState = vi.fn();
    render(
      <SettingsChromeProvider value={chrome(setTopicState)}>
        <SyncSettingsSection />
      </SettingsChromeProvider>,
    );
    expect(setTopicState).toHaveBeenCalledWith(
      expect.objectContaining({ badge: expect.any(String) }),
    );
  });
});
