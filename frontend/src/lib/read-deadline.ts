/**
 * HOW LONG A READ WAITS FOR ITS ANSWER (#1786, #2087).
 *
 * The client set no deadline at all, so a read the server never answered left its page loading
 * without a word for as long as the tab stayed open (#1786). Five seconds was too short (#2087,
 * the owner's decision of 6 October 2026): the clock starts at `fetch()`, so it runs while the read
 * waits in the browser's queue of six connections, up to two seconds on a first dashboard load,
 * and a busy box answered a whole load's reads in 2.5 s. Fifteen seconds, and one more try.
 */
export const READ_DEADLINE_MS = 15_000;

/**
 * For a read that waits on something slower than the database by nature, which bounds it there:
 * a host probe (`/system/health` and `/system/ocr/health` run `systemctl` and the OCR binaries,
 * each with a timeout of 4 to 5 s), GitHub (`/system/update/check`, 5 s), and the sync's status,
 * which is asked while a sync keeps the backend busy.
 */
export const SLOW_READ_DEADLINE_MS = 30_000;

/** A read that had no answer within its deadline. The message is for the console; a page says
 *  it in its own sentence. */
export class ReadDeadlineError extends Error {
  constructor(path: string, deadlineMs: number, method: "GET" | "POST" = "GET") {
    super(`${method} ${path} had no answer within ${deadlineMs} ms`);
    this.name = "ReadDeadlineError";
  }
}

/**
 * The query client's retry rule: a failed read is asked once more, a second later, and never
 * twice. A read that ran out its deadline is asked again as well (#2087): it timed out in a queue
 * or behind a busy box more often than on a server that would never answer, and a second
 * deadline is the error.
 */
export function retryRead(failureCount: number): boolean {
  return failureCount < 1;
}
