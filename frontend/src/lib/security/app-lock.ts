"use client";

import {
  browserSupportsWebAuthn,
  startAuthentication,
  startRegistration,
} from "@simplewebauthn/browser";

import { ApiError, authApi } from "@/lib/api";
import { isPasskeyCancelled } from "@/lib/security/passkey-cancelled";
import type { WebAuthnCeremonyOptionsResponse } from "@/lib/types";

export interface AppLockState {
  enabled: boolean;
  credentialId: string | null;
  userId: string | null;
  /** Storage threw on the read (#2755): whether the lock is on is unknown, and the gate locks. */
  unreadable?: true;
}

export interface AppLockEvent {
  type: "updated" | "lock-now";
  state: AppLockState;
}

const STORAGE_PREFIX = "balance.app-lock.v1";
const STORAGE_ENABLED_KEY = `${STORAGE_PREFIX}.enabled`;
const STORAGE_CREDENTIAL_ID_KEY = `${STORAGE_PREFIX}.credential-id`;
const STORAGE_USER_ID_KEY = `${STORAGE_PREFIX}.user-id`;
const STORAGE_SESSION_UNLOCKED_KEY = `${STORAGE_PREFIX}.session-unlocked`;
const EVENT_NAME = "balance:app-lock";

const DEFAULT_STATE: AppLockState = {
  enabled: false,
  credentialId: null,
  userId: null,
};

type RegistrationOptionsJSON = Parameters<typeof startRegistration>[0]["optionsJSON"];
type AuthenticationOptionsJSON = Parameters<typeof startAuthentication>[0]["optionsJSON"];

function writeState(state: AppLockState): void {
  if (typeof window === "undefined") {
    return;
  }
  try {
    if (state.enabled) {
      window.localStorage.setItem(STORAGE_ENABLED_KEY, "1");
    } else {
      window.localStorage.removeItem(STORAGE_ENABLED_KEY);
    }

    if (state.credentialId) {
      window.localStorage.setItem(STORAGE_CREDENTIAL_ID_KEY, state.credentialId);
    } else {
      window.localStorage.removeItem(STORAGE_CREDENTIAL_ID_KEY);
    }

    if (state.userId) {
      window.localStorage.setItem(STORAGE_USER_ID_KEY, state.userId);
    } else {
      window.localStorage.removeItem(STORAGE_USER_ID_KEY);
    }
  } catch {
    // Ignore local storage write failures (private mode, quota limits).
  }
}

function emitEvent(event: AppLockEvent): void {
  if (typeof window === "undefined") {
    return;
  }
  window.dispatchEvent(new CustomEvent<AppLockEvent>(EVENT_NAME, { detail: event }));
}

/* This tab's unlock, kept in memory too (#2755): where storage throws, the lock fails closed, and
   without a copy here a password sign-in could never record its unlock, so the lock came back. */
let unlockedInMemory = false;

/* THE SERVER SAID THIS SESSION IS LOCKED (#2270): a 423 with `X-App-Locked`. The lock is then on
   whatever this browser's storage says, as for an unreadable state: the unlock asks for any of the
   account's passkeys, and an account without one is offered signing out. An unlock, or a sign-in
   that records its own, ends it. */
let lockedByServer = false;

export function isAppLockedByServer(): boolean {
  return lockedByServer;
}

export function markAppLockedByServer(): void {
  lockedByServer = true;
}

function writeSessionUnlocked(unlocked: boolean): void {
  if (typeof window === "undefined") {
    return;
  }
  unlockedInMemory = unlocked;
  if (unlocked) {
    lockedByServer = false;
  }
  try {
    if (unlocked) {
      window.sessionStorage.setItem(STORAGE_SESSION_UNLOCKED_KEY, "1");
    } else {
      window.sessionStorage.removeItem(STORAGE_SESSION_UNLOCKED_KEY);
    }
  } catch {
    // Ignore session storage write failures.
  }
}

export function isAppLockSessionUnlocked(): boolean {
  if (typeof window === "undefined") {
    return false;
  }
  try {
    return window.sessionStorage.getItem(STORAGE_SESSION_UNLOCKED_KEY) === "1";
  } catch {
    return unlockedInMemory;
  }
}

export function setAppLockSessionUnlocked(unlocked: boolean): void {
  writeSessionUnlocked(unlocked);
}

function isCeremonyCancelled(error: unknown): boolean {
  // One test for both callers (#1145): simplewebauthn wraps a dismissed sheet in a WebAuthnError
  // with the DOMException in `cause`, so the `instanceof DOMException` branch that stood here
  // never saw one — an unlock the reader cancelled was rethrown instead of returning false.
  return isPasskeyCancelled(error);
}

export function isAppLockSupported(): boolean {
  if (typeof window === "undefined") {
    return false;
  }

  return browserSupportsWebAuthn();
}

export function readAppLockState(): AppLockState {
  if (typeof window === "undefined") {
    return DEFAULT_STATE;
  }
  try {
    const enabled = window.localStorage.getItem(STORAGE_ENABLED_KEY) === "1";
    const credentialId = window.localStorage.getItem(STORAGE_CREDENTIAL_ID_KEY);
    const userId = window.localStorage.getItem(STORAGE_USER_ID_KEY);
    return {
      enabled,
      credentialId,
      userId,
    };
  } catch {
    // Not "off" (#2755): a read that throws says nothing about whether the lock is on.
    return { ...DEFAULT_STATE, unreadable: true };
  }
}

export function subscribeAppLockEvents(handler: (event: AppLockEvent) => void): () => void {
  if (typeof window === "undefined") {
    return () => {
      // no-op outside the browser
    };
  }

  const listener = (rawEvent: Event) => {
    const detail = (rawEvent as CustomEvent<AppLockEvent>).detail;
    if (!detail || (detail.type !== "updated" && detail.type !== "lock-now")) {
      return;
    }
    handler(detail);
  };

  window.addEventListener(EVENT_NAME, listener as EventListener);
  return () => {
    window.removeEventListener(EVENT_NAME, listener as EventListener);
  };
}

/** What adding a passkey asks for first (#1353): the account's password and its current code. */
export interface PasskeyStepUp {
  currentPassword: string;
  totpCode: string;
}

/**
 * Does the authenticator already hold one of this account's passkeys (#1583)? The browser refuses a
 * registration with `InvalidStateError` when it holds a credential the options told it to avoid:
 * after the lock was switched off and on again on the same device, or where a synced passkey
 * arrived from another one. simplewebauthn wraps it (code
 * `ERROR_AUTHENTICATOR_PREVIOUSLY_REGISTERED`, the `DOMException` in `cause`), so it is read by
 * shape, as `isPasskeyCancelled` reads a dismissed sheet (#1145).
 */
export function isPasskeyAlreadyOnDevice(error: unknown): boolean {
  if (error instanceof DOMException) {
    return error.name === "InvalidStateError";
  }
  if (typeof error === "object" && error !== null && "code" in error) {
    const { code, cause } = error as { code?: unknown; cause?: unknown };
    return code === "ERROR_AUTHENTICATOR_PREVIOUSLY_REGISTERED" || isPasskeyAlreadyOnDevice(cause);
  }
  return false;
}

export async function registerAppLockPasskey(
  username: string,
  stepUp: PasskeyStepUp,
): Promise<AppLockState> {
  void username;
  if (!isAppLockSupported()) {
    throw new Error("WebAuthn is not supported on this device.");
  }

  /* ONE CEREMONY, AND A FAILURE DELETES NOTHING (#1583). A refusal used to wipe every passkey of
     the account — on every device, through a route that wrote no audit row — and try once more: on
     `InvalidStateError`, which a device already holding one of the account's passkeys always
     answers, and on any 400 from the verify, which no wipe repairs. The error now reaches the
     caller as it came, and the caller says what happened (`isPasskeyAlreadyOnDevice`). The options
     are still asked for once: they sit behind the password and a code that works once (#1353). */
  const ceremony = await authApi.webauthnRegisterOptions(stepUp.currentPassword, stepUp.totpCode);
  const credential = await startRegistration({
    optionsJSON: ceremony.options as unknown as RegistrationOptionsJSON,
  });
  const verified = await authApi.webauthnRegisterVerify(
    ceremony.challenge_id,
    credential as unknown as Record<string, unknown>,
  );

  if (!credential.id || !verified.verified || !verified.credential_id) {
    throw new Error("Passkey registration was canceled.");
  }

  const nextState: AppLockState = {
    enabled: true,
    credentialId: verified.credential_id,
    userId: null,
  };

  writeState(nextState);
  writeSessionUnlocked(false);
  emitEvent({ type: "updated", state: nextState });
  return nextState;
}

/**
 * Every passkey of the account, on every device — only as the reader's explicit choice, behind the
 * password and a code (#1583). This browser's lock goes with them: nothing could open it any more.
 */
export async function deleteAllAppLockPasskeys(stepUp: PasskeyStepUp): Promise<AppLockState> {
  await authApi.webauthnResetCredentials(stepUp.currentPassword, stepUp.totpCode);
  return disableAppLock();
}

/**
 * The server holds no passkey the lock could ask for (#1615): the account's last one was deleted,
 * perhaps from another device. The lock stays on; only signing out gets past it.
 */
export class AppLockNoPasskeyError extends Error {
  constructor() {
    super("No passkey can unlock the app.");
    this.name = "AppLockNoPasskeyError";
  }
}

export async function unlockWithAppLock(): Promise<boolean> {
  if (!isAppLockSupported()) {
    return true;
  }

  const state = readAppLockState();
  if (!state.unreadable && !lockedByServer && (!state.enabled || !state.credentialId)) {
    return true;
  }
  /* AN UNREADABLE STATE IS NOT AN OPEN DOOR (#2755). With no credential to hint, the options name
     every passkey of the account, so any of them unlocks and an account without one gets the 400
     that leaves only signing out. */

  /* A FAILED UNLOCK NEVER LOWERS THE LOCK (#1615). A 400 from either call below used to run
     `disableAppLock()`, so deleting the account's last passkey from the laptop — what you do when
     the phone is lost — let the phone's next tap on "Unlock" switch its own lock off and show the
     ledger over a session that was still alive. The options' 400 is the server saying it has no
     passkey left to ask for, and the gate is told so; a refused assertion is an ordinary failure
     and is rethrown like any other. Only a person switches the lock off (`disableAppLock`). */
  let ceremony: WebAuthnCeremonyOptionsResponse;
  try {
    ceremony = await authApi.webauthnAuthenticateOptions(state.credentialId);
  } catch (error) {
    if (error instanceof ApiError && error.status === 400) {
      throw new AppLockNoPasskeyError();
    }
    throw error;
  }

  try {
    const assertion = await startAuthentication({
      optionsJSON: ceremony.options as unknown as AuthenticationOptionsJSON,
      useBrowserAutofill: false,
    });

    const verification = await authApi.webauthnAuthenticateVerify(
      ceremony.challenge_id,
      assertion as unknown as Record<string, unknown>,
    );

    if (
      !state.unreadable &&
      state.enabled &&
      verification.verified &&
      verification.credential_id &&
      verification.credential_id !== state.credentialId
    ) {
      const nextState: AppLockState = {
        enabled: true,
        credentialId: verification.credential_id,
        userId: null,
      };
      writeState(nextState);
      emitEvent({ type: "updated", state: nextState });
    }

    const ok = Boolean(verification.verified && assertion.id);
    if (ok) {
      writeSessionUnlocked(true);
    }
    return ok;
  } catch (error) {
    if (isCeremonyCancelled(error)) {
      return false;
    }
    throw error;
  }
}

export function disableAppLock(): AppLockState {
  const nextState: AppLockState = {
    enabled: false,
    credentialId: null,
    userId: null,
  };
  writeState(nextState);
  writeSessionUnlocked(false);
  emitEvent({ type: "updated", state: nextState });
  return nextState;
}

export function requestAppLockNow(): void {
  writeSessionUnlocked(false);
  const state = readAppLockState();
  emitEvent({ type: "lock-now", state });
}
