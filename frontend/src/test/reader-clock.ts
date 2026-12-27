import { vi } from "vitest";

/**
 * THE READER'S CALENDAR ON A RUNNER IN UTC (#1534).
 *
 * The box and CI run in UTC, where the UTC day and the local day are the same day. A date read
 * out of a naive UTC stamp is therefore right on the runner and wrong for the reader in Amsterdam
 * between midnight and 02:00. A test cannot safely give itself another zone: the suite runs in
 * worker threads of one process (`pool: "vmThreads"`), and the zone belongs to the process, so it
 * would move every file running beside it.
 *
 * So this moves what the day helpers read (the local year, month and day of a `Date`, which is
 * what `toIsoDate`, `daysUntil` and date-fns build a day from) to Amsterdam summer time, UTC+2,
 * until the returned undo runs. WHAT IT DOES NOT MOVE: how `new Date` parses a bare
 * "YYYY-MM-DDTHH:MM" (still the runner's zone, so a stamp read without its `Z` passes here too;
 * `parseBareStampsInAmsterdamSummer` below moves that half), the hour and minute getters, and the
 * `toLocale*String` family.
 */
export function readInAmsterdamSummer(): () => void {
  const CEST_MS = 2 * 3_600_000;
  const moved = (d: Date) => new Date(d.getTime() + CEST_MS);
  const spies = [
    vi.spyOn(Date.prototype, "getFullYear").mockImplementation(function (this: Date) {
      return moved(this).getUTCFullYear();
    }),
    vi.spyOn(Date.prototype, "getMonth").mockImplementation(function (this: Date) {
      return moved(this).getUTCMonth();
    }),
    vi.spyOn(Date.prototype, "getDate").mockImplementation(function (this: Date) {
      return moved(this).getUTCDate();
    }),
  ];
  return () => spies.forEach((spy) => spy.mockRestore());
}

/**
 * HOW A BROWSER IN AMSTERDAM PARSES A STAMP THAT NAMES NO ZONE, on a runner in UTC (#1379).
 *
 * `new Date("2026-09-24T22:30:00")` takes a zone-less date-time for LOCAL time. On the runner local
 * is UTC, so a naive UTC stamp read that way still lands on its moment, and a formatter that skips
 * `utcStamp` passes there. This makes `new Date` read such a string the way it is read in Amsterdam
 * summer time, UTC+2 (two hours before the UTC reading), until the returned undo runs. Every other
 * form (a stamp with its zone, a number, a Date, the year-month-day form) is untouched, and so are
 * the getters and the `toLocale*String` family. So a test compares a naive stamp with the SAME
 * stamp written with its `Z`: the two share everything but the parse.
 */
export function parseBareStampsInAmsterdamSummer(): () => void {
  const CEST_MS = 2 * 3_600_000;
  const bare = /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?$/;
  const RealDate = globalThis.Date;
  globalThis.Date = new Proxy(RealDate, {
    construct(target, args: unknown[]) {
      const [value] = args;
      return args.length === 1 && typeof value === "string" && bare.test(value)
        ? new target(target.parse(`${value}Z`) - CEST_MS)
        : Reflect.construct(target, args);
    },
  });
  return () => {
    globalThis.Date = RealDate;
  };
}
