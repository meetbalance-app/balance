/**
 * #1145 — an unlock the reader cancelled returns false; it is not rethrown.
 *
 * `unlockWithAppLock` tested the thrown error for `instanceof DOMException`, but simplewebauthn
 * wraps a dismissed sheet in a `WebAuthnError` with the `DOMException` in `cause`; the cancel was
 * therefore rethrown to the gate as a failure. Same helper as the login form now.
 */
import {
  WebAuthnError,
  browserSupportsWebAuthn,
  startAuthentication,
} from "@simplewebauthn/browser";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { authApi } from "@/lib/api";
import { unlockWithAppLock } from "./app-lock";

vi.mock("@simplewebauthn/browser", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@simplewebauthn/browser")>();
  return { ...actual, startAuthentication: vi.fn(), browserSupportsWebAuthn: vi.fn() };
});

vi.mock("@/lib/api", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@/lib/api")>();
  return {
    ...actual,
    authApi: {
      ...actual.authApi,
      webauthnAuthenticateOptions: vi.fn().mockResolvedValue({
        challenge_id: "c-1",
        options: { challenge: "abc", rpId: "balance.internal" },
      }),
    },
  };
});

describe("unlockWithAppLock — the reader closes the passkey sheet", () => {
  beforeEach(() => {
    window.localStorage.setItem("balance.app-lock.v1.enabled", "1");
    window.localStorage.setItem("balance.app-lock.v1.credential-id", "cred-1");
    vi.mocked(browserSupportsWebAuthn).mockReturnValue(true);
  });

  it("returns false for the passthrough NotAllowedError instead of throwing", async () => {
    vi.mocked(startAuthentication).mockRejectedValueOnce(
      new WebAuthnError({
        message: "The operation either timed out or was not allowed.",
        code: "ERROR_PASSTHROUGH_SEE_CAUSE_PROPERTY",
        cause: new DOMException("cancelled", "NotAllowedError"),
      }),
    );

    await expect(unlockWithAppLock()).resolves.toBe(false);
    expect(authApi.webauthnAuthenticateOptions).toHaveBeenCalledWith("cred-1");
  });

  it("still rethrows a failure that is not a cancellation", async () => {
    vi.mocked(startAuthentication).mockRejectedValueOnce(
      new WebAuthnError({
        message: "The authenticator was unable to process the specified options",
        code: "ERROR_AUTHENTICATOR_GENERAL_ERROR",
        cause: new DOMException("unknown", "UnknownError"),
      }),
    );

    await expect(unlockWithAppLock()).rejects.toBeInstanceOf(WebAuthnError);
  });
});
