/**
 * #1353 — adding a passkey asks for the password and a code that works once, so the registration
 * asks for its options ONCE.
 *
 * #1583 — and a registration that fails deletes nothing. It used to wipe every passkey of the
 * account (every device, no audit row) and try again, on `InvalidStateError` and on any 400 from
 * the verify. Measured against a server that counts its passkeys: after either failure the count
 * is what it was, the wipe is never called, and the error reaches the caller as it came. Deleting
 * them all is its own act, behind the same password and code.
 */
import { WebAuthnError, browserSupportsWebAuthn, startRegistration } from "@simplewebauthn/browser";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { ApiError, authApi } from "@/lib/api";
import {
  deleteAllAppLockPasskeys,
  isPasskeyAlreadyOnDevice,
  readAppLockState,
  registerAppLockPasskey,
} from "./app-lock";

vi.mock("@simplewebauthn/browser", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@simplewebauthn/browser")>();
  return { ...actual, startRegistration: vi.fn(), browserSupportsWebAuthn: vi.fn() };
});

vi.mock("@/lib/api", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@/lib/api")>();
  return {
    ...actual,
    authApi: {
      ...actual.authApi,
      webauthnRegisterOptions: vi.fn(),
      webauthnRegisterVerify: vi.fn(),
      webauthnResetCredentials: vi.fn(),
    },
  };
});

type Verified = Awaited<ReturnType<typeof authApi.webauthnRegisterVerify>>;

const STEP_UP = { currentPassword: "pw-1353", totpCode: "123456" };

/* THE SERVER'S PASSKEYS, as the two routes change them: the wipe empties the list, a verified
   registration adds one. What the #1583 tests read is this list. */
let serverPasskeys: string[];

/* What simplewebauthn throws when the browser answers `InvalidStateError`. */
function previouslyRegistered(): WebAuthnError {
  return new WebAuthnError({
    message: "The authenticator was previously registered",
    code: "ERROR_AUTHENTICATOR_PREVIOUSLY_REGISTERED",
    cause: new DOMException("known", "InvalidStateError"),
  });
}

beforeEach(() => {
  vi.clearAllMocks();
  window.localStorage.clear();
  serverPasskeys = ["cred_phone", "cred_laptop"];
  vi.mocked(browserSupportsWebAuthn).mockReturnValue(true);
  vi.mocked(authApi.webauthnRegisterOptions).mockResolvedValue({
    challenge_id: "reg-1353",
    options: { challenge: "abc", excludeCredentials: [{ id: "cred_laptop", type: "public-key" }] },
  } as unknown as Awaited<ReturnType<typeof authApi.webauthnRegisterOptions>>);
  vi.mocked(authApi.webauthnRegisterVerify).mockImplementation(async () => {
    serverPasskeys.push("cred_new");
    return { verified: true, credential_id: "cred_new" } as unknown as Verified;
  });
  vi.mocked(authApi.webauthnResetCredentials).mockImplementation(async () => {
    serverPasskeys = [];
  });
});

describe("registerAppLockPasskey — one step-up, one ceremony", () => {
  it("sends the password and the code with the options request", async () => {
    vi.mocked(startRegistration).mockResolvedValue({ id: "cred_new" } as never);
    await expect(registerAppLockPasskey("balance-user", STEP_UP)).resolves.toMatchObject({
      enabled: true,
      credentialId: "cred_new",
    });
    expect(authApi.webauthnRegisterOptions).toHaveBeenCalledWith("pw-1353", "123456");
    expect(authApi.webauthnRegisterVerify).toHaveBeenCalledWith("reg-1353", { id: "cred_new" });
    expect(serverPasskeys).toEqual(["cred_phone", "cred_laptop", "cred_new"]);
  });
});

describe("a registration that fails deletes nothing (#1583)", () => {
  it.each([
    {
      shape: "the browser's own DOMException",
      error: () => new DOMException("known", "InvalidStateError"),
    },
    { shape: "the WebAuthnError simplewebauthn wraps it in", error: previouslyRegistered },
  ])("InvalidStateError, as $shape: the server keeps its passkeys", async ({ error }) => {
    const known = error();
    vi.mocked(startRegistration).mockRejectedValue(known);

    await expect(registerAppLockPasskey("balance-user", STEP_UP)).rejects.toBe(known);

    expect(serverPasskeys).toEqual(["cred_phone", "cred_laptop"]);
    expect(authApi.webauthnResetCredentials).not.toHaveBeenCalled();
    expect(startRegistration).toHaveBeenCalledTimes(1);
    expect(isPasskeyAlreadyOnDevice(known)).toBe(true);
    expect(readAppLockState().enabled).toBe(false);
  });

  it("a 400 from the verify: the server keeps its passkeys", async () => {
    vi.mocked(startRegistration).mockResolvedValue({ id: "cred_new" } as never);
    const refused = new ApiError(400, "Passkey registration could not be verified.");
    vi.mocked(authApi.webauthnRegisterVerify).mockRejectedValue(refused);

    await expect(registerAppLockPasskey("balance-user", STEP_UP)).rejects.toBe(refused);

    expect(serverPasskeys).toEqual(["cred_phone", "cred_laptop"]);
    expect(authApi.webauthnResetCredentials).not.toHaveBeenCalled();
    expect(authApi.webauthnRegisterVerify).toHaveBeenCalledTimes(1);
    expect(isPasskeyAlreadyOnDevice(refused)).toBe(false);
  });
});

describe("isPasskeyAlreadyOnDevice", () => {
  it("is false for every other failure", () => {
    expect(isPasskeyAlreadyOnDevice(new DOMException("cancelled", "NotAllowedError"))).toBe(false);
    expect(
      isPasskeyAlreadyOnDevice(
        new WebAuthnError({
          message: "The operation either timed out or was not allowed.",
          code: "ERROR_PASSTHROUGH_SEE_CAUSE_PROPERTY",
          cause: new DOMException("cancelled", "NotAllowedError"),
        }),
      ),
    ).toBe(false);
    expect(isPasskeyAlreadyOnDevice(new Error("network"))).toBe(false);
    expect(isPasskeyAlreadyOnDevice(undefined)).toBe(false);
  });
});

describe("deleteAllAppLockPasskeys (#1583)", () => {
  it("sends the password and the code, and switches this browser's lock off", async () => {
    window.localStorage.setItem("balance.app-lock.v1.enabled", "1");
    window.localStorage.setItem("balance.app-lock.v1.credential-id", "cred_laptop");

    await expect(deleteAllAppLockPasskeys(STEP_UP)).resolves.toMatchObject({ enabled: false });

    expect(authApi.webauthnResetCredentials).toHaveBeenCalledWith("pw-1353", "123456");
    expect(serverPasskeys).toEqual([]);
    expect(readAppLockState()).toMatchObject({ enabled: false, credentialId: null });
  });
});
