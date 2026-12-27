/**
 * #1116 — a passkey bound to another address gets a sentence that names the setting.
 *
 * When the derived RP ID moves under a registered passkey (a proxy that rewrites Host, a new
 * domain, a listed proxy that is no longer listed), the browser refuses the ceremony before any
 * prompt: `SecurityError`, which simplewebauthn reports as `ERROR_INVALID_RP_ID`. The form used to
 * fold that into "Passkey sign-in failed. Try your password." — true, and it sent the self-hoster
 * nowhere. The sentence now says the passkey belongs to a different address and that
 * `WEBAUTHN_RP_ID` is the value whoever runs this Balance sets.
 *
 * `untilApplyscript` was `it.fails` while `login-form.tsx` (auth UI, maintainer-applied) still
 * carried the old branch; the applyscript that landed the branch flipped the alias to `it`, so the
 * test now runs as an ordinary one.
 *
 * #1085 — a passkey confirms a password login on the code step (owner, 20 September 2026: A).
 * The second step accepted an authenticator code or a recovery code and nothing else; a passkey
 * registered for this account could only sign in from the FIRST step. *Confirm with passkey* on
 * the code step runs the same ceremony the first step runs — the passkey demands user
 * verification, so it is two factors on its own and the server is unchanged. `untilApplyscript1085`
 * carried the same `it.fails` contract as the alias above and is `it` now, for the same reason.
 */
import { renderWithI18n as render, screen, fireEvent } from "@/test/render";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { WebAuthnError, startAuthentication } from "@simplewebauthn/browser";
import { authApi } from "@/lib/api";
import en from "@/lib/i18n/messages/en.json";
import { LoginForm } from "./login-form";

/** The dictionary value behind a dotted key, so the test asserts the sentence the reader gets. */
function message(key: string): string {
  const value = key
    .split(".")
    .reduce<unknown>((node, part) => (node as Record<string, unknown>)[part], en);
  if (typeof value !== "string") throw new Error(`${key} is not a string in en.json`);
  return value;
}

const untilApplyscript = it;
const untilApplyscript1085 = it;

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
      webauthnLoginVerify: vi.fn().mockResolvedValue({ csrf_token: "csrf", username: "mark" }),
      login: vi.fn().mockResolvedValue({ challenge: "pw-challenge-1" }),
    },
  };
});

describe("LoginForm — the passkey's RP ID no longer matches this page", () => {
  untilApplyscript("names WEBAUTHN_RP_ID instead of the generic failure", async () => {
    vi.mocked(startAuthentication).mockRejectedValueOnce(
      new WebAuthnError({
        message: 'The RP ID "balance.internal" is invalid for this domain',
        code: "ERROR_INVALID_RP_ID",
        cause: new DOMException(
          "The relying party ID is not a registrable domain suffix of, nor equal to the current domain.",
          "SecurityError",
        ),
      }),
    );
    render(<LoginForm />);

    await userEvent.click(screen.getByRole("button", { name: "Sign in with passkey" }));

    const sentence = await screen.findByText(message("auth.passkeyRpIdMismatch"));
    expect(sentence).toHaveTextContent(/WEBAUTHN_RP_ID/);
    expect(sentence).toHaveTextContent(/belongs to a different address/);
    expect(authApi.webauthnLoginOptions).toHaveBeenCalledTimes(1);
    expect(
      screen.queryByText("Passkey sign-in failed. Try your password."),
    ).not.toBeInTheDocument();
  });

  it("still reads the generic sentence for every other ceremony failure", async () => {
    vi.mocked(startAuthentication).mockRejectedValueOnce(
      new WebAuthnError({
        message: "The authenticator was unable to process the specified options",
        code: "ERROR_AUTHENTICATOR_GENERAL_ERROR",
        cause: new DOMException("unknown", "UnknownError"),
      }),
    );
    render(<LoginForm />);

    await userEvent.click(screen.getByRole("button", { name: "Sign in with passkey" }));

    expect(
      await screen.findByText("Passkey sign-in failed. Try your password."),
    ).toBeInTheDocument();
    expect(screen.queryByText(/WEBAUTHN_RP_ID/)).not.toBeInTheDocument();
  });
});

describe("LoginForm — a passkey confirms a password login on the code step (#1085)", () => {
  untilApplyscript1085(
    "offers Confirm with passkey beside the code, and it runs the ceremony",
    async () => {
      vi.mocked(startAuthentication).mockResolvedValueOnce({
        id: "cred-1",
        rawId: "cred-1",
        type: "public-key",
        clientExtensionResults: {},
        response: { clientDataJSON: "x", authenticatorData: "y", signature: "z" },
      });
      render(<LoginForm />);

      // Change events, not keystrokes: under the gate's load `userEvent.type` once typed the
      // password into the username field (the click that moves focus lost the race), and this
      // test is about the ceremony on the code step, not about typing.
      fireEvent.change(screen.getByLabelText(message("auth.username")), {
        target: { value: "mark" },
      });
      fireEvent.change(screen.getByLabelText(message("auth.password")), {
        target: { value: "correct horse battery" },
      });
      await userEvent.click(screen.getByRole("button", { name: message("auth.login") }));
      expect(await screen.findByText(message("auth.twoFactorTitle"))).toBeInTheDocument();

      await userEvent.click(
        screen.getByRole("button", { name: message("auth.confirmWithPasskey") }),
      );

      expect(authApi.webauthnLoginOptions).toHaveBeenCalledTimes(1);
      expect(authApi.webauthnLoginVerify).toHaveBeenCalledWith(
        "c-1",
        expect.objectContaining({ id: "cred-1" }),
      );
      expect(screen.queryByText(message("auth.passkeyFailed"))).not.toBeInTheDocument();
    },
  );
});
