/**
 * The account menu's panels on a session that has ended (#2146, item 2).
 *
 * The step-up panel learned that `require_user`'s 401 ("Authentication required.") is an ended
 * session and no wrong password (#2114); its siblings did not. Changing the password, a new set of
 * recovery codes and a new authenticator, its begin and its confirm, read every 401 as a refused
 * password or code. Each now sends the app to the sign-in screen first, as the step-up panel does,
 * and keeps its own sentence for a real refusal.
 */
import { renderWithI18n as render, screen, fireEvent, waitFor } from "@/test/render";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import en from "@/lib/i18n/messages/en.json";

const changePassword = vi.fn();
const status = vi.fn();
const regenerate = vi.fn();
const begin = vi.fn();
const confirm = vi.fn();

vi.mock("@/lib/api", async (importOriginal) => {
  const actual = (await importOriginal()) as Record<string, unknown>;
  return {
    ...actual,
    authApi: {
      ...(actual.authApi as Record<string, unknown>),
      changePassword: (current: string, code: string, next: string) =>
        changePassword(current, code, next),
      recoveryCodesStatus: () => status(),
      regenerateRecoveryCodes: (password: string, code: string) => regenerate(password, code),
      totpReenrollBegin: (password: string, code?: string, recovery?: string) =>
        begin(password, code, recovery),
      totpReenrollConfirm: (token: string, code: string) => confirm(token, code),
    },
  };
});
vi.mock("@/lib/auth/context", () => ({ useAuth: () => ({ logout: vi.fn() }) }));
vi.mock("@/lib/clipboard", () => ({ copyText: vi.fn() }));

import { ApiError, setUnauthorizedHandler } from "@/lib/api";
import { ChangePasswordPanel } from "./change-password-panel";
import { RecoveryCodesPanel } from "./recovery-codes-panel";
import { TotpReenrollPanel } from "./totp-reenroll-panel";

// `authRequest`'s shape of `require_user`'s answer.
const ENDED = () => new ApiError(401, "Authentication required. [request_id=req-2146]");
const NEXT = "a-new-password-2146";

let signedOut = vi.fn<() => void>();

beforeEach(() => {
  vi.clearAllMocks();
  signedOut = vi.fn<() => void>();
  setUnauthorizedHandler(signedOut);
  status.mockResolvedValue({ remaining: 7, total: 10 });
});

afterEach(() => setUnauthorizedHandler(null));

function factors() {
  fireEvent.change(screen.getByLabelText(en.auth.currentPassword), { target: { value: "pw" } });
  fireEvent.change(screen.getByLabelText(en.auth.code), { target: { value: "123456" } });
}

describe("an ended session in the account menu's panels", () => {
  it("change password goes to the sign-in screen, not to a wrong password", async () => {
    changePassword.mockRejectedValue(ENDED());
    render(<ChangePasswordPanel open onClose={() => {}} />);
    factors();
    fireEvent.change(screen.getByLabelText("New password"), { target: { value: NEXT } });
    fireEvent.change(screen.getByLabelText("Repeat new password"), { target: { value: NEXT } });
    fireEvent.click(screen.getByRole("button", { name: "Save password" }));

    await waitFor(() => expect(signedOut).toHaveBeenCalledTimes(1));
    expect(screen.queryByText(en.auth.stepUpRefused)).toBeNull();
  });

  it("a new set of recovery codes goes to the sign-in screen, not to a wrong password", async () => {
    regenerate.mockRejectedValue(ENDED());
    render(<RecoveryCodesPanel open onClose={() => {}} />);
    factors();
    fireEvent.click(screen.getByRole("button", { name: "New set of codes" }));

    await waitFor(() => expect(signedOut).toHaveBeenCalledTimes(1));
    expect(screen.queryByText(en.auth.recoveryRegenerateRefused)).toBeNull();
  });

  it("a new authenticator's begin goes to the sign-in screen, not to a wrong factor", async () => {
    begin.mockRejectedValue(ENDED());
    render(<TotpReenrollPanel open onClose={() => {}} />);
    factors();
    fireEvent.click(screen.getByRole("button", { name: "New authenticator" }));

    await waitFor(() => expect(signedOut).toHaveBeenCalledTimes(1));
    expect(screen.queryByText(en.auth.twoStepBeginRefused)).toBeNull();
  });

  it("a new authenticator's confirm goes to the sign-in screen, not to a wrong code", async () => {
    begin.mockResolvedValue({
      provisioning_uri: "otpauth://totp/Balance:alice?secret=JBSWY3DPEHPK3PXP&issuer=Balance",
      secret: "JBSWY3DPEHPK3PXP",
      token: "MTo.sig",
    });
    confirm.mockRejectedValue(ENDED());
    render(<TotpReenrollPanel open onClose={() => {}} />);
    factors();
    fireEvent.click(screen.getByRole("button", { name: "New authenticator" }));
    await waitFor(() => expect(screen.getByTestId("two-step-secret")).toBeInTheDocument());
    fireEvent.change(screen.getByLabelText("Enter the code from your app to confirm."), {
      target: { value: "654321" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Confirm" }));

    await waitFor(() => expect(signedOut).toHaveBeenCalledTimes(1));
    expect(screen.queryByText(en.auth.twoStepConfirmRefused)).toBeNull();
  });

  it("a refused password or code still says so, and signs nobody out", async () => {
    regenerate.mockRejectedValue(
      new ApiError(401, "Password or authenticator code is incorrect. [request_id=req-2146]"),
    );
    render(<RecoveryCodesPanel open onClose={() => {}} />);
    factors();
    fireEvent.click(screen.getByRole("button", { name: "New set of codes" }));

    expect(await screen.findByText(en.auth.recoveryRegenerateRefused)).toBeInTheDocument();
    expect(signedOut).not.toHaveBeenCalled();
  });
});
