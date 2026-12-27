/**
 * #1145 — a dismissed passkey sheet is not "Passkey sign-in failed".
 *
 * Cancelling is the most common way the ceremony ends: the reader taps "Sign in with passkey",
 * sees the browser's sheet, and closes it. simplewebauthn reports that as a `WebAuthnError` with
 * code `ERROR_PASSTHROUGH_SEE_CAUSE_PROPERTY` and the `NotAllowedError` in `cause` — never as the
 * `DOMException` the form used to test for — so the branch meant for it was dead and every
 * dismissal fell through to the generic failure sentence.
 */
import { renderWithI18n as render, screen, waitFor } from "@/test/render";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { WebAuthnError, startAuthentication } from "@simplewebauthn/browser";
import { LoginForm } from "./login-form";

vi.mock("@/lib/auth/context", () => ({
  useAuth: () => ({
    markAuthenticated: vi.fn(),
  }),
}));

vi.mock("@simplewebauthn/browser", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@simplewebauthn/browser")>();
  return { ...actual, startAuthentication: vi.fn() };
});

vi.mock("@/lib/api", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@/lib/api")>();
  return {
    ...actual,
    authApi: {
      ...actual.authApi,
      webauthnLoginOptions: vi.fn().mockResolvedValue({
        challenge_id: "c-1",
        options: { challenge: "abc", rpId: "balance.internal" },
      }),
    },
  };
});

describe("LoginForm — the reader closes the passkey sheet", () => {
  it("shows no failure for the passthrough NotAllowedError simplewebauthn throws", async () => {
    vi.mocked(startAuthentication).mockRejectedValueOnce(
      new WebAuthnError({
        message: "The operation either timed out or was not allowed.",
        code: "ERROR_PASSTHROUGH_SEE_CAUSE_PROPERTY",
        cause: new DOMException("cancelled", "NotAllowedError"),
      }),
    );
    render(<LoginForm />);
    const button = screen.getByRole("button", { name: "Sign in with passkey" });

    await userEvent.click(button);

    await waitFor(() => expect(button).toBeEnabled());
    expect(startAuthentication).toHaveBeenCalledTimes(1);
    expect(
      screen.queryByText("Passkey sign-in failed. Try your password."),
    ).not.toBeInTheDocument();
  });

  it("shows no failure for an aborted ceremony either", async () => {
    vi.mocked(startAuthentication).mockRejectedValueOnce(
      new WebAuthnError({
        message: "Authentication ceremony was sent an abort signal",
        code: "ERROR_CEREMONY_ABORTED",
        cause: new DOMException("aborted", "AbortError"),
      }),
    );
    render(<LoginForm />);
    const button = screen.getByRole("button", { name: "Sign in with passkey" });

    await userEvent.click(button);

    await waitFor(() => expect(button).toBeEnabled());
    expect(
      screen.queryByText("Passkey sign-in failed. Try your password."),
    ).not.toBeInTheDocument();
  });
});
