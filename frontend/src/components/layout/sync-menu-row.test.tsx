/**
 * The sync row in the account menu carries her two states and her groove (#1195).
 *
 * Her sync answer of 20 September drew a header BUTTON that grows to the left and carries a
 * counter, with a 2px groove along its bottom edge that fills with the fraction. That button does
 * not exist: since 11 September the chrome row carries the same glyph set on every screen, and the
 * sync is a row in the account menu. The owner's choice of 21 September, (b): the menu row gets the
 * groove and the counter, the 11-September rule stands, and the menu stays open while it runs.
 *
 * At rest the row says "updated <when>" through the one elapsed-time ladder (F7 — "just now" under
 * an hour); while it runs the row says "Syncing…" with "3 of 7" beside it, the account the run is
 * on out of the accounts it has, and the groove is at 3/7. The counter comes from the server
 * (`current_account_index`), never from the English progress message the row deliberately does
 * not show (#1187).
 *
 * SINCE HER A4 OF 25 SEPTEMBER 2026 THE ROW IS THE ACTIVITY ROW (#1454): the same place and the
 * same groove, carrying every long job in her five states, with her list opening under it inside
 * the menu. The last block pins those; the three above still hold for a sync alone.
 */
import { act } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { fireEvent, renderWithI18n, screen } from "@/test/render";
import { ApiError } from "@/lib/api";
import type { ActivityRecent, SyncStatus } from "@/lib/types";

let status: Partial<SyncStatus> | null = null;
const fake = vi.hoisted(() => ({
  recent: undefined as ActivityRecent | undefined,
  triggered: vi.fn(),
}));

vi.mock("next/navigation", () => ({ usePathname: () => "/settings" }));
vi.mock("@/lib/auth/context", () => ({
  useAuth: () => ({ status: { username: "m" }, logout: vi.fn() }),
}));
vi.mock("@/hooks/use-offline-status", () => ({ useOfflineStatus: () => false }));
vi.mock("@/hooks/queries/system", () => ({ useSystemVersion: () => ({ data: null }) }));
vi.mock("@/hooks/use-api", () => ({
  useRefreshOnSyncComplete: () => {},
  useSyncStatus: () => ({ data: status }),
  useSystemConfig: () => ({ data: null }),
  useTriggerSync: () => ({ isPending: false, mutate: fake.triggered }),
  useUpdateCheck: () => ({ data: null }),
}));
vi.mock("@/hooks/queries/activity", () => ({ useRecentActivity: () => ({ data: fake.recent }) }));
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

function syncRow(): HTMLElement {
  const rows = Array.from(
    document.querySelectorAll<HTMLElement>('[role="menu"] [role="menuitem"]'),
  );
  const row = rows.find((r) => /sync/i.test(r.textContent ?? ""));
  if (!row) throw new Error(`no sync row among: ${rows.map((r) => r.textContent).join(" | ")}`);
  return row;
}

/** The first row of the menu's first group, whatever it says: the sync row, found by its place. */
function activityRow(): HTMLElement {
  const row = document.querySelector<HTMLElement>(
    '[role="menu"] [data-menu-group="app"] [role="menuitem"]',
  );
  if (!row) throw new Error("no row in the account menu's first group");
  return row;
}

const minutesAgo = (m: number) => new Date(Date.now() - m * 60_000).toISOString();

beforeEach(() => {
  fake.recent = undefined;
  fake.triggered.mockClear();
});

describe("the sync row in the account menu (#1195, her two states)", () => {
  it("at rest says when it last ran, through the one elapsed-time ladder — and draws no groove", () => {
    status = {
      status: "ok",
      is_syncing: false,
      last_sync_at: new Date(Date.now() - 20 * 60 * 1000).toISOString(),
      last_success_at: new Date(Date.now() - 20 * 60 * 1000).toISOString(),
      accounts_total: 7,
    };
    const { unmount } = renderWithI18n(<Header />);
    openMenu();
    const row = syncRow();
    /* The WORD is this row's; the rung after it is the one elapsed-time ladder's (F7,
       `formatRelativeTime`, pinned in utils.test.ts) — "updated just now" once that ladder lands. */
    expect(row.textContent, "her rest state: the word, then when").toMatch(
      /updated (.+ ago|just now)/,
    );
    expect(row.querySelector("[data-menu-progress]"), "no groove while nothing runs").toBeNull();
    unmount();
  });

  it("while it runs says which account of how many, and fills the groove to that fraction", () => {
    status = {
      status: "ok",
      is_syncing: true,
      phase: "transactions",
      current_account_name: "Boodschappen",
      accounts_total: 7,
      current_account_index: 3,
      transactions_synced: 120,
      progress_message: "Fetching transactions 3/7",
      last_sync_at: new Date(Date.now() - 3 * 3600 * 1000).toISOString(),
      last_success_at: new Date(Date.now() - 3 * 3600 * 1000).toISOString(),
    };
    const { unmount } = renderWithI18n(<Header />);
    openMenu();
    const row = syncRow();
    expect(row.textContent, "her busy state: Syncing · 3 of 7").toMatch(/Syncing/);
    expect(row.textContent).toMatch(/3 of 7/);
    expect(row.textContent, "the counter is the server's, not the English message").not.toMatch(
      /3\/7/,
    );
    expect(row.textContent, "and not the rest state's word").not.toMatch(/updated/);
    const groove = row.querySelector<HTMLElement>("[data-menu-progress]");
    expect(groove, "the 2px groove is drawn").not.toBeNull();
    expect(groove?.getAttribute("data-menu-progress"), "filled to three sevenths").toBe("43");
    expect(
      groove?.className,
      "two pixels, along the bottom edge, absolute so nothing moves",
    ).toContain("h-[2px]");
    expect(groove?.className).toContain("absolute");
    expect(groove?.className).toContain("bottom-0");
    // jsdom 30 keeps the full fraction, jsdom 31 rounds a percentage to four decimals.
    const filled = (groove?.firstElementChild as HTMLElement | null)?.style.width ?? "";
    expect(filled).toMatch(/%$/);
    expect(Number.parseFloat(filled)).toBeCloseTo((3 / 7) * 100, 3);
    expect(row.getAttribute("title"), "the full sentence keeps its place in the title").toMatch(
      /Boodschappen/,
    );
    unmount();
  });

  it("keeps the groove full through the short phases after the accounts, and empty before them", () => {
    status = { status: "ok", is_syncing: true, phase: "matching", accounts_total: 7 };
    const view = renderWithI18n(<Header />);
    openMenu();
    expect(
      syncRow().querySelector("[data-menu-progress]")?.getAttribute("data-menu-progress"),
    ).toBe("100");
    view.unmount();

    status = { status: "ok", is_syncing: true, phase: "session", accounts_total: 0 };
    const early = renderWithI18n(<Header />);
    openMenu();
    const row = syncRow();
    expect(row.querySelector("[data-menu-progress]")?.getAttribute("data-menu-progress")).toBe("0");
    expect(row.textContent, "before the accounts there is no counter to show").not.toMatch(/ of /);
    early.unmount();
  });
});

describe("the sync row is the activity row (#1454, her A4)", () => {
  beforeEach(() => {
    status = { status: "ok", is_syncing: false, last_success_at: minutesAgo(20) };
    fake.recent = { running: [], finished: [] };
  });

  it("follows the import the server runs: its word, its rows so far, and the groove (#1541)", () => {
    fake.recent = {
      running: [{ kind: "import", phase: "save", done: 1240, total: 3000, file: "ing-2026.csv" }],
      finished: [],
    };
    const { unmount } = renderWithI18n(<Header />);
    openMenu();
    expect(activityRow().textContent).toBe("Importing1,240 of 3,000");
    expect(
      activityRow().querySelector("[data-menu-progress]")?.getAttribute("data-menu-progress"),
    ).toBe("41");
    fireEvent.click(activityRow());
    expect(
      document.querySelector('[data-activity-running="import"]')?.textContent,
      "the file it is on",
    ).toContain("Importing ing-2026.csv");
    unmount();
  });

  it("says one outcome for all the files once the import stops running (#1541)", () => {
    const first = {
      id: "event:21",
      kind: "import" as const,
      finished_at: minutesAgo(0),
      failed: false,
      detail: { filename: "ing-2026.csv", imported: 1200 },
    };
    fake.recent = {
      running: [{ kind: "import", phase: "read", done: 1200, total: 3000, file: "abn-2026.csv" }],
      finished: [],
    };
    const view = renderWithI18n(<Header />);
    openMenu();
    // The first file is in and the second is going: the row still says it runs.
    fake.recent = { running: fake.recent.running, finished: [first] };
    view.rerender(<Header />);
    expect(activityRow().textContent).toBe("Importing1,200 of 3,000");
    fake.recent = {
      running: [],
      finished: [
        {
          id: "event:22",
          kind: "import",
          finished_at: minutesAgo(0),
          failed: false,
          detail: { filename: "abn-2026.csv", imported: 1800 },
        },
        first,
      ],
    };
    view.rerender(<Header />);
    expect(activityRow().textContent, "one outcome for all the files").toBe(
      "Import done3,000 transactions",
    );
    view.unmount();
  });

  it("keeps a failed import on the row and in the list, from the server's log (#1541)", () => {
    fake.recent = {
      running: [],
      finished: [
        {
          id: "event:23",
          kind: "import",
          finished_at: minutesAgo(2),
          failed: true,
          detail: { filename: "ing-2026.csv", error: "Target account not found." },
        },
      ],
    };
    const { unmount } = renderWithI18n(<Header />);
    openMenu();
    expect(activityRow().textContent).toBe("Import failed");
    expect(activityRow().querySelector("[data-menu-dot]")).not.toBeNull();
    fireEvent.click(activityRow());
    const line = document.querySelector('[data-activity-outcome="import"]')?.textContent;
    expect(line).toMatch(/^Import failed · ing-2026\.csv.+ · Target account not found\.$/);
    unmount();
  });

  it("with more than one job says how many, and the groove follows the one furthest from done", () => {
    status = {
      status: "ok",
      is_syncing: true,
      phase: "transactions",
      accounts_total: 7,
      current_account_index: 3,
    };
    fake.recent = {
      running: [{ kind: "recategorize", phase: "categories", done: 1240, total: 26000 }],
      finished: [],
    };
    const { unmount } = renderWithI18n(<Header />);
    openMenu();
    expect(activityRow().textContent).toBe("2 tasks running");
    expect(
      activityRow().querySelector("[data-menu-progress]")?.getAttribute("data-menu-progress"),
      "the re-sort, at 1,240 of 26,000",
    ).toBe("5");
    unmount();
  });

  it("says how a job ended for the strip's eight seconds, then rests", () => {
    vi.useFakeTimers();
    try {
      const view = renderWithI18n(<Header />);
      openMenu();
      fake.recent = {
        running: [],
        finished: [
          {
            id: "event:9",
            kind: "sync",
            finished_at: minutesAgo(0),
            failed: false,
            detail: { accounts: 3, transactions: 14 },
          },
        ],
      };
      view.rerender(<Header />);
      expect(activityRow().textContent).toBe("Sync done14 new");
      act(() => {
        vi.advanceTimersByTime(7_900);
      });
      expect(activityRow().textContent).toBe("Sync done14 new");
      act(() => {
        vi.advanceTimersByTime(200);
      });
      expect(activityRow().textContent).toMatch(/^Syncupdated/);
      view.unmount();
    } finally {
      vi.useRealTimers();
    }
  });

  it("keeps a failure on the row until the reader opens the list, and the menu stays open", () => {
    fake.recent = {
      running: [],
      finished: [
        {
          id: "event:4",
          kind: "sync",
          finished_at: minutesAgo(30),
          failed: true,
          detail: { error: "Consent expired" },
        },
      ],
    };
    const { unmount } = renderWithI18n(<Header />);
    openMenu();
    expect(activityRow().textContent).toBe("Sync failed");
    expect(activityRow().querySelector("[data-menu-dot]"), "her danger dot").not.toBeNull();

    fireEvent.click(activityRow());
    expect(document.querySelector('[role="menu"]'), "the menu stays open").not.toBeNull();
    expect(document.querySelector('[role="menu"] [data-activity-list]')?.textContent).toContain(
      "Consent expired",
    );
    expect(activityRow().querySelector("[data-menu-dot]"), "opened is read").toBeNull();
    unmount();
  });

  it("puts the failure on the avatar while the menu is shut, until the list has been opened", () => {
    fake.recent = {
      running: [],
      finished: [
        { id: "event:5", kind: "sync", finished_at: minutesAgo(30), failed: true, detail: {} },
      ],
    };
    const { unmount } = renderWithI18n(<Header />);
    const avatar = () =>
      screen.getAllByRole("button").find((b) => b.getAttribute("aria-haspopup") === "true")!;
    expect(avatar().querySelector("[data-avatar-dot]"), "her dot on the avatar").not.toBeNull();
    expect(avatar()).toHaveAccessibleName("m, 1 task failed");

    openMenu();
    expect(avatar().querySelector("[data-avatar-dot]"), "opening the menu alone").not.toBeNull();
    fireEvent.click(activityRow());
    expect(avatar().querySelector("[data-avatar-dot]"), "the list has been opened").toBeNull();
    expect(avatar()).toHaveAccessibleName("m");
    unmount();
  });

  it("leaves the avatar alone when a job finished well", () => {
    fake.recent = {
      running: [],
      finished: [
        { id: "event:6", kind: "sync", finished_at: minutesAgo(30), failed: false, detail: {} },
      ],
    };
    const { unmount } = renderWithI18n(<Header />);
    expect(document.querySelector("[data-avatar-dot]")).toBeNull();
    unmount();
  });

  it("opens her list under the row, newest first, and Sync now does what the row's click did", () => {
    fake.recent = {
      running: [{ kind: "recategorize", phase: "categories", done: 1240, total: 26000 }],
      finished: [
        {
          id: "event:3",
          kind: "sync",
          finished_at: minutesAgo(5),
          failed: false,
          detail: { accounts: 3, transactions: 14 },
        },
        {
          id: "event:2",
          kind: "recategorize",
          finished_at: minutesAgo(40),
          failed: false,
          detail: { moved: 212 },
        },
        {
          id: "event:1",
          kind: "import",
          finished_at: minutesAgo(90),
          failed: false,
          detail: { filename: "ing-2026.csv", imported: 3000 },
        },
      ],
    };
    const { unmount } = renderWithI18n(<Header />);
    openMenu();
    expect(activityRow().textContent).toBe("Re-sorting1,240 of 26,000");

    fireEvent.click(activityRow());
    expect(activityRow().getAttribute("aria-expanded")).toBe("true");
    const list = document.querySelector<HTMLElement>('[role="menu"] [data-activity-list]');
    expect(list, "the list opens inside the menu, under the row").not.toBeNull();
    expect(list!.querySelector('[data-activity-running="recategorize"]')?.textContent).toContain(
      "Re-sorting · Filing transactions",
    );
    const lines = Array.from(
      list!.querySelectorAll("[data-activity-outcome]"),
      (el) => el.textContent,
    );
    expect(lines).toHaveLength(3);
    expect(lines[0]).toMatch(/^Sync · 3 accounts.+ · 14 new$/);
    expect(lines[1]).toMatch(/^Re-sorted.+ · 212 changed$/);
    expect(lines[2]).toMatch(/^Import · ing-2026\.csv.+ · 3,000 new$/);

    fireEvent.click(screen.getByRole("button", { name: "Sync now" }));
    expect(fake.triggered).toHaveBeenCalledTimes(1);
    unmount();
  });

  it("says Sync now was refused, since a refused start never reaches the list (#2251)", () => {
    const quiet = vi.spyOn(console, "error").mockImplementation(() => {});
    const refusal = "Enable Banking is not configured on this machine.";
    fake.triggered
      .mockImplementationOnce((_vars?: unknown, opts?: { onError?: (e: Error) => void }) =>
        opts?.onError?.(new ApiError(400, refusal, "sync.not_configured")),
      )
      .mockImplementationOnce((_vars?: unknown, opts?: { onError?: (e: Error) => void }) =>
        opts?.onError?.(new ApiError(429, "Too many sync requests.")),
      );
    renderWithI18n(<Header />);
    openMenu();
    fireEvent.click(activityRow());
    expect(screen.queryByRole("alert")).toBeNull();

    // Not configured: the reader's own sentence and the way to the help section that says what to
    // do; the backend's sentence goes to the console, never onto the screen.
    fireEvent.click(screen.getByRole("button", { name: "Sync now" }));
    const alert = screen.getByRole("alert");
    expect(alert.textContent).toContain("Sync failed");
    expect(alert.textContent).not.toContain(refusal);
    expect(alert.querySelector("a")?.getAttribute("href")).toBe(
      "/help?p=errors#sync-not-configured",
    );
    expect(activityRow().textContent).toContain("Sync failed");

    // Any other refusal says it failed, without a link to the wrong section.
    fireEvent.click(screen.getByRole("button", { name: "Sync now" }));
    expect(screen.getByRole("alert").textContent).toBe("Sync failed");
    expect(screen.getByRole("alert").querySelector("a")).toBeNull();

    // The next press starts clean, and one that is accepted leaves no refusal behind.
    fireEvent.click(screen.getByRole("button", { name: "Sync now" }));
    expect(screen.queryByRole("alert")).toBeNull();
    expect(activityRow().textContent).not.toContain("Sync failed");
    quiet.mockRestore();
  });

  it("says why a retrain failed, and cuts no line of the list (#1660)", () => {
    fake.recent = {
      running: [],
      finished: [
        {
          id: "retrain:mlrun_bad",
          kind: "retrain",
          finished_at: minutesAgo(3),
          failed: true,
          detail: { error: "database is locked" },
        },
        {
          id: "retrain:mlrun_ok",
          kind: "retrain",
          finished_at: minutesAgo(4),
          failed: false,
          detail: { samples: 613 },
        },
      ],
    };
    const { unmount } = renderWithI18n(<Header />);
    openMenu();
    fireEvent.click(activityRow());
    const list = document.querySelector<HTMLElement>('[role="menu"] [data-activity-list]')!;
    const lines = Array.from(list.querySelectorAll("[data-activity-outcome]"));
    expect(lines).toHaveLength(2);
    expect(lines[0]?.textContent).toMatch(/^Retrain failed.+ · database is locked$/);
    expect(lines[1]?.textContent).toMatch(/^Model retrained.+ · 613 /);
    // In the menu's width both halves of a line used to end in an ellipsis; a line now wraps.
    expect(list.querySelectorAll(".truncate")).toHaveLength(0);
    unmount();
  });
});
