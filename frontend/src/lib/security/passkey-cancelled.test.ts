/**
 * #1145 — a dismissed passkey sheet is a cancellation, however simplewebauthn wraps it.
 */
import { WebAuthnError } from "@simplewebauthn/browser";
import { describe, expect, it } from "vitest";
import { isPasskeyCancelled } from "./passkey-cancelled";

describe("isPasskeyCancelled", () => {
  it("reads the passthrough WebAuthnError simplewebauthn throws for a dismissed sheet", () => {
    const wrapped = new WebAuthnError({
      message: "The operation either timed out or was not allowed.",
      code: "ERROR_PASSTHROUGH_SEE_CAUSE_PROPERTY",
      cause: new DOMException("cancelled", "NotAllowedError"),
    });
    expect(wrapped).not.toBeInstanceOf(DOMException);
    expect(isPasskeyCancelled(wrapped)).toBe(true);
  });

  it("reads an aborted ceremony", () => {
    expect(
      isPasskeyCancelled(
        new WebAuthnError({
          message: "Authentication ceremony was sent an abort signal",
          code: "ERROR_CEREMONY_ABORTED",
          cause: new DOMException("aborted", "AbortError"),
        }),
      ),
    ).toBe(true);
  });

  it("reads the bare DOMException a browser can still throw", () => {
    expect(isPasskeyCancelled(new DOMException("cancelled", "NotAllowedError"))).toBe(true);
    expect(isPasskeyCancelled(new DOMException("aborted", "AbortError"))).toBe(true);
  });

  it("is false for every other failure", () => {
    expect(
      isPasskeyCancelled(
        new WebAuthnError({
          message: 'The RP ID "balance.internal" is invalid for this domain',
          code: "ERROR_INVALID_RP_ID",
          cause: new DOMException("wrong rp", "SecurityError"),
        }),
      ),
    ).toBe(false);
    expect(isPasskeyCancelled(new DOMException("unknown", "UnknownError"))).toBe(false);
    expect(isPasskeyCancelled(new Error("network"))).toBe(false);
    expect(isPasskeyCancelled(undefined)).toBe(false);
  });
});
