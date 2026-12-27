import { renderWithI18n as render } from "@/test/render";
import { describe, expect, it, vi } from "vitest";
import type { ActivityEvent, ActivityPage } from "@/lib/types";
import en from "@/lib/i18n/messages/en.json";

/**
 * A spent recovery code is told apart in the activity log (#2146, item 6).
 *
 * A sign-in passed with a recovery code (`login_recovery`) and a new authenticator begun with one
 * (`totp_reenroll_recovery`) read as an ordinary sign-in and an ordinary begin: the screen named
 * the way in only on a refused attempt, and had no words for a recovery code. The way in now
 * stands beside the line wherever the screen has a word for it; a sign-in with the password and a
 * code still reads "Signed in" alone.
 */

const AT = "2026-09-17T08:12:00.000Z";

function row(id: number, event: string, method: string): ActivityEvent {
  return { id, event, kind: "access", occurred_at: AT, detail: { method }, failed: false };
}

const page: ActivityPage = {
  total: 4,
  retention_days: 30,
  span_from: "2026-09-01",
  span_to: "2026-09-17",
  items: [
    row(-1, "access.login", "login_recovery"),
    row(-2, "access.totp_reenroll_begun", "totp_reenroll_recovery"),
    row(-3, "access.login", "login"),
    row(-4, "access.totp_reenroll_begun", "totp_reenroll_begun"),
  ],
};

vi.mock("@/hooks/use-api", async (importOriginal) => {
  const actual = (await importOriginal()) as Record<string, unknown>;
  const stub = () => ({ data: undefined, isLoading: false, isPending: false });
  return {
    ...Object.fromEntries(Object.keys(actual).map((name) => [name, vi.fn(stub)])),
    useDownloadLogpack: () => ({ mutateAsync: vi.fn(), isPending: false }),
    useSystemConfig: () => ({ data: undefined }),
    useActivityLog: (...args: [unknown, number?, number?]) =>
      (args[2] ?? 25) === 1
        ? {
            data: { ...page, items: [] },
            isPending: false,
            isError: false,
          }
        : { data: page, isPending: false, isError: false, isFetching: false, refetch: vi.fn() },
  };
});

import { LogsSection } from "./logs";

function line(id: number): string {
  const rows = document.querySelectorAll("[data-activity-row]");
  const found = Array.from(rows)[page.items.findIndex((item) => item.id === id)];
  return found?.textContent ?? "";
}

describe("the way in on the activity log", () => {
  it("names a recovery code spent on a sign-in and on a new authenticator", () => {
    render(<LogsSection />);
    const recovery = "recovery code";
    expect(line(-1)).toContain(en.settings.activity.event.accessLogin);
    expect(line(-1)).toContain(recovery);
    expect(line(-2)).toContain(en.settings.activity.event.accessTotpReenrollBegun);
    expect(line(-2)).toContain(recovery);
  });

  it("says nothing more on a sign-in or a begin with the code", () => {
    render(<LogsSection />);
    expect(line(-3)).toContain(en.settings.activity.event.accessLogin);
    expect(line(-3)).not.toMatch(/recovery/i);
    expect(line(-4)).not.toMatch(/recovery/i);
  });
});
