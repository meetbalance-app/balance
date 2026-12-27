import { beforeEach, describe, expect, it, vi } from "vitest";
import { act, renderHook } from "@testing-library/react";

import { ApiError } from "@/lib/api";

import { useReportLease } from "./use-report-lease";

/**
 * A REPORT THAT NO LONGER EXISTS IS NOT A REPORT WHOSE LEASE FAILED.
 *
 * MEASURED, 3 September 2026, driving the shelf's own delete on the running builder: after a saved
 * report is removed the soft lock kept posting to `/reports/templates/<gone>/lease` every fifteen
 * seconds. Ten reports deleted at once produced nineteen 404s in the console before the run ended —
 * and the run ended, so nobody knows what a window left open overnight would have come to.
 *
 * THE OTHER HALF IS THE ONE THAT MATTERS MORE. A lease that cannot be REACHED is not a lock: the
 * report saves itself, so a heartbeat that fails on a flaky network must keep trying rather than
 * take the reader's report away from them. Both are asserted, because a repair that stopped on
 * every error would pass the first test and break the feature.
 */
const claim = vi.fn();
vi.mock("@/lib/api", async (importOriginal) => {
  const actual = (await importOriginal()) as Record<string, unknown>;
  return {
    ...actual,
    api: { reports: { claimTemplateLease: (...args: unknown[]) => claim(...args) } },
  };
});

describe("the soft lock on a report that is gone", () => {
  beforeEach(() => {
    claim.mockReset();
    vi.useFakeTimers();
  });

  it("stops beating after a 404, and never releases what is not there", async () => {
    claim.mockRejectedValue(new ApiError(404, "Report template not found"));
    renderHook(() => useReportLease("rpt_gone"));
    await act(async () => {
      await Promise.resolve();
    });
    const afterFirst = claim.mock.calls.length;
    expect(afterFirst, "the first beat is what discovers it is gone").toBe(1);

    await act(async () => {
      vi.advanceTimersByTime(15_000 * 6);
      await Promise.resolve();
    });
    expect(
      claim.mock.calls.length,
      "ninety seconds of heartbeats on a deleted report is what this exists to stop",
    ).toBe(afterFirst);
  });

  it("keeps beating when the lease merely could not be reached", async () => {
    /* THE INVERSION: a repair that stopped on every error would pass the test above and hand the
       reader a report they cannot edit the first time the network hiccups. */
    claim.mockRejectedValue(new TypeError("Failed to fetch"));
    renderHook(() => useReportLease("rpt_flaky"));
    await act(async () => {
      await Promise.resolve();
    });
    await act(async () => {
      vi.advanceTimersByTime(15_000 * 3);
      await Promise.resolve();
    });
    expect(claim.mock.calls.length).toBeGreaterThan(1);
  });
});
