/**
 * THE COMMAND PALETTE AND THE KEYBOARD SHORTCUTS ARE UNDER THE APP LOCK (#2765).
 *
 * #2755 took the app out from under the lock's overlay, but the palette and the global shortcuts
 * were mounted beside the gate, not inside it. Under the lock Ctrl+K still opened the palette,
 * which read the accounts, the categories, the goals and the assets, `s` still started a sync and
 * `g s` still navigated. A lock state that storage cannot read counts as locked (the owner, 9
 * November 2026), and that holds here too.
 *
 * The real auth gate, the real lock, the real palette, the real shortcuts and the real API client
 * run here. Only the server (`fetch`, and `authApi`'s passkey calls), the passkey sheet and the
 * page's chrome are stood in for, so every request the palette or a shortcut would make is a call
 * to `fetch` this file counts.
 */
import { act, fireEvent, screen, waitFor } from "@testing-library/react";
import { browserSupportsWebAuthn, startAuthentication } from "@simplewebauthn/browser";
import { afterEach, beforeEach, describe, expect, it, vi, type MockInstance } from "vitest";

import { authApi } from "@/lib/api";
import * as authContext from "@/lib/auth/context";
import { requestAppLockNow, setAppLockSessionUnlocked } from "@/lib/security/app-lock";
import { renderWithI18n as render } from "@/test/render";

const shell = vi.hoisted(() => ({ mobile: false, push: vi.fn() }));

vi.mock("next/navigation", () => ({
  usePathname: () => "/",
  useRouter: () => ({ push: shell.push }),
}));
vi.mock("next-themes", () => ({
  useTheme: () => ({ setTheme: vi.fn(), resolvedTheme: "light" }),
}));
vi.mock("@/lib/auth/context", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@/lib/auth/context")>();
  return { ...actual, useAuth: vi.fn() };
});
vi.mock("@/hooks/use-is-mobile", () => ({ useIsMobile: () => shell.mobile }));
vi.mock("@/components/layout/header", () => ({ Header: () => <header /> }));
vi.mock("@/components/layout/bottom-nav", () => ({ BottomNav: () => <nav /> }));
vi.mock("@/components/mobile/mobile-shell", () => ({
  MobileAppShell: ({ children }: { children: React.ReactNode }) => <>{children}</>,
}));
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
      lockApp: vi.fn().mockResolvedValue(undefined),
      webauthnAuthenticateOptions: vi.fn(),
      webauthnAuthenticateVerify: vi.fn(),
    },
  };
});

import { AuthGate } from "./auth-gate";

/** Every event a shortcut dispatches; under the lock none of them may go out. */
const KB_EVENTS = [
  "kb:openPalette",
  "kb:esc",
  "kb:prevMonth",
  "kb:nextMonth",
  "kb:newTransaction",
  "kb:toggleAccounts",
] as const;

/** The page under the gate; it reads nothing itself, so every fetch is the palette's or a key's. */
const LEDGER = "Ledger";

let fetchSpy: MockInstance<typeof fetch>;
let dispatched: string[];
const record = (event: Event) => dispatched.push(event.type);

function lockOn() {
  window.localStorage.setItem("balance.app-lock.v1.enabled", "1");
  window.localStorage.setItem("balance.app-lock.v1.credential-id", "cred-phone");
}

/** The browser refuses this origin's storage for the lock's keys, as a blocked store does. */
function storageThrows() {
  const getItem = Storage.prototype.getItem;
  vi.spyOn(Storage.prototype, "getItem").mockImplementation(function (this: Storage, key) {
    if (key.startsWith("balance.app-lock.v1.")) {
      throw new DOMException("The operation is insecure.", "SecurityError");
    }
    return getItem.call(this, key);
  });
}

function passkeyAnswers() {
  vi.mocked(authApi.webauthnAuthenticateOptions).mockResolvedValue({
    challenge_id: "c-2765",
    options: { challenge: "abc", rpId: "balance.internal" },
  });
  vi.mocked(startAuthentication).mockResolvedValue({ id: "cred-phone" } as never);
  vi.mocked(authApi.webauthnAuthenticateVerify).mockResolvedValue({
    verified: true,
    credential_id: "cred-phone",
  } as never);
}

async function renderApp() {
  vi.mocked(authContext.useAuth).mockReturnValue({
    status: { setup_complete: true, authenticated: true },
    loading: false,
    refresh: vi.fn(),
    markAuthenticated: vi.fn(),
    logout: vi.fn(),
  } as unknown as ReturnType<typeof authContext.useAuth>);
  render(
    <AuthGate>
      <p>{LEDGER}</p>
    </AuthGate>,
  );
  // The signed-in layout is a chunk of its own, loaded behind the gate: let it arrive.
  await act(async () => {
    await import("@/components/layout/authenticated-layout");
  });
}

function key(init: KeyboardEventInit) {
  fireEvent.keyDown(document.body, init);
}

/** Every global shortcut `useKeyboardShortcuts` knows, and the two events that open a dialog. */
function pressEveryShortcut() {
  key({ key: "k", ctrlKey: true });
  key({ key: "k", metaKey: true });
  key({ key: "?" });
  key({ key: "h" });
  key({ key: "/" });
  key({ key: "ArrowLeft" });
  key({ key: "ArrowRight" });
  key({ key: "n" });
  key({ key: "a" });
  key({ key: "g" });
  key({ key: "s" });
  key({ key: "s" });
  key({ key: "Escape" });
}

async function settle() {
  // Long enough for a mounted query to have started its fetch.
  await act(async () => {
    await new Promise((resolve) => setTimeout(resolve, 20));
  });
}

async function expectNothingOpensOrFetches() {
  pressEveryShortcut();
  expect(dispatched).toEqual([]);
  // What the palette sends for the shortcuts overlay, and what opens the palette itself.
  act(() => {
    window.dispatchEvent(new CustomEvent("kb:showShortcuts"));
    window.dispatchEvent(new CustomEvent("kb:openPalette"));
  });
  await settle();
  expect(screen.queryByRole("dialog")).toBeNull();
  expect(fetchSpy).not.toHaveBeenCalled();
  expect(shell.push).not.toHaveBeenCalled();
}

async function unlock() {
  fireEvent.click(await screen.findByRole("button", { name: "Unlock with passkey" }));
  await waitFor(() =>
    expect(screen.queryByRole("button", { name: "Unlock with passkey" })).toBeNull(),
  );
}

function requested(method: string, path: string): boolean {
  return fetchSpy.mock.calls.some(([input, init]) => {
    const url = typeof input === "string" ? input : input instanceof URL ? input.href : input.url;
    return (
      (init?.method ?? "GET") === method && new URL(url, window.location.href).pathname === path
    );
  });
}

/** After the unlock both work again: the palette opens and reads, and the keys do their work. */
async function expectBothWork() {
  // The unlock resolves outside act: let the effects of what it mounted run first.
  await settle();
  key({ key: "k", ctrlKey: true });
  expect(await screen.findByRole("dialog", { name: "Command palette search" })).toBeVisible();
  await waitFor(() => expect(requested("GET", "/api/v1/accounts")).toBe(true));
  key({ key: "Escape" });
  await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());

  key({ key: "?" });
  expect(await screen.findByRole("dialog", { name: "Keyboard shortcuts" })).toBeVisible();
  key({ key: "Escape" });
  await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());

  key({ key: "s" });
  await waitFor(() => expect(requested("POST", "/api/v1/sync/trigger")).toBe(true));
  key({ key: "g" });
  key({ key: "s" });
  expect(shell.push).toHaveBeenCalledWith("/settings");
}

beforeEach(() => {
  window.localStorage.clear();
  window.sessionStorage.clear();
  setAppLockSessionUnlocked(false);
  vi.clearAllMocks();
  vi.mocked(browserSupportsWebAuthn).mockReturnValue(true);
  fetchSpy = vi
    .spyOn(globalThis, "fetch")
    .mockImplementation(
      async () =>
        new Response("[]", { status: 200, headers: { "Content-Type": "application/json" } }),
    );
  dispatched = [];
  for (const type of KB_EVENTS) window.addEventListener(type, record);
});

afterEach(() => {
  for (const type of KB_EVENTS) window.removeEventListener(type, record);
  vi.restoreAllMocks();
  shell.mobile = false;
});

describe.each([
  ["desktop", false],
  ["phone", true],
])("the palette and the shortcuts under the app lock, on the %s shell (#2765)", (_, mobile) => {
  beforeEach(() => {
    shell.mobile = mobile;
  });

  it("neither opens nor fetches while locked, and both work after the unlock", async () => {
    lockOn();
    passkeyAnswers();
    await renderApp();
    expect(screen.getByRole("heading", { name: "App locked" })).toBeInTheDocument();

    await expectNothingOpensOrFetches();

    await unlock();
    expect(screen.getByText(LEDGER)).toBeVisible();
    await expectBothWork();
  });

  it("counts a lock state storage cannot read as locked, and works after the unlock", async () => {
    storageThrows();
    passkeyAnswers();
    await renderApp();
    expect(screen.getByRole("heading", { name: "App locked" })).toBeInTheDocument();

    await expectNothingOpensOrFetches();

    await unlock();
    expect(authApi.webauthnAuthenticateOptions).toHaveBeenCalledWith(null);
    await expectBothWork();
  });

  it("closes an open palette when the lock comes down, and its keys go quiet", async () => {
    lockOn();
    window.sessionStorage.setItem("balance.app-lock.v1.session-unlocked", "1");
    await renderApp();
    key({ key: "k", ctrlKey: true });
    expect(await screen.findByRole("dialog", { name: "Command palette search" })).toBeVisible();
    await waitFor(() => expect(requested("GET", "/api/v1/accounts")).toBe(true));

    act(() => requestAppLockNow());

    expect(screen.getByRole("heading", { name: "App locked" })).toBeInTheDocument();
    expect(screen.queryByRole("dialog")).toBeNull();
    await settle();
    fetchSpy.mockClear();
    dispatched = [];
    await expectNothingOpensOrFetches();
  });
});
