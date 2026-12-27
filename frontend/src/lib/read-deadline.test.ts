/**
 * A failed read is asked once more, and never twice (#1786); since #2087 a read that ran out its
 * deadline is asked again as well. What the rule does inside the query client — a first attempt
 * that times out and a second that answers, two that time out — is `read-deadline-retry.test.ts`.
 */
import { describe, expect, it } from "vitest";

import { ReadDeadlineError, retryRead } from "./read-deadline";

describe("retryRead", () => {
  it("asks a failed read once more, and no more than once", () => {
    expect(retryRead(0)).toBe(true);
    expect(retryRead(1)).toBe(false);
  });

  it("names the read and its deadline for the console, not for the screen", () => {
    const error = new ReadDeadlineError("/api/v1/accounts", 15_000);
    expect(error.name).toBe("ReadDeadlineError");
    expect(error.message).toBe("GET /api/v1/accounts had no answer within 15000 ms");
  });

  it("names the method of a read sent as a POST (#1792)", () => {
    const error = new ReadDeadlineError("/reports/preview", 15_000, "POST");
    expect(error.message).toBe("POST /reports/preview had no answer within 15000 ms");
  });
});
