/**
 * Downloading a backup asks what restoring one asks (#1959): the password and the current code.
 * A backup holds every table, the sign-in included, and the button sent it to anyone holding the
 * session. The button now opens the step-up panel and only the panel downloads; a refusal is a 403
 * on this route (a 401 would read as an ended session) and keeps the panel open with its sentence.
 */
import { fireEvent, renderWithI18n as render, screen, waitFor } from "@/test/render";
import { within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { ApiError } from "@/lib/api";

const download = vi.fn();
const saveBlobAsFile = vi.fn();

vi.mock("@/lib/download-blob", () => ({
  saveBlobAsFile: (...args: unknown[]) => saveBlobAsFile(...args),
}));

vi.mock("@/hooks/use-api", () => {
  const stub = () => ({ data: undefined, isLoading: false, isPending: false, mutate: vi.fn() });
  return {
    useSystemVersion: stub,
    useSystemHealth: stub,
    useSyncStatus: stub,
    useFxRates: stub,
    useFxRefresh: stub,
    useDownloadOnlineBackup: () => ({ mutateAsync: download, isPending: false }),
    useRestartBackend: stub,
    useUpdateCheck: stub,
    useUpdateStatus: stub,
    useApplyUpdate: stub,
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

const BLOB = new Blob([new Uint8Array([1, 2, 3])]);

function stepUp(code: string) {
  const panel = screen.getByRole("dialog", { name: "Download backup" });
  fireEvent.change(within(panel).getByLabelText("Current password"), {
    target: { value: "pw-1959" },
  });
  fireEvent.change(within(panel).getByLabelText("Verification code"), { target: { value: code } });
  fireEvent.click(within(panel).getByRole("button", { name: "Download backup" }));
  return panel;
}

beforeEach(() => {
  download.mockReset();
  saveBlobAsFile.mockReset();
});

describe("downloading a backup from Settings → System", () => {
  it("downloads only from the step-up panel, with the password and the code", async () => {
    download.mockResolvedValue({ blob: BLOB, file_name: "balance-backup-20261004.bkp" });
    render(<SystemSection />);
    fireEvent.click(screen.getByRole("button", { name: "Download" }));
    expect(download).not.toHaveBeenCalled();
    stepUp("123456");
    await waitFor(() =>
      expect(download).toHaveBeenCalledWith({ currentPassword: "pw-1959", totpCode: "123456" }),
    );
    expect(saveBlobAsFile).toHaveBeenCalledWith(BLOB, "balance-backup-20261004.bkp");
    expect(await screen.findByText("Online backup downloaded.")).toBeInTheDocument();
  });

  it("keeps asking on a refused password or code, and saves nothing", async () => {
    download.mockRejectedValue(new ApiError(403, "Password or authenticator code is incorrect."));
    render(<SystemSection />);
    fireEvent.click(screen.getByRole("button", { name: "Download" }));
    const panel = stepUp("000000");
    expect(await within(panel).findByRole("alert")).toHaveTextContent(
      "Password or authenticator code is incorrect.",
    );
    expect(within(panel).getByLabelText("Verification code")).toHaveValue("");
    expect(saveBlobAsFile).not.toHaveBeenCalled();
    expect(screen.queryByText("Online backup failed.")).not.toBeInTheDocument();
  });
});
