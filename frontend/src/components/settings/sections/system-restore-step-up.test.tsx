/**
 * A restore asks for the password and the current code first (#1759). The warning under the
 * picked file says what a restore does; its button opens the step-up panel, and only the panel
 * sends the file — with the two factors. A refusal is a 403 on this route (a 401 would read as an
 * ended session) and keeps the panel open with its sentence.
 */
import { fireEvent, renderWithI18n as render, screen, waitFor } from "@/test/render";
import { within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { ApiError } from "@/lib/api";

const restore = vi.fn();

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
    useUpdateCheck: stub,
    useUpdateStatus: stub,
    useApplyUpdate: stub,
    useRestoreBackup: () => ({ mutateAsync: restore, isPending: false }),
    useSystemConnection: stub,
    useRecoveryKeyStatus: stub,
    useMakeRecoveryKey: stub,
    useSystemConfig: stub,
    useEraseRequest: stub,
    useRequestErase: stub,
  };
});

import { SystemSection } from "./system";

const FILE = new File([new Uint8Array([1, 2, 3])], "balance-backup.bkp", {
  type: "application/octet-stream",
});

function pickAndConfirm() {
  const input = document.querySelector('input[type="file"]') as HTMLInputElement;
  fireEvent.change(input, { target: { files: [FILE] } });
  fireEvent.click(screen.getByRole("button", { name: "Yes, restore" }));
}

function stepUp(code: string) {
  const panel = screen.getByRole("dialog", { name: "Restore" });
  fireEvent.change(within(panel).getByLabelText("Current password"), {
    target: { value: "pw-1759" },
  });
  fireEvent.change(within(panel).getByLabelText("Verification code"), { target: { value: code } });
  fireEvent.click(within(panel).getByRole("button", { name: "Yes, restore" }));
  return panel;
}

beforeEach(() => {
  restore.mockReset();
});

describe("restoring a backup from Settings → System", () => {
  it("sends the file only from the step-up panel, with the password and the code", async () => {
    restore.mockResolvedValue({ accepted: true, detail: "Database restored." });
    render(<SystemSection />);
    pickAndConfirm();
    expect(restore).not.toHaveBeenCalled();
    stepUp("123456");
    await waitFor(() =>
      expect(restore).toHaveBeenCalledWith({
        file: FILE,
        currentPassword: "pw-1759",
        totpCode: "123456",
        recoveryKey: "",
      }),
    );
    expect(await screen.findByText("Database restored.")).toBeInTheDocument();
  });

  it("keeps asking on a refused password or code", async () => {
    restore.mockRejectedValue(new ApiError(403, "Password or authenticator code is incorrect."));
    render(<SystemSection />);
    pickAndConfirm();
    const panel = stepUp("000000");
    expect(await within(panel).findByRole("alert")).toHaveTextContent(
      "Password or authenticator code is incorrect.",
    );
    expect(within(panel).getByLabelText("Verification code")).toHaveValue("");
    expect(screen.queryByText("Restore failed.")).not.toBeInTheDocument();
  });

  /* A copy of another machine, or the off-site copy, opens with its recovery key (#2081): typed
     under the warning, sent with the file; a copy that does not open says what it needs. */
  it("sends the recovery key typed under the warning", async () => {
    restore.mockResolvedValue({ accepted: true, detail: "Database restored." });
    render(<SystemSection />);
    const input = document.querySelector('input[type="file"]') as HTMLInputElement;
    fireEvent.change(input, { target: { files: [FILE] } });
    fireEvent.change(screen.getByLabelText("Recovery key"), {
      target: { value: "ABCD-EFGH-IJKL" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Yes, restore" }));
    stepUp("123456");
    await waitFor(() =>
      expect(restore).toHaveBeenCalledWith({
        file: FILE,
        currentPassword: "pw-1759",
        totpCode: "123456",
        recoveryKey: "ABCD-EFGH-IJKL",
      }),
    );
  });

  it("says a copy that does not open needs its recovery key", async () => {
    restore.mockRejectedValue(
      new ApiError(422, "This copy has no slot this server can open.", "backup.copy_refused"),
    );
    render(<SystemSection />);
    pickAndConfirm();
    stepUp("123456");
    expect(
      await screen.findByText(
        /A copy of another machine, or the off-site copy, needs its recovery key/,
      ),
    ).toBeInTheDocument();
    expect(screen.queryByText("Restore failed.")).not.toBeInTheDocument();
  });
});
