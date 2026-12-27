/**
 * "LAST WORKED AT 17:00" SAYS TODAY BY THE INSTALLATION'S DAY, NOT THE BROWSER'S (#2157).
 *
 * The card's stale line and the error line under a card print a clock time alone when the last
 * success was today, and its date as well on any other day. Both asked
 * `new Date(lastSuccessAt).toDateString() === new Date().toDateString()`: the browser's calendar,
 * so a reader in another zone than the installation (and the runner, in UTC) drew the line between
 * today and yesterday at the wrong midnight. Each case below puts the two calendars on either side
 * of one: a New York installation read after its stamps' UTC midnight, and a Tokyo installation
 * read after its own.
 */
import { afterEach, describe, expect, it, vi } from "vitest";

import { renderWithI18n } from "@/test/render";
import { DEFAULT_REGION, setInstallationRegion } from "@/lib/installation-region";
import { formatDateTime, formatTimeOfDay } from "@/lib/utils";
import { CardStale } from "./card-states";
import { ErrorState } from "./error-state";

const CASES = [
  {
    // 23:30 on 30 September in New York; the stamp is 17:00 that day. In UTC (and in Amsterdam)
    // the stamp is 30 September and now is 1 October.
    name: "the installation's today, the browser's yesterday",
    timeZone: "America/New_York",
    now: "2026-10-01T03:30:00Z",
    last: "2026-09-30T21:00:00Z",
    today: true,
  },
  {
    // 01:00 on 2 October in Tokyo; the stamp is 23:00 on 1 October. In UTC (and in Amsterdam)
    // both are 1 October.
    name: "the installation's yesterday, the browser's today",
    timeZone: "Asia/Tokyo",
    now: "2026-10-01T16:00:00Z",
    last: "2026-10-01T14:00:00Z",
    today: false,
  },
];

afterEach(() => {
  setInstallationRegion(DEFAULT_REGION);
  vi.useRealTimers();
});

function at(c: (typeof CASES)[number]): number {
  vi.useFakeTimers({ toFake: ["Date"] });
  vi.setSystemTime(new Date(c.now));
  setInstallationRegion({ ...DEFAULT_REGION, timeZone: c.timeZone, chosen: true });
  return Date.parse(c.last);
}

/** The text a stale note prints for `last`: its clock time alone, or its date and time. */
function expectWhen(text: string, last: number, today: boolean) {
  if (today) {
    expect(text).toContain(formatTimeOfDay(last));
    expect(text).not.toContain(formatDateTime(last));
  } else {
    expect(text).toContain(formatDateTime(last));
  }
}

describe("a stale line says today by the installation's day (#2157)", () => {
  it.each(CASES)("on a card: $name", (c) => {
    const last = at(c);
    const { container } = renderWithI18n(<CardStale lastSuccessAt={last} />);
    expectWhen(container.textContent ?? "", last, c.today);
  });

  it.each(CASES)("under a card that failed: $name", (c) => {
    const last = at(c);
    const { container } = renderWithI18n(<ErrorState lastSuccessAt={last} />);
    expectWhen(container.textContent ?? "", last, c.today);
  });
});
