/**
 * THE SUBJECT'S WINDOW IS THE SHEET'S WINDOW. The dispatcher asks this route for the one string
 * it composes about a report, so the mail's subject and the cover spell the window one way, in
 * the schedule's language — never as `2026-08-01 - 2026-08-31` (R13). Measured 13 September.
 */
import { describe, expect, it } from "vitest";

import type { NextRequest } from "next/server";

import { POST } from "./route";

function request(body: unknown): NextRequest {
  return { json: async () => body } as unknown as NextRequest;
}

describe("the period-label route", () => {
  it("writes a whole month in the schedule's language, with the days", async () => {
    const res = await POST(request({ from: "2026-08-01", to: "2026-08-31", locale: "nl" }));
    expect(res.status).toBe(200);
    const { label } = (await res.json()) as { label: string };
    expect(label).toMatch(/augustus 2026$/);
    expect(label, "R13: never an ISO date in front of a reader").not.toMatch(/2026-08/);
  });

  it("falls back to English for a language it does not carry, and refuses a non-date", async () => {
    const res = await POST(request({ from: "2026-08-01", to: "2026-08-31", locale: "xx" }));
    const { label } = (await res.json()) as { label: string };
    expect(label).toMatch(/August 2026$/);
    const bad = await POST(request({ from: "augustus", to: "2026-08-31", locale: "nl" }));
    expect(bad.status).toBe(400);
  });

  it("leaves the runtime locale where the provider expects it", async () => {
    await POST(request({ from: "2026-08-01", to: "2026-08-31", locale: "de" }));
    const { formatPaperPeriod } = await import("@/lib/utils");
    expect(formatPaperPeriod("2026-08-01", "2026-08-31"), "the source locale is back").toMatch(
      /August 2026$/,
    );
  });
});

describe("the mail's one line, asked of the same route (her §24)", () => {
  it("writes the rhythm's intro and the moment of updating in the schedule's language", async () => {
    const res = await POST(
      request({
        from: "2026-08-01",
        to: "2026-08-31",
        locale: "nl",
        generatedAt: "2026-09-01T06:12:00+02:00",
        rhythm: "previous_month",
      }),
    );
    expect(res.status).toBe(200);
    const body = (await res.json()) as { label: string; bodyLine?: string };
    expect(body.label).toMatch(/augustus 2026$/);
    expect(body.bodyLine).toMatch(
      /^Je maandelijkse rapport uit Balance\. Cijfers bijgewerkt op 1 september \d{2}:\d{2}\.$/,
    );
    expect(body.bodyLine, "R13: never a numeric month or a UTC stamp").not.toMatch(/2026-09|UTC/);
  });

  it("sets the clock in the zone the backend names, whatever clock the process runs on", async () => {
    /* The reference box runs UTC and so does CI; an instant of 04:12Z is 06:12 in Amsterdam, her
       morning hour. Without the zone the line printed the process's clock — measured 14 September. */
    const res = await POST(
      request({
        from: "2026-08-01",
        to: "2026-08-31",
        locale: "nl",
        generatedAt: "2026-09-01T04:12:00Z",
        rhythm: "previous_month",
        timeZone: "Europe/Amsterdam",
      }),
    );
    const body = (await res.json()) as { bodyLine?: string };
    expect(body.bodyLine).toBe(
      "Je maandelijkse rapport uit Balance. Cijfers bijgewerkt op 1 september 06:12.",
    );
    /* A midnight crossing moves the DAY too: 23:30Z on the 31st is the 1st in Amsterdam. */
    const crossed = (await (
      await POST(
        request({
          from: "2026-08-01",
          to: "2026-08-31",
          locale: "nl",
          generatedAt: "2026-08-31T23:30:00Z",
          rhythm: "previous_month",
          timeZone: "Europe/Amsterdam",
        }),
      )
    ).json()) as { bodyLine?: string };
    expect(crossed.bodyLine).toMatch(/op 1 september 01:30\.$/);
    /* An unknown zone is dropped, never a 500: the send goes out with the process's clock. */
    const unknown = await POST(
      request({
        from: "2026-08-01",
        to: "2026-08-31",
        locale: "nl",
        generatedAt: "2026-09-01T04:12:00Z",
        rhythm: "previous_month",
        timeZone: "Mars/Olympus_Mons",
      }),
    );
    expect(unknown.status).toBe(200);
    expect(((await unknown.json()) as { bodyLine?: string }).bodyLine).toMatch(/\d{2}:\d{2}\.$/);
  });

  it("names the quarter and the year for the other two rhythms, and says nothing without a moment", async () => {
    const quarter = (await (
      await POST(
        request({
          from: "2026-04-01",
          to: "2026-06-30",
          locale: "nl",
          generatedAt: "2026-07-01T06:12:00+02:00",
          rhythm: "previous_quarter",
        }),
      )
    ).json()) as { bodyLine?: string };
    expect(quarter.bodyLine).toMatch(/^Je kwartaalrapport uit Balance\./);
    const year = (await (
      await POST(
        request({
          from: "2025-01-01",
          to: "2025-12-31",
          locale: "en",
          generatedAt: "2026-01-01T06:12:00+01:00",
          rhythm: "previous_year",
        }),
      )
    ).json()) as { bodyLine?: string };
    expect(year.bodyLine).toMatch(
      /^Your yearly report from Balance\. Figures updated on 1 January \d{2}:\d{2}\.$/,
    );
    const none = (await (
      await POST(request({ from: "2026-08-01", to: "2026-08-31", locale: "nl" }))
    ).json()) as { bodyLine?: string };
    expect(none.bodyLine).toBeUndefined();
  });
});
