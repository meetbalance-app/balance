import { renderWithI18n as render, screen, fireEvent, waitFor } from "@/test/render";
import { beforeEach, describe, expect, it, vi } from "vitest";
import type { ActivityEvent, ActivityFilter, ActivityPage } from "@/lib/types";

/* A DAY IN THE MIDDLE OF A MONTH, fixed before `TODAY` below is read. The picker opens on the
   running month, and on the 1st it held one day to click, so the two-click range test was red on
   the first of every month. Only `Date` is faked; the timers `waitFor` uses stay real. */
vi.hoisted(() => {
  vi.useFakeTimers({ toFake: ["Date"] });
  vi.setSystemTime(new Date(2026, 8, 17, 12, 0, 0));
});

/**
 * THE ACTIVITY LOG, her panel 39 of 19 September 2026 (second version, the same day) and the
 * owner's ruling: one row per thing that happened, four columns, loud only on a failure, four
 * filters side by side — search, kind, a date range, failures as a checkbox — pages of a hundred
 * with the range and the pages in the foot, and two empty states told apart by the whole window
 * rather than by the filter row.
 */

const TODAY = new Date();
const iso = (d: Date) => d.toISOString();
/** The LOCAL calendar day, the way the screen writes one — not the UTC day `toISOString` gives. */
const localIso = (d: Date) =>
  `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
const cell = (selector: string, index: number): HTMLElement => {
  const el = document.querySelector(selector)!.children[index];
  if (!(el instanceof HTMLElement)) throw new Error(`no cell ${index} in ${selector}`);
  return el;
};
const todayAt = (h: number, m: number) => {
  const d = new Date(TODAY);
  d.setHours(h, m, 0, 0);
  return iso(d);
};
const daysAgo = (n: number, h = 9) => {
  const d = new Date(TODAY);
  d.setDate(d.getDate() - n);
  d.setHours(h, 5, 0, 0);
  return iso(d);
};

function row(partial: Partial<ActivityEvent> & { id: number; event: string }): ActivityEvent {
  const kind = partial.event.split(".")[0] as ActivityEvent["kind"];
  return { occurred_at: todayAt(8, 12), kind, detail: {}, failed: false, ...partial };
}

const listPage = { current: null as ActivityPage | null };
const wholeTotal = { current: 0 };
const failedTotal = { current: 0 };
const span = { from: null as string | null, to: null as string | null };
const refetch = vi.fn();
const downloadLogpack = vi.fn(() =>
  Promise.resolve({ blob: new Blob(["zip"]), file_name: "balance-diagnostics.zip" }),
);
const calls: { filter: ActivityFilter; page: number; pageSize: number }[] = [];

vi.mock("@/hooks/use-api", async (importOriginal) => {
  const actual = (await importOriginal()) as Record<string, unknown>;
  const stub = () => ({ data: undefined, isLoading: false, isPending: false });
  return {
    ...Object.fromEntries(Object.keys(actual).map((name) => [name, vi.fn(stub)])),
    useDownloadLogpack: () => ({ mutateAsync: downloadLogpack, isPending: false }),
    useSystemConfig: () => ({ data: undefined }),
    useActivityLog: (filter: ActivityFilter, page = 1, pageSize = 25) => {
      calls.push({ filter, page, pageSize });
      if (pageSize === 1) {
        const total = filter.failed ? failedTotal.current : wholeTotal.current;
        return {
          data: { items: [], total, retention_days: 30, span_from: span.from, span_to: span.to },
          isPending: false,
          isError: false,
        };
      }
      return {
        data: listPage.current,
        isPending: false,
        isError: false,
        isFetching: false,
        refetch,
      };
    },
  };
});

import { LogsSection, browserFamily } from "./logs";

beforeEach(() => {
  calls.length = 0;
  refetch.mockClear();
  downloadLogpack.mockClear();
  wholeTotal.current = 6;
  failedTotal.current = 1;
  span.from = localIso(new Date(daysAgo(15)));
  span.to = localIso(TODAY);
  listPage.current = {
    total: 6,
    retention_days: 30,
    span_from: span.from,
    span_to: span.to,
    items: [
      row({
        id: 6,
        event: "sync.failed",
        failed: true,
        occurred_at: todayAt(14, 32),
        detail: { scheduled: true, error: "bank did not answer" },
      }),
      row({
        id: 5,
        event: "rule.created",
        occurred_at: todayAt(9, 3),
        detail: { pattern: "(?i)netflix", field: "counterparty_name", moved: 14 },
      }),
      row({
        id: -4,
        event: "access.login",
        occurred_at: daysAgo(2, 21),
        detail: {
          method: "login",
          ip: "198.51.100.7",
          agent: "Mozilla/5.0 (X11; Linux x86_64; rv:130.0) Gecko/20100101 Firefox/130.0",
        },
      }),
      row({
        id: 3,
        event: "import.committed",
        occurred_at: daysAgo(3),
        detail: {
          filename: "ing_2026-09.csv",
          imported: 42,
          duplicates: 3,
          skipped: 1,
          already: 0,
        },
      }),
      row({
        id: 2,
        event: "rule.switched",
        occurred_at: daysAgo(4),
        detail: { pattern: "(?i)bol", field: "description", active: false, fields: "is_active" },
      }),
      row({
        id: 1,
        event: "category.renamed",
        occurred_at: daysAgo(5),
        detail: { name: "Trains", previous: "Model trains" },
      }),
    ],
  };
});

describe("the activity log: one row per thing that happened", () => {
  it("draws the kind, the time, the event and the facts as four columns", () => {
    render(<LogsSection />);
    const failed = document.querySelector('[data-activity-row="sync.failed"]')!;
    expect(failed.getAttribute("data-failed")).toBe("true");
    expect(failed.textContent).toContain("Sync");
    expect(failed.textContent).toContain("Sync failed");
    expect(failed.textContent).toContain("bank did not answer");
    expect(failed.textContent).toContain("scheduled");

    const rule = document.querySelector('[data-activity-row="rule.created"]')!;
    expect(rule.textContent).toContain("Rule created");
    expect(rule.textContent).toContain("(?i)netflix on counterparty");
    expect(rule.textContent).toContain("14 moved");

    const imported = document.querySelector('[data-activity-row="import.committed"]')!;
    expect(imported.textContent).toContain("ing_2026-09.csv");
    expect(imported.textContent).toContain("42 rows");
    expect(imported.textContent).toContain("4 skipped");

    const off = document.querySelector('[data-activity-row="rule.switched"]')!;
    expect(off.textContent).toContain("Rule turned off");

    const renamed = document.querySelector('[data-activity-row="category.renamed"]')!;
    expect(renamed.textContent).toContain("Model trains → Trains");
  });

  it("says how many past months the catch-up close closed, which, and the copy it took (#2186)", () => {
    listPage.current = {
      ...listPage.current!,
      total: 2,
      items: [
        row({
          id: 11,
          event: "update.months_closed",
          occurred_at: todayAt(8, 2),
          detail: {
            months: 3,
            first: "2026-07",
            last: "2026-09",
            backup: "balance.db.stuckmonths.20260917_080200.bak",
          },
        }),
        row({
          id: 10,
          event: "update.months_closed",
          occurred_at: daysAgo(1),
          detail: { months: 1, first: "2026-08", last: "2026-08", backup: "x.bak" },
        }),
      ],
    };
    render(<LogsSection />);
    const rows = Array.from(
      document.querySelectorAll('[data-activity-row="update.months_closed"]'),
    ).map((el) => el.textContent ?? "");
    expect(rows).toHaveLength(2);
    expect(rows[0]).toContain("Past months closed");
    expect(rows[0]).toContain(
      "3 months · 2026-07 to 2026-09 · balance.db.stuckmonths.20260917_080200.bak",
    );
    expect(rows[1]).toContain("1 month · 2026-08 · x.bak");
  });

  it("says what was done with the waitlist and how many rows, never an address (#2080)", () => {
    listPage.current = {
      ...listPage.current!,
      total: 2,
      items: [
        row({
          id: 9,
          event: "waitlist.exported",
          occurred_at: todayAt(11, 0),
          detail: { rows: 41 },
        }),
        row({ id: 7, event: "waitlist.deleted", occurred_at: todayAt(10, 0), detail: { rows: 1 } }),
      ],
    };
    render(<LogsSection />);
    const exported = document.querySelector('[data-activity-row="waitlist.exported"]')!;
    expect(exported.textContent).toContain("Waitlist");
    expect(exported.textContent).toContain("Waitlist exported");
    expect(exported.textContent).toContain("41 rows");
    const erased = document.querySelector('[data-activity-row="waitlist.deleted"]')!;
    expect(erased.textContent).toContain("Address erased from the waitlist");
    expect(erased.textContent).toContain("1 row");
  });

  it("says which file an import that failed was, and why (#1541)", () => {
    listPage.current = {
      ...listPage.current!,
      total: 1,
      items: [
        row({
          id: 8,
          event: "import.failed",
          failed: true,
          occurred_at: todayAt(10, 5),
          detail: { filename: "ing_2026-09.csv", error: "Target account not found." },
        }),
      ],
    };
    render(<LogsSection />);
    const failedImport = document.querySelector('[data-activity-row="import.failed"]')!;
    expect(failedImport.getAttribute("data-failed")).toBe("true");
    expect(failedImport.textContent).toContain("Import failed");
    expect(failedImport.textContent).toContain("ing_2026-09.csv");
    expect(failedImport.textContent).toContain("Target account not found.");
  });

  it("leads from a shipped rule put back to the rule itself, where Delete takes it away (#1889)", () => {
    listPage.current = {
      ...listPage.current!,
      total: 1,
      items: [
        row({
          id: 9,
          event: "rule.restored",
          occurred_at: todayAt(7, 1),
          detail: { pattern: "belasting|toeslagen", field: "counterparty_name", rule_id: 7 },
        }),
      ],
    };
    render(<LogsSection />);
    const restored = document.querySelector('[data-activity-row="rule.restored"]')!;
    expect(restored.textContent).toContain("Shipped rule put back");
    expect(restored.textContent).toContain("belasting|toeslagen");
    expect(restored.textContent).not.toContain("moved");
    const link = screen.getByRole("link", { name: "Open the rule" });
    expect(link.getAttribute("href")).toBe("/settings/rules?rule=7");
  });

  it("says which shipped rule left with the country (#1925)", () => {
    listPage.current = {
      ...listPage.current!,
      total: 1,
      items: [
        row({
          id: 10,
          event: "rule.withdrawn",
          occurred_at: todayAt(7, 2),
          detail: { pattern: "belasting|toeslagen", field: "counterparty_name" },
        }),
      ],
    };
    render(<LogsSection />);
    const withdrawn = document.querySelector('[data-activity-row="rule.withdrawn"]')!;
    expect(withdrawn.textContent).toContain("Shipped rule taken out for this country");
    expect(withdrawn.textContent).toContain("belasting|toeslagen");
    expect(withdrawn.textContent).not.toContain("moved");
  });

  it("says a correction taught nothing, and for how many rows (#1971)", () => {
    listPage.current = {
      ...listPage.current!,
      total: 1,
      items: [
        row({
          id: 11,
          event: "category.not_remembered",
          failed: true,
          occurred_at: todayAt(7, 3),
          detail: { rows: 3 },
        }),
      ],
    };
    render(<LogsSection />);
    const lost = document.querySelector('[data-activity-row="category.not_remembered"]')!;
    expect(lost.getAttribute("data-failed")).toBe("true");
    expect(lost.textContent).toContain("Correction not remembered");
    expect(lost.textContent).toContain("3 rows");
    expect(lost.textContent).not.toContain("category.not_remembered");
  });

  it("shows today's rows by the hour alone and earlier rows with their day", () => {
    render(<LogsSection />);
    const time = cell('[data-activity-row="rule.created"]', 1).textContent ?? "";
    expect(time).toMatch(/^\d{2}:\d{2}$/);
    const earlierTime = cell('[data-activity-row="access.login"]', 1).textContent ?? "";
    expect(earlierTime).toMatch(/\d{2}:\d{2}$/);
    expect(earlierTime.length).toBeGreaterThan(5);
  });

  it("is loud only on a failure: the danger ink on the mark and the event, no ground", () => {
    render(<LogsSection />);
    const failedRow = '[data-activity-row="sync.failed"]';
    expect(cell(failedRow, 0).className).toContain("text-danger");
    expect(cell(failedRow, 2).className).toContain("text-danger");
    expect(cell(failedRow, 2).className).toContain("font-medium");
    expect(document.querySelector(failedRow)!.className).not.toMatch(/bg-(expense|danger|warn)/);
    expect(cell('[data-activity-row="rule.created"]', 2).className).not.toContain("text-danger");
  });

  it("reads the access row as the reader's word for the way in, the address and the browser", () => {
    render(<LogsSection />);
    const login = document.querySelector('[data-activity-row="access.login"]')!;
    expect(login.textContent).toContain("Signed in");
    expect(login.textContent).toContain("198.51.100.7");
    expect(login.textContent).toContain("Firefox");
    expect(login.textContent).not.toContain("Mozilla");
    // "Signed in" once: the way in is named only on a refused attempt.
    expect(login.textContent?.match(/signed in/gi)?.length ?? 0).toBe(1);
  });

  it("names each access event for what it was, not as a sign-in (#1961)", () => {
    const agent = "Mozilla/5.0 (X11; Linux x86_64; rv:130.0) Gecko/20100101 Firefox/130.0";
    listPage.current = {
      ...listPage.current!,
      total: 4,
      items: [
        row({ id: -11, event: "access.passkey_added", detail: { method: "passkey_added", agent } }),
        row({ id: -12, event: "access.logout_all", detail: { method: "logout_all" } }),
        row({
          id: -13,
          event: "access.passkey_add_refused",
          failed: true,
          detail: { method: "passkey_add_refused", ip: "203.0.113.9" },
        }),
        row({ id: -14, event: "access.backup_refused", failed: true, detail: {} }),
      ],
    };
    render(<LogsSection />);
    const added = document.querySelector('[data-activity-row="access.passkey_added"]')!;
    expect(added.textContent).toContain("Passkey added");
    expect(added.textContent).toContain("Firefox");
    expect(added.textContent).not.toMatch(/signed in/i);
    const everywhere = document.querySelector('[data-activity-row="access.logout_all"]')!;
    expect(everywhere.textContent).toContain("Signed out everywhere");
    const refused = document.querySelector('[data-activity-row="access.passkey_add_refused"]')!;
    expect(refused.textContent).toContain("Adding a passkey refused");
    expect(refused.textContent).toContain("203.0.113.9");
    expect(refused.textContent).not.toMatch(/sign-in refused/i);
    const backup = document.querySelector('[data-activity-row="access.backup_refused"]')!;
    expect(backup.textContent).toContain("Backup download refused");
  });

  it("hands the search, the failures checkbox and the date range to the query", async () => {
    render(<LogsSection />);
    fireEvent.change(screen.getByRole("searchbox"), { target: { value: "netflix" } });
    await waitFor(() =>
      expect(calls.some((c) => c.pageSize === 25 && c.filter.q === "netflix")).toBe(true),
    );
    fireEvent.click(screen.getByRole("checkbox", { name: "Failures only" }));
    await waitFor(() =>
      expect(calls.some((c) => c.pageSize === 25 && c.filter.failed === true)).toBe(true),
    );
    // The drawn default is this month so far — the 1st to today — clamped to the days the log
    // covers (the owner, 19 September): the later of the 1st and the oldest row, to the newest.
    // The two whole-window questions carry no range at all.
    const first = calls.find((c) => c.pageSize === 25)?.filter;
    const monthStart = localIso(new Date(TODAY.getFullYear(), TODAY.getMonth(), 1));
    expect(first?.from).toBe(monthStart > span.from! ? monthStart : span.from);
    expect(first?.to).toBe(span.to);
    expect(calls.some((c) => c.pageSize === 1 && c.filter.from === undefined)).toBe(true);
    // The field shows the range in full, and opens a calendar with her four quick picks.
    const field = document.querySelector("[data-date-range]") as HTMLButtonElement;
    expect(field.textContent).toMatch(/\d/);
    fireEvent.click(field);
    const dialog = await screen.findByRole("dialog", { name: "Date range" });
    expect(dialog.textContent).toContain("Today");
    expect(dialog.textContent).toContain("7 days");
    expect(dialog.textContent).toContain("30 days");
    expect(dialog.textContent).toContain("All");
    fireEvent.click(screen.getByRole("button", { name: "Today" }));
    await waitFor(() => {
      const last = calls[calls.length - 1]?.filter;
      expect(last?.from).toBe(last?.to);
    });
  });

  it("chooses a range with two clicks, the same day twice being one day, and swaps a backwards pair", async () => {
    render(<LogsSection />);
    fireEvent.click(document.querySelector("[data-date-range]") as HTMLButtonElement);
    const dialog = await screen.findByRole("dialog", { name: "Date range" });
    const days = [...dialog.querySelectorAll<HTMLButtonElement>("button[data-day]:not(:disabled)")];
    expect(days.length).toBeGreaterThan(1);
    const later = days[days.length - 1]!;
    const earlier = days[Math.max(0, days.length - 3)]!;
    // Backwards: the later day first, then the earlier — the range still runs forwards.
    fireEvent.click(later);
    fireEvent.click(earlier);
    await waitFor(() => {
      const last = calls[calls.length - 1]?.filter;
      expect(last?.from).toBe(earlier.dataset.day);
      expect(last?.to).toBe(later.dataset.day);
    });
    // The same day twice is one day.
    fireEvent.click(document.querySelector("[data-date-range]") as HTMLButtonElement);
    const again = await screen.findByRole("dialog", { name: "Date range" });
    const one = again.querySelector<HTMLButtonElement>(`button[data-day="${later.dataset.day}"]`)!;
    fireEvent.click(one);
    fireEvent.click(one);
    await waitFor(() => {
      const last = calls[calls.length - 1]?.filter;
      expect(last?.from).toBe(later.dataset.day);
      expect(last?.to).toBe(later.dataset.day);
    });
  });

  it("bounds the picker to the days the log covers and lets All reach exactly that far", async () => {
    render(<LogsSection />);
    fireEvent.click(document.querySelector("[data-date-range]") as HTMLButtonElement);
    const dialog = await screen.findByRole("dialog", { name: "Date range" });
    const enabled = [
      ...dialog.querySelectorAll<HTMLButtonElement>("button[data-day]:not(:disabled)"),
    ];
    const disabled = [...dialog.querySelectorAll<HTMLButtonElement>("button[data-day]:disabled")];
    // Every enabled day lies inside the span; every day after the newest row is disabled.
    for (const b of enabled) {
      expect(b.dataset.day! >= span.from! && b.dataset.day! <= span.to!).toBe(true);
    }
    expect(disabled.some((b) => b.dataset.day! > span.to!)).toBe(
      new Date(span.to!).getDate() <
        new Date(TODAY.getFullYear(), TODAY.getMonth() + 1, 0).getDate(),
    );
    fireEvent.click(screen.getByRole("button", { name: "All" }));
    await waitFor(() => {
      const last = calls[calls.length - 1]?.filter;
      expect(last?.from).toBe(span.from);
      expect(last?.to).toBe(span.to);
    });
  });

  it("pages by twenty-five: the pager stands ABOVE the rows with the range and the retention on the left, the pages on the right", async () => {
    listPage.current = { ...listPage.current!, total: 2481 };
    render(<LogsSection />);
    const line = screen.getByText("1 – 25 of 2,481 · kept for 30 days");
    const nav = screen.getByRole("navigation", { name: "Pages" });
    const firstRow = document.querySelector("[data-activity-row]")!;
    // The owner's placing: the pager comes before the first row in the document.
    expect(line.compareDocumentPosition(firstRow) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(nav.compareDocumentPosition(firstRow) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(nav.textContent).toContain("100");
    expect(nav.textContent).toContain("…");
    fireEvent.click(screen.getByRole("button", { name: "Next" }));
    await waitFor(() => expect(calls.some((c) => c.pageSize === 25 && c.page === 2)).toBe(true));
    fireEvent.click(screen.getByRole("button", { name: "100" }));
    await waitFor(() => expect(calls.some((c) => c.pageSize === 25 && c.page === 100)).toBe(true));
    // A new filter starts at page one.
    fireEvent.change(screen.getByRole("searchbox"), { target: { value: "x" } });
    await waitFor(() => {
      const last = calls[calls.length - 1];
      expect(last?.page).toBe(1);
    });
  });

  it("puts the kind and the date range on the right and the search with the failures checkbox on the left", () => {
    render(<LogsSection />);
    const scope = document.querySelector("[data-activity-scope]")!;
    expect(scope.className).toContain("sm:ml-auto");
    expect(scope.querySelector('button[role="combobox"]')).not.toBeNull();
    expect(scope.querySelector("[data-date-range]")).not.toBeNull();
    const search = screen.getByRole("searchbox");
    const box = screen.getByRole("checkbox", { name: "Failures only" });
    expect(search.compareDocumentPosition(box) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(box.compareDocumentPosition(scope) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  });

  it("reads the technical log as a kind of its own: the level as the event, the writer and the line as the detail", () => {
    listPage.current = {
      ...listPage.current!,
      items: [
        row({
          id: -1_000_000_000,
          event: "journal.error",
          failed: true,
          detail: {
            level: "ERROR",
            logger: "app.services.sync_service",
            message: "bank refused: [REDACTED]",
          },
        }),
        row({
          id: -1_000_000_001,
          event: "journal.info",
          detail: { level: "INFO", logger: "app.main", message: "started v1.8.0" },
        }),
      ],
    };
    render(<LogsSection />);
    const error = document.querySelector('[data-activity-row="journal.error"]')!;
    expect(error.textContent).toContain("Technical");
    expect(error.textContent).toContain("Error");
    expect(error.textContent).toContain("sync_service · bank refused: [REDACTED]");
    expect(error.getAttribute("data-failed")).toBe("true");
    const info = document.querySelector('[data-activity-row="journal.info"]')!;
    expect(info.textContent).toContain("Info");
    expect(info.textContent).toContain("main · started v1.8.0");
  });

  it("carries Refresh and the diagnostics ZIP on the topic's own line", async () => {
    render(<LogsSection />);
    fireEvent.click(screen.getByRole("button", { name: "Refresh" }));
    expect(refetch).toHaveBeenCalledTimes(1);
    const url = { create: vi.fn(() => "blob:x"), revoke: vi.fn() };
    const original = { create: URL.createObjectURL, revoke: URL.revokeObjectURL };
    URL.createObjectURL = url.create as unknown as typeof URL.createObjectURL;
    URL.revokeObjectURL = url.revoke as unknown as typeof URL.revokeObjectURL;
    try {
      fireEvent.click(screen.getByRole("button", { name: "Diagnostics ZIP" }));
      await waitFor(() => expect(downloadLogpack).toHaveBeenCalledTimes(1));
      await waitFor(() => expect(url.revoke).toHaveBeenCalled());
    } finally {
      URL.createObjectURL = original.create;
      URL.revokeObjectURL = original.revoke;
    }
  });

  it("tells a fresh install from a filter that finds nothing by the whole window", () => {
    listPage.current = { items: [], total: 0, retention_days: 30, span_from: null, span_to: null };
    span.from = null;
    span.to = null;
    wholeTotal.current = 0;
    failedTotal.current = 0;
    const { unmount } = render(<LogsSection />);
    expect(
      screen.getByText("Nothing has happened yet. The log fills as you use Balance."),
    ).toBeInTheDocument();
    expect(document.querySelector('[data-empty="fresh"]')).not.toBeNull();
    unmount();

    wholeTotal.current = 12;
    render(<LogsSection />);
    expect(screen.getByText("Nothing matches these filters.")).toBeInTheDocument();
    expect(document.querySelector('[data-empty="filter"]')).not.toBeNull();
  });
});

describe("the topic's one-line description", () => {
  it("fits beside the two pills and the state in every language — the owner, 19 September 2026", async () => {
    /* "Het moet op 1 regel passen en zelfs veel korter nog omdat er nog elementen rechts van
       staan." Measured on the review instance at 964: the band leaves about 460px for the
       sentence beside Vernieuwen, Diagnose-ZIP and the state, which is forty-odd characters of
       the 17px serif. A character count is the proxy jsdom can measure; the ceiling is set just
       above the longest of the twenty-two today (French, 40). */
    const dir = await import("node:fs");
    const path = await import("node:path");
    const here = path.join(process.cwd(), "src/lib/i18n/messages");
    const long = dir
      .readdirSync(here)
      .filter((f) => /^[a-z]{2}\.json$/.test(f))
      .map((f) => {
        const messages = JSON.parse(dir.readFileSync(path.join(here, f), "utf8")) as {
          settings: { logs: { description: string } };
        };
        return [f, messages.settings.logs.description.length] as const;
      })
      .filter(([, n]) => n > 44);
    expect(long).toEqual([]);
  });
});

describe("browserFamily", () => {
  it("names the family and not the string", () => {
    expect(
      browserFamily(
        "Mozilla/5.0 (Windows NT 10.0) AppleWebKit/537.36 Chrome/128.0 Safari/537.36 Edg/128.0",
      ),
    ).toBe("Edge");
    expect(
      browserFamily("Mozilla/5.0 (Macintosh) AppleWebKit/605.1.15 Version/17.4 Safari/605.1.15"),
    ).toBe("Safari");
    expect(
      browserFamily("Mozilla/5.0 (X11; Linux) AppleWebKit/537.36 Chrome/128.0 Safari/537.36"),
    ).toBe("Chrome");
    expect(browserFamily("curl/8.5.0")).toBe("curl");
    expect(browserFamily(null)).toBeNull();
  });
});
