/**
 * A new password switches this browser's app lock off (#2146, item 5).
 *
 * `POST /auth/change-password` deletes every passkey of the account, as signing out everywhere
 * does (#1353). That path switched the lock off (#2103); the password panel did not, so the lock
 * stayed on and asked, at the next start, for a passkey that no longer existed. A refused change
 * deletes nothing and leaves the lock as it was.
 */
import { renderWithI18n as render, screen, fireEvent, waitFor } from "@/test/render";
import { beforeEach, describe, expect, it, vi } from "vitest";
import en from "@/lib/i18n/messages/en.json";

const changePassword = vi.fn();
const disableAppLock = vi.fn();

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
vi.mock("@/lib/security/app-lock", async (importOriginal) => {
  const actual = (await importOriginal()) as Record<string, unknown>;
  return { ...actual, disableAppLock: () => disableAppLock() };
});

import { ApiError } from "@/lib/api";
import { ChangePasswordPanel } from "./change-password-panel";

const NEXT = "a-new-password-2146";
const onClose = vi.fn();

function save() {
  render(<ChangePasswordPanel open onClose={onClose} />);
  fireEvent.change(screen.getByLabelText("Current password"), { target: { value: "pw-2146" } });
  fireEvent.change(screen.getByLabelText("Verification code"), { target: { value: "123456" } });
  fireEvent.change(screen.getByLabelText("New password"), { target: { value: NEXT } });
  fireEvent.change(screen.getByLabelText("Repeat new password"), { target: { value: NEXT } });
  fireEvent.click(screen.getByRole("button", { name: "Save password" }));
}

beforeEach(() => {
  vi.clearAllMocks();
});

describe("a new password and the app lock", () => {
  it("switches the lock off once the password is changed", async () => {
    changePassword.mockResolvedValue(undefined);
    save();
    await waitFor(() => expect(onClose).toHaveBeenCalled());
    expect(disableAppLock).toHaveBeenCalledTimes(1);
  });

  it("leaves the lock as it was when the change is refused", async () => {
    changePassword.mockRejectedValue(
      new ApiError(401, "Password or authenticator code is incorrect."),
    );
    save();
    await waitFor(() => expect(changePassword).toHaveBeenCalled());
    expect(await screen.findByText(en.auth.stepUpRefused)).toBeInTheDocument();
    expect(disableAppLock).not.toHaveBeenCalled();
  });
});
