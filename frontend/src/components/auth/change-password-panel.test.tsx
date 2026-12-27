/**
 * A new password asks for the authenticator code as well (#2014): the panel sends the password,
 * the trimmed code and the new password; a refusal names both factors and clears the spent code; a
 * locked account says so; a missing code sends nothing.
 */
import { renderWithI18n as render, screen, fireEvent, waitFor } from "@/test/render";
import { beforeEach, describe, expect, it, vi } from "vitest";

const changePassword = vi.fn();

vi.mock("@/lib/api", async (importOriginal) => {
  const actual = (await importOriginal()) as Record<string, unknown>;
  return {
    ...actual,
    authApi: {
      ...(actual.authApi as Record<string, unknown>),
      changePassword: (current: string, code: string, next: string) =>
        changePassword(current, code, next),
    },
  };
});

import { ApiError } from "@/lib/api";
import { ChangePasswordPanel } from "./change-password-panel";

const NEXT = "a-new-password-2014";

function fill(current: string, code: string) {
  fireEvent.change(screen.getByLabelText("Current password"), { target: { value: current } });
  fireEvent.change(screen.getByLabelText("Verification code"), { target: { value: code } });
  fireEvent.change(screen.getByLabelText("New password"), { target: { value: NEXT } });
  fireEvent.change(screen.getByLabelText("Repeat new password"), { target: { value: NEXT } });
  fireEvent.click(screen.getByRole("button", { name: "Save password" }));
}

const onClose = vi.fn();

beforeEach(() => {
  vi.clearAllMocks();
  render(<ChangePasswordPanel open onClose={onClose} />);
});

describe("the change-password panel", () => {
  it("sends the password, the trimmed code and the new password", async () => {
    changePassword.mockResolvedValue(undefined);
    fill("pw-2014", " 123456 ");
    await waitFor(() => expect(changePassword).toHaveBeenCalledWith("pw-2014", "123456", NEXT));
    await waitFor(() => expect(onClose).toHaveBeenCalled());
  });

  it("names both factors on a refusal and clears the spent code", async () => {
    changePassword.mockRejectedValue(
      new ApiError(401, "Password or authenticator code is incorrect."),
    );
    fill("pw-2014", "123456");
    expect(
      await screen.findByText(/Password or authenticator code is incorrect\./),
    ).toBeInTheDocument();
    expect(screen.getByLabelText("Verification code")).toHaveValue("");
    expect(screen.getByLabelText("Current password")).toHaveValue("pw-2014");
    expect(onClose).not.toHaveBeenCalled();
  });

  it("says so when the account is locked", async () => {
    changePassword.mockRejectedValue(new ApiError(423, "Account temporarily locked."));
    fill("pw-2014", "123456");
    expect(
      await screen.findByText("Account temporarily locked after too many attempts."),
    ).toBeInTheDocument();
  });

  it("measures the length without the spaces around it, as the server does (#2166)", async () => {
    const padded = "  password12  ";
    fireEvent.change(screen.getByLabelText("Current password"), { target: { value: "pw-2014" } });
    fireEvent.change(screen.getByLabelText("Verification code"), { target: { value: "123456" } });
    fireEvent.change(screen.getByLabelText("New password"), { target: { value: padded } });
    fireEvent.change(screen.getByLabelText("Repeat new password"), { target: { value: padded } });
    const rule = screen.getByText("At least 12 characters").closest("li");
    expect(rule?.querySelector("svg")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Save password" }));
    expect(await screen.findByText("The new password is too short.")).toBeInTheDocument();
    expect(changePassword).not.toHaveBeenCalled();
  });

  it("sends nothing while the code is not a code", () => {
    fill("pw-2014", "");
    fill("pw-2014", "12ab");
    expect(changePassword).not.toHaveBeenCalled();
  });
});
