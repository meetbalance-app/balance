/**
 * Recovery codes from the app (#1068): the count is shown, a new set costs the password and the
 * authenticator code, a refusal names itself, and the new codes appear once with Copy and Download.
 */
import { renderWithI18n as render, screen, fireEvent, waitFor } from "@/test/render";
import { beforeEach, describe, expect, it, vi } from "vitest";

const status = vi.fn();
const regenerate = vi.fn();

vi.mock("@/lib/api", async (importOriginal) => {
  const actual = (await importOriginal()) as Record<string, unknown>;
  return {
    ...actual,
    authApi: {
      ...(actual.authApi as Record<string, unknown>),
      recoveryCodesStatus: () => status(),
      regenerateRecoveryCodes: (password: string, code: string) => regenerate(password, code),
    },
  };
});

const copyText = vi.fn();
vi.mock("@/lib/clipboard", () => ({ copyText: (text: string) => copyText(text) }));

import { ApiError } from "@/lib/api";
import { RecoveryCodesPanel } from "./recovery-codes-panel";

beforeEach(() => {
  vi.clearAllMocks();
  status.mockResolvedValue({ remaining: 7, total: 10 });
});

describe("the recovery-codes panel", () => {
  it("says how many are left and never lists them", async () => {
    render(<RecoveryCodesPanel open onClose={() => {}} />);
    await waitFor(() => expect(screen.getByText("7 of 10 codes left")).toBeInTheDocument());
    expect(screen.queryByTestId("recovery-codes")).toBeNull();
  });

  it("issues a new set behind the password and the code, and shows the codes once", async () => {
    regenerate.mockResolvedValue({ recovery_codes: ["AAAA-1111", "BBBB-2222"] });
    render(<RecoveryCodesPanel open onClose={() => {}} />);
    fireEvent.change(screen.getByLabelText("Current password"), { target: { value: "pw" } });
    fireEvent.change(screen.getByLabelText("Verification code"), { target: { value: "123456" } });
    fireEvent.click(screen.getByRole("button", { name: "New set of codes" }));
    await waitFor(() => expect(screen.getByTestId("recovery-codes")).toBeInTheDocument());
    expect(regenerate).toHaveBeenCalledWith("pw", "123456");
    expect(screen.getByText("AAAA-1111")).toBeInTheDocument();
    expect(screen.getByText("2 of 2 codes left")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Copy codes" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Download codes" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "New set of codes" })).toBeNull();
  });

  it("refuses a wrong password or code in words, and keeps the form", async () => {
    regenerate.mockRejectedValue(new ApiError(401, "Password or authenticator code is incorrect."));
    render(<RecoveryCodesPanel open onClose={() => {}} />);
    fireEvent.change(screen.getByLabelText("Current password"), { target: { value: "pw" } });
    fireEvent.change(screen.getByLabelText("Verification code"), { target: { value: "000000" } });
    fireEvent.click(screen.getByRole("button", { name: "New set of codes" }));
    await waitFor(() =>
      expect(screen.getByRole("alert")).toHaveTextContent(
        "Password or authenticator code is incorrect.",
      ),
    );
    expect(screen.queryByTestId("recovery-codes")).toBeNull();
  });

  it("does not send an empty password or a malformed code", () => {
    render(<RecoveryCodesPanel open onClose={() => {}} />);
    fireEvent.change(screen.getByLabelText("Verification code"), { target: { value: "12" } });
    fireEvent.click(screen.getByRole("button", { name: "New set of codes" }));
    expect(regenerate).not.toHaveBeenCalled();
  });

  it("says so when the codes could not be copied (#1379)", async () => {
    // Plain http on the LAN has no clipboard object; this button used to do nothing there.
    copyText.mockResolvedValue(false);
    regenerate.mockResolvedValue({ recovery_codes: ["AAAA-1111", "BBBB-2222"] });
    render(<RecoveryCodesPanel open onClose={() => {}} />);
    fireEvent.change(screen.getByLabelText("Current password"), { target: { value: "pw" } });
    fireEvent.change(screen.getByLabelText("Verification code"), { target: { value: "123456" } });
    fireEvent.click(screen.getByRole("button", { name: "New set of codes" }));
    await waitFor(() => expect(screen.getByTestId("recovery-codes")).toBeInTheDocument());
    fireEvent.click(screen.getByRole("button", { name: "Copy codes" }));
    expect(await screen.findByRole("button", { name: "Copy failed" })).toBeInTheDocument();
    expect(copyText).toHaveBeenCalledWith("AAAA-1111\nBBBB-2222\n");
  });
});
