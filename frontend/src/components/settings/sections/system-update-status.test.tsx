/**
 * The update card names the copy to restore (#1930). A failed in-app update rolls the code back
 * and writes the restore command, with the path of the database copy from before the update, into
 * the status GET /system/update/status reports. The card read only the reply to its own button
 * ("Update failed."), so the copy was named in the journal and nowhere on screen.
 */
import { act } from "react";
import { fireEvent, renderWithI18n as render, screen } from "@/test/render";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { ApiError } from "@/lib/api";
import type { UpdateCheckResponse, UpdateStatusResponse } from "@/lib/types";

const COMMAND =
  "sudo bash /opt/balance/scripts/restore_pre_update_snapshot.sh " +
  "/opt/balance/backend/data/backups/pre-update/balance_20261001T000000Z_k1f2a3b4c5d6.db";
let status: UpdateStatusResponse | undefined;
let unanswered = false;
let check: UpdateCheckResponse | undefined;
const refetchCheck = vi.fn();
const applyUpdate = vi.fn();

vi.mock("@/hooks/use-api", () => {
  const stub = () => ({ data: undefined, isLoading: false, isPending: false, mutate: vi.fn() });
  return {
    useSystemVersion: stub,
    useSystemHealth: stub,
    useSyncStatus: stub,
    useFxRates: stub,
    useFxRefresh: stub,
    useDownloadOnlineBackup: stub,
    useRestartBackend: stub,
    useUpdateCheck: () => ({ data: check, refetch: refetchCheck }),
    useUpdateStatus: () => ({ data: status, isError: unanswered }),
    useApplyUpdate: () => ({ mutateAsync: applyUpdate, isPending: false }),
    useRestoreBackup: stub,
    useSystemConnection: stub,
    useRecoveryKeyStatus: stub,
    useMakeRecoveryKey: stub,
    useSystemConfig: stub,
    useEraseRequest: stub,
    useRequestErase: stub,
  };
});

import { SystemSection } from "./system";

function failed(detail: string): UpdateStatusResponse {
  return {
    stage: "rolled-back",
    status: "failed",
    previous_commit: "a6b162c6f",
    started_at: "20261001T000000Z",
    stage_elapsed_seconds: null,
    detail,
  };
}

beforeEach(() => {
  status = undefined;
  unanswered = false;
  check = undefined;
  refetchCheck.mockReset();
  applyUpdate.mockReset();
});

describe("the update card after a failed update", () => {
  it("says the update failed and shows the command that restores the copy", () => {
    status = failed(
      `failed during migrate (line 1, exit 1); if a new migration caused it, restore the database copy from before the update: ${COMMAND}`,
    );
    render(<SystemSection />);
    expect(screen.getByText("The last update failed.", { exact: false })).toBeInTheDocument();
    expect(screen.getByText(COMMAND)).toBeInTheDocument();
  });

  it("says only that it failed when the status names no copy", () => {
    status = failed(
      "the pre-update database backup failed; nothing was pulled, migrated or restarted",
    );
    render(<SystemSection />);
    expect(screen.getByText("The last update failed.", { exact: false })).toBeInTheDocument();
    expect(screen.queryByText(/restore_pre_update_snapshot/)).not.toBeInTheDocument();
  });

  it("says nothing after an update that succeeded", () => {
    status = {
      stage: "done",
      status: "ok",
      previous_commit: null,
      started_at: null,
      stage_elapsed_seconds: null,
      detail: null,
    };
    render(<SystemSection />);
    expect(screen.queryByText("The last update failed.", { exact: false })).not.toBeInTheDocument();
  });
});

/**
 * A RUNNING UPDATE, ON SCREEN (#2084). The button's run named its step only in update_status.json
 * and the journal; the card said "Update started" and then nothing, for minutes. While the status
 * names a running step, the card shows that step and how long it has run. The backend restarts at
 * the end of every update and does not answer for a moment: the card then says so, as the plan,
 * and shows no failure.
 */
describe("the update card while an update runs", () => {
  function running(stage: string, seconds: number | null): UpdateStatusResponse {
    return {
      stage,
      status: "in-progress",
      previous_commit: "a6b162c6f",
      started_at: "20261006T100000Z",
      stage_elapsed_seconds: seconds,
      detail: null,
    };
  }

  it("shows the running step and its time, even when no update is announced any more", () => {
    status = running("frontend_build", 130);
    render(<SystemSection />);
    expect(screen.getByText("Updating Balance")).toBeInTheDocument();
    expect(screen.getByText("Building the dashboard")).toBeInTheDocument();
    expect(screen.getByText("2 min 10 s")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Update & restart/ })).not.toBeInTheDocument();
  });

  it("names the step without a time when the updater wrote none", () => {
    status = running("migrate", null);
    render(<SystemSection />);
    expect(screen.getByText("Updating the database")).toBeInTheDocument();
    expect(screen.queryByText(/\d+ s$/)).not.toBeInTheDocument();
  });

  it("says Balance is restarting, not that anything failed, while the status does not answer", () => {
    status = running("restart", 4);
    unanswered = true;
    render(<SystemSection />);
    expect(screen.getByText("Restarting Balance")).toBeInTheDocument();
    expect(screen.getByText(/Balance is restarting/)).toBeInTheDocument();
    expect(screen.queryByText(/failed/i)).not.toBeInTheDocument();
  });

  it("names a step it has no words for as updating", () => {
    status = running("a_stage_from_a_later_version", 3);
    render(<SystemSection />);
    expect(screen.getByText("Updating")).toBeInTheDocument();
  });
});

function running(stage: string, seconds: number | null): UpdateStatusResponse {
  return {
    stage,
    status: "in-progress",
    previous_commit: "a6b162c6f",
    started_at: "20261006T100000Z",
    stage_elapsed_seconds: seconds,
    detail: null,
    journal_command: "journalctl _SYSTEMD_USER_UNIT=balance-self-update.service",
  };
}

const DONE: UpdateStatusResponse = {
  stage: "done",
  status: "ok",
  previous_commit: "a6b162c6f",
  started_at: "20261006T100000Z",
  stage_elapsed_seconds: null,
  detail: null,
};

/**
 * AFTER AN UPDATE THAT SUCCEEDED (#2170 item 3). Polling stopped at `ok` and the card fell back on
 * the update check it had cached for an hour, so it offered the version just installed, with its
 * button, while the page ran the bundle from before.
 */
describe("the update card once a run it followed has succeeded", () => {
  it("asks the update check again and offers a reload instead of the update", () => {
    check = {
      current_version: "0.4.0",
      latest_version: "0.5.0",
      update_available: true,
      release_url: null,
      release_notes: null,
      checked_at: "2026-10-06T10:00:00Z",
      can_check: true,
    };
    status = running("smoke", 5);
    const { rerender } = render(<SystemSection />);
    expect(refetchCheck).not.toHaveBeenCalled();
    status = DONE;
    rerender(<SystemSection />);
    expect(refetchCheck).toHaveBeenCalled();
    expect(screen.getByText("Balance has been updated")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Reload page" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Update & restart/ })).not.toBeInTheDocument();
    expect(screen.queryByText(/Update available/)).not.toBeInTheDocument();
  });

  it("offers no reload for an update that ended before the page opened", () => {
    status = DONE;
    render(<SystemSection />);
    expect(refetchCheck).not.toHaveBeenCalled();
    expect(screen.queryByRole("button", { name: "Reload page" })).not.toBeInTheDocument();
  });
});

/**
 * A RESTART THAT NEVER ENDS (#2170 item 5). The status query kept polling on errors with the last
 * data, so the note said "Balance is restarting" for as long as the page stayed open, also when
 * the backend never came back.
 */
describe("the update card when Balance stays silent", () => {
  beforeEach(() => {
    vi.useFakeTimers();
  });
  afterEach(() => {
    vi.useRealTimers();
  });

  it("says after five minutes that Balance has not come back, and where to look", () => {
    status = running("restart", 4);
    const { rerender } = render(<SystemSection />);
    unanswered = true;
    rerender(<SystemSection />);
    act(() => {
      vi.advanceTimersByTime(4 * 60_000);
    });
    expect(screen.getByText(/Balance is restarting/)).toBeInTheDocument();
    act(() => {
      vi.advanceTimersByTime(60_000 + 1);
    });
    expect(screen.queryByText(/Balance is restarting/)).not.toBeInTheDocument();
    expect(screen.getByText(/has not answered for five minutes/)).toBeInTheDocument();
    expect(screen.getByText(/balance-self-update/)).toBeInTheDocument();
  });

  it("names the journal of this installation's own update unit, not a fixed one (#2227)", () => {
    status = { ...running("restart", 4), journal_command: "journalctl -u balance-self-update@x" };
    unanswered = true;
    render(<SystemSection />);
    act(() => {
      vi.advanceTimersByTime(5 * 60_000 + 1);
    });
    expect(screen.getByText("journalctl -u balance-self-update@x")).toBeInTheDocument();
    expect(screen.queryByText(/_SYSTEMD_USER_UNIT=balance-self-update\.service/)).toBeNull();
  });

  it("goes back to the plain note when Balance answers again, and counts afresh", () => {
    status = running("restart", 4);
    unanswered = true;
    const { rerender } = render(<SystemSection />);
    act(() => {
      vi.advanceTimersByTime(5 * 60_000 + 1);
    });
    expect(screen.getByText(/has not answered for five minutes/)).toBeInTheDocument();
    unanswered = false;
    rerender(<SystemSection />);
    expect(screen.queryByText(/has not answered/)).not.toBeInTheDocument();
    unanswered = true;
    rerender(<SystemSection />);
    expect(screen.getByText(/Balance is restarting/)).toBeInTheDocument();
  });
});

/**
 * A SECOND UPDATE WHILE ONE RUNS (#2237 item 3). The server refuses it with 409 and the code
 * `update.in_progress`; the card said "Update failed." for it, as for any refusal.
 */
describe("the update button while another update runs", () => {
  const AVAILABLE: UpdateCheckResponse = {
    current_version: "0.4.0",
    latest_version: "0.5.0",
    update_available: true,
    release_url: null,
    release_notes: null,
    checked_at: "2026-10-11T10:00:00Z",
    can_check: true,
  };

  it("says an update is already running, in the reader's language, not that it failed", async () => {
    check = AVAILABLE;
    applyUpdate.mockRejectedValue(
      new ApiError(409, "An update is running; wait for it to finish.", "update.in_progress"),
    );
    render(<SystemSection />);
    fireEvent.click(screen.getByRole("button", { name: /Update & restart/ }));
    expect(await screen.findByText(/An update is already running/)).toBeInTheDocument();
    expect(screen.queryByText("Update failed.")).not.toBeInTheDocument();
  });

  it("still says the update failed for any other refusal", async () => {
    check = AVAILABLE;
    applyUpdate.mockRejectedValue(
      new ApiError(503, "Update script not found. Installation incomplete."),
    );
    render(<SystemSection />);
    fireEvent.click(screen.getByRole("button", { name: /Update & restart/ }));
    expect(await screen.findByText("Update failed.")).toBeInTheDocument();
  });
});

/**
 * AN ORIGIN OFF GITHUB (#2237 item 7). The check had no repository to ask and answered as if the box
 * were up to date: the card said nothing, security releases included. It now says it cannot tell.
 */
describe("the update card for an installation whose origin is not on GitHub", () => {
  const UNASKED: UpdateCheckResponse = {
    current_version: "0.4.0",
    latest_version: null,
    update_available: false,
    release_url: null,
    release_notes: null,
    checked_at: "2026-10-11T10:00:00Z",
    can_check: false,
  };

  it("says it cannot see whether a newer version is out", () => {
    check = UNASKED;
    render(<SystemSection />);
    expect(screen.getByText(/cannot see whether a newer version is out/)).toBeInTheDocument();
  });

  // #2263 item 4: the same answer comes for an installation with no origin at all, or a private one,
  // so the sentence claims no "not on GitHub" that would be untrue for them.
  it("says nothing an installation without an origin, or with a private one, would find untrue", () => {
    check = UNASKED;
    render(<SystemSection />);
    const said = screen.getByText(/cannot see whether a newer version is out/).textContent ?? "";
    expect(said).not.toMatch(/not on GitHub/);
    expect(said).toMatch(/GitHub repository whose releases it can read/);
  });

  it("says nothing of it where the check could ask", () => {
    check = { ...UNASKED, can_check: true };
    render(<SystemSection />);
    expect(screen.queryByText(/cannot see whether a newer version is out/)).not.toBeInTheDocument();
  });
});
