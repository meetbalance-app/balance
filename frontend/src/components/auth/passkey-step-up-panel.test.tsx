/**
 * Adding a passkey asks for the password and the code first (#1353). Measured: the step-up reaches
 * the registration; a refused one keeps the panel open with its sentence and clears the spent code;
 * any other failure goes to the caller, whose words for it already exist; empty fields send nothing.
 */
import { renderWithI18n as render, screen, fireEvent, waitFor } from "@/test/render";
import { beforeEach, describe, expect, it, vi } from "vitest";

const register = vi.fn();

vi.mock("@/lib/security/app-lock", () => ({
  registerAppLockPasskey: (...args: unknown[]) => register(...args),
}));

import { ApiError } from "@/lib/api";
import { PasskeyStepUpPanel } from "./passkey-step-up-panel";

const onEnrolled = vi.fn();
const onFailed = vi.fn();

function fill(password: string, code: string) {
  fireEvent.change(screen.getByLabelText("Current password"), { target: { value: password } });
  fireEvent.change(screen.getByLabelText("Verification code"), { target: { value: code } });
  fireEvent.click(screen.getByRole("button", { name: "Enable passkey lock" }));
}

beforeEach(() => {
  vi.clearAllMocks();
  render(
    <PasskeyStepUpPanel open onClose={() => {}} onEnrolled={onEnrolled} onFailed={onFailed} />,
  );
});

describe("the passkey step-up panel", () => {
  it("hands the password and the code to the registration, and reports the enrolment", async () => {
    const state = { enabled: true, credentialId: "cred_1353", userId: null };
    register.mockResolvedValue(state);
    fill("pw-1353", " 123456 ");
    await waitFor(() => expect(onEnrolled).toHaveBeenCalledWith(state));
    expect(register).toHaveBeenCalledWith("balance-user", {
      currentPassword: "pw-1353",
      totpCode: "123456",
    });
    expect(onFailed).not.toHaveBeenCalled();
  });

  it("stays open on a refusal, says so, and clears the spent code", async () => {
    register.mockRejectedValue(new ApiError(401, "Password or authenticator code is incorrect."));
    fill("pw-1353", "123456");
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Password or authenticator code is incorrect. A code works once",
    );
    expect(screen.getByLabelText("Verification code")).toHaveValue("");
    expect(screen.getByLabelText("Current password")).toHaveValue("pw-1353");
    expect(onFailed).not.toHaveBeenCalled();
    expect(onEnrolled).not.toHaveBeenCalled();
  });

  it("passes any other failure to the caller", async () => {
    const cancelled = new DOMException("cancelled", "NotAllowedError");
    register.mockRejectedValue(cancelled);
    fill("pw-1353", "123456");
    await waitFor(() => expect(onFailed).toHaveBeenCalledWith(cancelled));
  });

  it("sends nothing while a field is empty or the code is not a code", () => {
    fill("", "123456");
    fill("pw-1353", "12ab");
    expect(register).not.toHaveBeenCalled();
  });
});
