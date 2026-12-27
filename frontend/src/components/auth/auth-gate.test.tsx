import { act } from "@testing-library/react";

import { renderWithI18n as render, screen } from "@/test/render";
import { beforeEach, afterEach, describe, expect, it, vi } from "vitest";

import * as authContext from "@/lib/auth/context";

import { AuthGate } from "./auth-gate";

/**
 * THE WAIT GETS A SENTENCE — the auth gate's missing error path (#403).
 *
 * On a fresh install the first-run merchant seed can hold the SQLite writer for a minute, and
 * every session-carrying /auth/status stalls ~30s on its idle-touch UPDATE. The bootstrap
 * already retries and already recovers by itself; what it never did was SAY anything, so a
 * reader's first minute with the app was a bare spinner indistinguishable from a hang.
 *
 * The threshold is TIME, not failed attempts, and the test pins exactly that: during the stall
 * the first attempt itself hangs ~31s, so an attempt counter stays at zero for the whole
 * silence it exists to break.
 */

const nav = vi.hoisted(() => ({ pathname: "/" }));

vi.mock("next/navigation", () => ({
  usePathname: () => nav.pathname,
  useRouter: () => ({ push: vi.fn() }),
}));

vi.mock("@/lib/auth/context", () => ({
  useAuth: vi.fn(),
}));

vi.mock("@/hooks/use-api", () => ({
  useTriggerSync: vi.fn(() => ({ mutate: vi.fn() })),
}));

vi.mock("@/hooks/use-keyboard-shortcuts", () => ({ useKeyboardShortcuts: vi.fn() }));
vi.mock("@/hooks/use-is-mobile", () => ({ useIsMobile: () => false }));
vi.mock("@/components/auth/login-form", () => ({ LoginForm: () => <div data-mock="login" /> }));
vi.mock("@/components/auth/setup-form", () => ({ SetupForm: () => <div data-mock="setup" /> }));
vi.mock("@/components/auth/setup-token-gate", () => ({
  SetupTokenGate: () => <div data-mock="setup-link" />,
}));
vi.mock("@/components/auth/app-lock-gate", () => ({
  AppLockGate: ({ children }: { children: React.ReactNode }) => <>{children}</>,
}));
vi.mock("@/components/layout/header", () => ({ Header: () => <header /> }));
vi.mock("@/components/layout/bottom-nav", () => ({ BottomNav: () => <nav /> }));
vi.mock("@/components/mobile/mobile-shell", () => ({
  MobileAppShell: ({ children }: { children: React.ReactNode }) => <>{children}</>,
}));
vi.mock("@/components/command-palette/command-palette", () => ({ CommandPalette: () => null }));
vi.mock("@/components/ui/keyboard-shortcuts-overlay", () => ({
  KeyboardShortcutsOverlay: () => null,
}));

function mockAuth(over: Partial<ReturnType<typeof authContext.useAuth>>) {
  vi.mocked(authContext.useAuth).mockReturnValue({
    status: null,
    loading: true,
    refresh: vi.fn(),
    markAuthenticated: vi.fn(),
    logout: vi.fn(),
    ...over,
  } as ReturnType<typeof authContext.useAuth>);
}

describe("AuthGate — the wait gets a sentence", () => {
  beforeEach(() => {
    vi.useFakeTimers();
  });
  afterEach(() => {
    vi.useRealTimers();
    vi.clearAllMocks();
  });

  it("stays quiet through a healthy bootstrap", () => {
    mockAuth({});
    render(<AuthGate>{null}</AuthGate>);
    // The sign-in form does not wait for the status (#2822).
    expect(document.querySelector('[data-mock="login"]')).not.toBeNull();
    act(() => {
      vi.advanceTimersByTime(7_000);
    });
    expect(screen.queryByText(/taking longer than usual/i)).not.toBeInTheDocument();
  });

  it("says the server may still be starting after eight seconds", () => {
    mockAuth({});
    render(<AuthGate>{null}</AuthGate>);
    act(() => {
      vi.advanceTimersByTime(8_100);
    });
    expect(screen.getByText(/taking longer than usual/i)).toBeInTheDocument();
    // Under the sign-in form, which stays: the sentence is a state, not a control.
    expect(document.querySelector('[data-mock="login"]')).not.toBeNull();
  });

  it("drops the sentence once the status has answered", () => {
    mockAuth({});
    const { rerender } = render(<AuthGate>{null}</AuthGate>);
    act(() => {
      vi.advanceTimersByTime(8_100);
    });
    mockAuth({
      loading: false,
      status: {
        setup_complete: true,
        authenticated: false,
        username: null,
        totp_enabled: true,
        demo_instance: false,
      },
    });
    rerender(<AuthGate>{null}</AuthGate>);
    expect(screen.queryByText(/taking longer than usual/i)).not.toBeInTheDocument();
    expect(document.querySelector('[data-mock="login"]')).not.toBeNull();
  });
});

describe("AuthGate — the reset link's page", () => {
  afterEach(() => {
    nav.pathname = "/";
    vi.clearAllMocks();
  });

  it("opens signed out and before the status is in, in the sign-in shell", () => {
    nav.pathname = "/reset-password";
    mockAuth({ status: null, loading: true });
    render(
      <AuthGate>
        <div data-testid="reset-page" />
      </AuthGate>,
    );
    expect(screen.getByTestId("reset-page")).toBeInTheDocument();
    expect(document.querySelector('[data-mock="login"]')).toBeNull();
    expect(document.querySelector('[data-mock="setup"]')).toBeNull();
  });
});

describe("AuthGate — the activation link comes before the wizard (#2623)", () => {
  afterEach(() => {
    vi.clearAllMocks();
  });

  const fresh = {
    setup_complete: false,
    authenticated: false,
    username: null,
    totp_enabled: false,
    demo_instance: false,
  };

  it("shows the link's screen, not the wizard, where the token is required", () => {
    mockAuth({ loading: false, status: { ...fresh, setup_token_required: true } });
    render(<AuthGate>{null}</AuthGate>);
    expect(document.querySelector('[data-mock="setup-link"]')).not.toBeNull();
    expect(document.querySelector('[data-mock="setup"]')).toBeNull();
  });

  it("shows the wizard as before where no token is required (self-hosted)", () => {
    mockAuth({ loading: false, status: { ...fresh, setup_token_required: false } });
    render(<AuthGate>{null}</AuthGate>);
    expect(document.querySelector('[data-mock="setup"]')).not.toBeNull();
    expect(document.querySelector('[data-mock="setup-link"]')).toBeNull();
  });

  it("shows sign-in once setup is complete, never the wizard or the link's screen", () => {
    mockAuth({
      loading: false,
      status: { ...fresh, setup_complete: true, totp_enabled: true, setup_token_required: false },
    });
    render(<AuthGate>{null}</AuthGate>);
    expect(document.querySelector('[data-mock="login"]')).not.toBeNull();
    expect(document.querySelector('[data-mock="setup"]')).toBeNull();
    expect(document.querySelector('[data-mock="setup-link"]')).toBeNull();
  });
});
