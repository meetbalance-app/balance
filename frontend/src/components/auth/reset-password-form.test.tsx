/**
 * The reset link's page: the token leaves the address bar, goes only in the two request bodies,
 * the second factor is asked only when the server says the link asks it, and a link that cannot
 * be used reads the same whatever the reason.
 */
import { renderWithI18n as render, screen, waitFor } from "@/test/render";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { ApiError, authApi } from "@/lib/api";
import { forgetResetToken } from "@/lib/auth/reset-token";
import { forgetSetupToken, setupTokenHeaders } from "@/lib/auth/setup-token";
import en from "@/lib/i18n/messages/en.json";
import type { AuthStatus } from "@/lib/types";
import { ResetPasswordForm } from "./reset-password-form";

vi.mock("@/lib/api", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@/lib/api")>();
  return {
    ...actual,
    authApi: {
      ...actual.authApi,
      passwordResetCheck: vi.fn(),
      passwordReset: vi.fn(),
      status: vi.fn(),
    },
  };
});

const TOKEN = "c".repeat(43); // a fixture, not a real token
const NEW_PASSWORD = "lantern orchard quietly"; // a fixture
const check = vi.mocked(authApi.passwordResetCheck);
const reset = vi.mocked(authApi.passwordReset);
const status = vi.mocked(authApi.status);

/** `/auth/status` after a full link reset 2FA: no setup yet, and whether it asks a setup token. */
function statusAsking(required: boolean): AuthStatus {
  return {
    setup_complete: false,
    authenticated: false,
    username: null,
    totp_enabled: false,
    demo_instance: false,
    setup_token_required: required,
  };
}

function openLink() {
  window.history.replaceState(null, "", `/reset-password#token=${TOKEN}`);
}

async function fillPasswords(user: ReturnType<typeof userEvent.setup>, repeat = NEW_PASSWORD) {
  await user.type(await screen.findByLabelText(en.auth.newPassword), NEW_PASSWORD);
  await user.type(screen.getByLabelText(en.auth.repeatNewPassword), repeat);
}

beforeEach(() => {
  forgetResetToken();
  forgetSetupToken();
  window.sessionStorage.clear();
  check.mockReset();
  reset.mockReset();
  status.mockReset();
  window.localStorage.clear();
});

describe("the reset link's page", () => {
  it("takes the token out of the address bar and sends it only in the body", async () => {
    openLink();
    check.mockResolvedValue({ scope: "password", needs_second_factor: false });
    reset.mockResolvedValue(undefined);
    const user = userEvent.setup();
    render(<ResetPasswordForm />);
    expect(window.location.hash).toBe("");
    expect(check).toHaveBeenCalledWith(TOKEN);
    await fillPasswords(user);
    expect(screen.queryByLabelText(en.auth.code)).toBeNull();
    await user.click(screen.getByRole("button", { name: en.passwordReset.submit }));
    expect(reset).toHaveBeenCalledWith({ token: TOKEN, new_password: NEW_PASSWORD });
    expect(await screen.findByText(en.passwordReset.doneTitle)).toBeInTheDocument();
    expect(screen.getByText(en.passwordReset.doneSignIn)).toBeInTheDocument();
    expect(window.sessionStorage.getItem("balance.reset-token")).toBeNull();
  });

  it("asks the second factor only when the link asks it, and sends a recovery code as one", async () => {
    openLink();
    check.mockResolvedValue({ scope: "password", needs_second_factor: true });
    reset.mockResolvedValue(undefined);
    const user = userEvent.setup();
    render(<ResetPasswordForm />);
    expect(
      await screen.findByText(new RegExp(en.passwordReset.keepsTwoFactor.slice(0, 30))),
    ).toBeInTheDocument();
    await fillPasswords(user);
    await user.click(screen.getByRole("button", { name: en.passwordReset.submit }));
    expect(reset).not.toHaveBeenCalled();
    expect(screen.getByRole("alert")).toHaveTextContent(en.passwordReset.codeRequired);
    await user.click(screen.getByRole("button", { name: en.auth.useRecoveryCode }));
    await user.type(screen.getByLabelText(en.auth.recoveryCode), "abcd-efgh");
    await user.click(screen.getByRole("button", { name: en.passwordReset.submit }));
    expect(reset).toHaveBeenCalledWith({
      token: TOKEN,
      new_password: NEW_PASSWORD,
      recovery_code: "abcd-efgh",
    });
  });

  it("says a wrong code is wrong and clears it", async () => {
    openLink();
    check.mockResolvedValue({ scope: "password", needs_second_factor: true });
    reset.mockRejectedValue(new ApiError(401, "no", "password_reset.second_factor_wrong"));
    const user = userEvent.setup();
    render(<ResetPasswordForm />);
    await fillPasswords(user);
    await user.type(screen.getByLabelText(en.auth.code), "123456");
    await user.click(screen.getByRole("button", { name: en.passwordReset.submit }));
    expect(reset).toHaveBeenCalledWith({
      token: TOKEN,
      new_password: NEW_PASSWORD,
      totp_code: "123456",
    });
    expect(await screen.findByRole("alert")).toHaveTextContent(en.auth.invalidCode);
    expect(screen.getByLabelText(en.auth.code)).toHaveValue("");
  });

  it("says a full link resets 2FA, and sends the reader on to set it up", async () => {
    openLink();
    check.mockResolvedValue({ scope: "full", needs_second_factor: false });
    reset.mockResolvedValue(undefined);
    status.mockResolvedValue(statusAsking(true));
    const user = userEvent.setup();
    render(<ResetPasswordForm />);
    expect(
      await screen.findByText(new RegExp(en.passwordReset.resetsTwoFactor.slice(0, 30))),
    ).toBeInTheDocument();
    await fillPasswords(user);
    await user.click(screen.getByRole("button", { name: en.passwordReset.submit }));
    expect(await screen.findByText(en.passwordReset.doneSetup)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: en.passwordReset.continue })).toHaveAttribute(
      "href",
      "/",
    );
    // The spent link opens the setup wizard that follows (#2628); the reset page keeps no copy.
    expect(setupTokenHeaders()).toEqual({ "X-Setup-Token": TOKEN });
    expect(window.sessionStorage.getItem("balance.reset-token")).toBeNull();
  });

  it.each([
    ["keeps no copy where setup asks no token (self-hosted)", false, {}],
    ["keeps it where the status cannot be read", "fails", { "X-Setup-Token": TOKEN }],
  ] as const)("a full link %s", async (_name, required, headers) => {
    openLink();
    check.mockResolvedValue({ scope: "full", needs_second_factor: false });
    reset.mockResolvedValue(undefined);
    if (required === "fails") status.mockRejectedValue(new ApiError(503, "down"));
    else status.mockResolvedValue(statusAsking(required));
    const user = userEvent.setup();
    render(<ResetPasswordForm />);
    await fillPasswords(user);
    await user.click(screen.getByRole("button", { name: en.passwordReset.submit }));
    expect(await screen.findByText(en.passwordReset.doneSetup)).toBeInTheDocument();
    expect(setupTokenHeaders()).toEqual(headers);
    if (required === false) expect(window.localStorage.getItem("balance.setup-grant")).toBeNull();
  });

  it("hands a password link's token to nothing after it", async () => {
    openLink();
    check.mockResolvedValue({ scope: "password", needs_second_factor: false });
    reset.mockResolvedValue(undefined);
    const user = userEvent.setup();
    render(<ResetPasswordForm />);
    await fillPasswords(user);
    await user.click(screen.getByRole("button", { name: en.passwordReset.submit }));
    expect(await screen.findByText(en.passwordReset.doneSignIn)).toBeInTheDocument();
    expect(setupTokenHeaders()).toEqual({});
  });

  it("refuses two passwords that differ before asking the server", async () => {
    openLink();
    check.mockResolvedValue({ scope: "password", needs_second_factor: false });
    const user = userEvent.setup();
    render(<ResetPasswordForm />);
    await fillPasswords(user, `${NEW_PASSWORD}x`);
    await user.click(screen.getByRole("button", { name: en.passwordReset.submit }));
    expect(reset).not.toHaveBeenCalled();
    expect(screen.getByRole("alert")).toHaveTextContent(en.auth.attemptNoMatch);
  });

  it("names a refused password", async () => {
    openLink();
    check.mockResolvedValue({ scope: "password", needs_second_factor: false });
    reset.mockRejectedValue(new ApiError(422, "no", "password.common"));
    const user = userEvent.setup();
    render(<ResetPasswordForm />);
    await fillPasswords(user);
    await user.click(screen.getByRole("button", { name: en.passwordReset.submit }));
    expect(await screen.findByRole("alert")).toHaveTextContent(en.auth.passwordCommon);
  });

  it("shows one sentence for a link that cannot be used, and forgets it", async () => {
    openLink();
    check.mockRejectedValue(new ApiError(400, "no", "password_reset.invalid_link"));
    render(<ResetPasswordForm />);
    expect(await screen.findByRole("alert")).toHaveTextContent(en.passwordReset.invalid);
    await waitFor(() => expect(window.sessionStorage.getItem("balance.reset-token")).toBeNull());
    expect(screen.queryByLabelText(en.auth.newPassword)).toBeNull();
  });

  it("shows the same sentence without a token, and asks the server nothing", async () => {
    window.history.replaceState(null, "", "/reset-password");
    render(<ResetPasswordForm />);
    expect(await screen.findByRole("alert")).toHaveTextContent(en.passwordReset.invalid);
    expect(check).not.toHaveBeenCalled();
  });
});
