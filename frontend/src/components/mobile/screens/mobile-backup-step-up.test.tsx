/**
 * The phone's Download backup asks the password and the current code first, as the desktop's does
 * (#1959). A backup holds every table, the sign-in included; the tap fetched it with the session
 * alone. Only the step-up panel downloads now, and what it fetched still goes to the shared saver.
 */
import { fireEvent, renderWithI18n as render, screen, waitFor } from "@/test/render";
import { within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import * as useApi from "@/hooks/use-api";

vi.mock("@/hooks/use-api", async (importOriginal) => {
  const stub = () => ({ data: undefined, isLoading: false, isPending: false, mutate: vi.fn() });
  const actual = (await importOriginal()) as Record<string, unknown>;
  return Object.fromEntries(Object.keys(actual).map((name) => [name, vi.fn(stub)]));
});
vi.mock("@/hooks/queries/system", async (importOriginal) => {
  const stub = () => ({ data: undefined, isLoading: false, isPending: false, mutate: vi.fn() });
  const actual = (await importOriginal()) as Record<string, unknown>;
  return Object.fromEntries(Object.keys(actual).map((name) => [name, vi.fn(stub)]));
});
vi.mock("@/lib/auth/context", () => ({
  useAuth: () => ({ user: null, logout: vi.fn(), status: { demo_instance: false } }),
}));

const saveBlobAsFile = vi.fn();
vi.mock("@/lib/download-blob", () => ({
  saveBlobAsFile: (...args: unknown[]) => saveBlobAsFile(...args),
}));

vi.mock("next/navigation", () => ({
  usePathname: () => "/settings",
  useRouter: () => ({ push: vi.fn(), replace: vi.fn(), back: vi.fn() }),
  useSearchParams: () => new URLSearchParams("s=system"),
}));

import { MobileSettings } from "./mobile-settings";
import { answerFetches, NO_ANSWER } from "@/test/network-brake";

const download = vi.fn();
const BLOB = new Blob([new Uint8Array([1, 2, 3])]);

beforeEach(() => {
  answerFetches({ "/api/v1/region": NO_ANSWER });
  download.mockReset().mockResolvedValue({ blob: BLOB, file_name: "balance-backup.bkp" });
  saveBlobAsFile.mockReset();
  vi.mocked(useApi.useDownloadOnlineBackup).mockReturnValue({
    mutateAsync: download,
    isPending: false,
  } as never);
});

describe("the phone's Download backup", () => {
  it("downloads only from the step-up panel, with the password and the code", async () => {
    render(<MobileSettings />);
    fireEvent.click(screen.getByRole("button", { name: "Download backup" }));
    expect(download).not.toHaveBeenCalled();

    const panel = await screen.findByRole("dialog", { name: "Download backup" });
    fireEvent.change(within(panel).getByLabelText("Current password"), {
      target: { value: "pw-1959" },
    });
    fireEvent.change(within(panel).getByLabelText("Verification code"), {
      target: { value: "123456" },
    });
    fireEvent.click(within(panel).getByRole("button", { name: "Download backup" }));

    await waitFor(() =>
      expect(download).toHaveBeenCalledWith({ currentPassword: "pw-1959", totpCode: "123456" }),
    );
    expect(saveBlobAsFile).toHaveBeenCalledWith(BLOB, "balance-backup.bkp");
    expect(await screen.findByText("Backup saved.")).toBeInTheDocument();
  });
});
