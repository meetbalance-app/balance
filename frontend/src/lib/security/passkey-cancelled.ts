/**
 * Did the reader dismiss the browser's passkey sheet? That is the most common way a ceremony
 * ends — wrong finger, other phone, "I'll use the password after all" — and it is not a failure.
 *
 * WHAT ARRIVES IS NOT THE `DOMException` (#1145). `startAuthentication` passes every error through
 * simplewebauthn's `identifyAuthenticationError`, which wraps a `NotAllowedError` in a
 * `WebAuthnError` (code `ERROR_PASSTHROUGH_SEE_CAUSE_PROPERTY`, the `DOMException` in `cause`) and
 * an aborted signal in one with code `ERROR_CEREMONY_ABORTED`. `WebAuthnError extends Error`, so an
 * `instanceof DOMException` test on what is thrown is false for every dismissal — the login form's
 * branch for it was dead, and a dismissed sheet read "Passkey sign-in failed". Read by shape rather
 * than by class, so a second copy of the library in a bundle cannot break it either. One test for
 * both callers: the login form and the app lock.
 */
export function isPasskeyCancelled(error: unknown): boolean {
  if (error instanceof DOMException) {
    return error.name === "NotAllowedError" || error.name === "AbortError";
  }
  if (typeof error === "object" && error !== null && "code" in error) {
    const { code, cause } = error as { code?: unknown; cause?: unknown };
    return code === "ERROR_CEREMONY_ABORTED" || isPasskeyCancelled(cause);
  }
  return false;
}
