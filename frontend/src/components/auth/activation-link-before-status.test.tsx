/**
 * AN ACTIVATION LINK OPENS ON A SIGN-IN FORM (onboarding audit, ONB-6, low).
 *
 * Since #2822 the sign-in form shows before `/auth/status` answers wherever the device holds no
 * signed-in answers. An activation link (`#setup=<token>`) is a first start by construction, yet
 * until the status answers the new customer is shown a form to sign in to an account that does
 * not exist; a sign-in sent from it is refused as wrong credentials.
 */
import { screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { renderWithI18n as render } from "@/test/render";
import { setCsrfToken } from "@/lib/api";
import { AuthProvider } from "@/lib/auth/context";
import { forgetSetupToken } from "@/lib/auth/setup-token";

import { AuthGate } from "./auth-gate";

vi.mock("next/navigation", () => ({
  usePathname: () => "/",
  useRouter: () => ({ push: vi.fn() }),
}));
vi.mock("@/components/auth/setup-form", () => ({ SetupForm: () => <div data-mock="setup" /> }));
vi.mock("@/components/auth/setup-token-gate", () => ({
  SetupTokenGate: () => <div data-mock="setup-link" />,
}));
vi.mock("@/components/layout/authenticated-layout", () => ({
  AuthenticatedLayout: ({ children }: { children: React.ReactNode }) => (
    <div data-mock="app">{children}</div>
  ),
}));

const ME = { username: "reader", totp_enabled: true, csrf_token: "token" };

function json(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "content-type": "application/json" },
  });
}

/** Each `/auth/status` call waits for the test to answer it; the rest answers at once. */
let statusCalls: Array<(body: unknown) => void>;
let signedIn: boolean;

beforeEach(() => {
  statusCalls = [];
  signedIn = false;
  vi.stubGlobal(
    "fetch",
    vi.fn((url: string) => {
      if (url.endsWith("/auth/status")) {
        return new Promise<Response>((resolve) => {
          statusCalls.push((body) => resolve(json(body)));
        });
      }
      if (url.endsWith("/auth/me")) {
        return Promise.resolve(signedIn ? json(ME) : json({ detail: "no" }, 401));
      }
      if (url.endsWith("/auth/login")) return Promise.resolve(json({ challenge: "c" }));
      if (url.endsWith("/auth/login/totp")) {
        signedIn = true;
        return Promise.resolve(json(ME));
      }
      return Promise.resolve(json({}));
    }),
  );
});

afterEach(() => {
  window.localStorage.clear();
  setCsrfToken(null);
  vi.unstubAllGlobals();
});

function renderGate() {
  return render(
    <AuthProvider>
      <AuthGate>
        <p data-testid="page" />
      </AuthGate>
    </AuthProvider>,
  );
}

describe("an activation link before the status answers", () => {
  afterEach(() => {
    window.history.replaceState(null, "", "/");
    forgetSetupToken();
  });

  it("shows no sign-in form", async () => {
    window.history.replaceState(null, "", "/#setup=" + "a".repeat(40));
    renderGate();
    await waitFor(() => expect(statusCalls.length).toBe(1));
    expect(screen.queryByLabelText("Username")).not.toBeInTheDocument();
    // The loading screen instead, then the setup link's screen once the status answers.
    expect(screen.getByText("Loading Balance…")).toBeInTheDocument();
    statusCalls[0]!({
      setup_complete: false,
      authenticated: false,
      setup_token_required: true,
    });
    await waitFor(() =>
      expect(document.querySelector('[data-mock="setup-link"]')).toBeInTheDocument(),
    );
    expect(screen.queryByLabelText("Username")).not.toBeInTheDocument();
  });

  it("still shows the sign-in form at once to a start without a setup link", async () => {
    renderGate();
    await waitFor(() => expect(statusCalls.length).toBe(1));
    expect(screen.getByLabelText("Username")).toBeInTheDocument();
  });
});
