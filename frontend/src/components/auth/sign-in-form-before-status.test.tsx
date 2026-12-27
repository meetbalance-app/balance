/**
 * The sign-in form does not wait for the auth status (#2822).
 *
 * Right after the app wakes, `GET /api/v1/auth/status` was what held the form back: the gate showed
 * its loading screen until the answer came. The form now shows at once, and the answer changes the
 * screen only when it says something else: setup is not complete, or a session is already valid.
 * Both orders of arrival are pinned here: the answer before the reader signs in, and a sign-in that
 * finishes before an answer read without its session. A device that holds a signed-in session's
 * answers still waits, so the first "signed out" empties them before the form appears (#1763).
 * The follow-ups (#2824): a read out at a sign-out does not bring the dead session back, a demo
 * visitor who submits before the answer takes the demo route, and the server-rendered first load
 * hydrates into the form. And two more orders (#3006): a read that answers between an unconfirmed
 * sign-out and the next sign-in leaves that sign-in to read again, and a sign-in made while a
 * sign-out's own read is out keeps the new session's data.
 */
import { render as rtlRender, act, fireEvent, screen, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider, useQueryClient } from "@tanstack/react-query";
import { renderToString } from "react-dom/server";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { renderWithI18n as render } from "@/test/render";
import { setCsrfToken } from "@/lib/api";
import { AuthProvider, useAuth } from "@/lib/auth/context";
import { I18nProvider } from "@/lib/i18n/context";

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

const SIGNED_OUT = {
  setup_complete: true,
  authenticated: false,
  username: null,
  totp_enabled: true,
  demo_instance: false,
};
const SIGNED_IN = { ...SIGNED_OUT, authenticated: true, username: "reader" };
const NOT_SET_UP = { ...SIGNED_OUT, setup_complete: false };
const DEMO = { ...SIGNED_OUT, demo_instance: true };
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
/** `/auth/me` fails with a 500 while set (#3000). */
let meFails: boolean;
/** A path ending set here waits for the test to answer each call to it (#3000). */
let held: Record<string, Array<(res: Response) => void>>;

beforeEach(() => {
  statusCalls = [];
  signedIn = false;
  meFails = false;
  held = {};
  vi.stubGlobal(
    "fetch",
    vi.fn((url: string) => {
      const hold = Object.entries(held).find(([path]) => url.endsWith(path))?.[1];
      if (hold) return new Promise<Response>((resolve) => hold.push(resolve));
      if (url.endsWith("/auth/status")) {
        return new Promise<Response>((resolve) => {
          statusCalls.push((body) => resolve(json(body)));
        });
      }
      if (url.endsWith("/auth/me")) {
        if (meFails) return Promise.resolve(json({ detail: "down" }, 500));
        return Promise.resolve(signedIn ? json(ME) : json({ detail: "no" }, 401));
      }
      if (url.endsWith("/auth/login")) return Promise.resolve(json({ challenge: "c" }));
      if (url.endsWith("/auth/login/totp") || url.endsWith("/auth/demo-login")) {
        signedIn = true;
        return Promise.resolve(json(ME));
      }
      if (url.endsWith("/auth/logout")) {
        signedIn = false;
        return Promise.resolve(new Response(null, { status: 204 }));
      }
      return Promise.resolve(json({}));
    }),
  );
});

afterEach(() => {
  vi.restoreAllMocks();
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

async function answerStatus(body: unknown) {
  await waitFor(() => expect(statusCalls.length).toBeGreaterThan(0));
  await act(async () => {
    statusCalls.shift()!(body);
  });
}

/** The gate around a page that can re-read the status and sign out. */
function renderGateWithPage() {
  function Page() {
    const { refresh, logout } = useAuth();
    return (
      <div data-testid="page">
        <button aria-label="re-read" onClick={() => void refresh()} />
        <button aria-label="sign out" onClick={() => void logout()} />
      </div>
    );
  }
  return render(
    <AuthProvider>
      <AuthGate>
        <Page />
      </AuthGate>
    </AuthProvider>,
  );
}

async function signInThroughForm() {
  fireEvent.change(await screen.findByLabelText("Username"), { target: { value: "reader" } });
  fireEvent.change(screen.getByLabelText("Password"), { target: { value: "a long password" } });
  fireEvent.click(screen.getByRole("button", { name: "Sign in" }));
  fireEvent.change(await screen.findByLabelText("Verification code"), {
    target: { value: "123456" },
  });
  fireEvent.click(screen.getByRole("button", { name: "Verify" }));
  expect(await screen.findByTestId("page")).toBeInTheDocument();
}

/** A sign-out the server does not confirm (#2016): the session may still be valid. */
async function signOutUnconfirmed() {
  held["/auth/logout"] = [];
  fireEvent.click(screen.getByRole("button", { name: "sign out" }));
  await waitFor(() => expect(held["/auth/logout"]).toHaveLength(1));
  return async () => {
    await act(async () => {
      held["/auth/logout"]!.shift()!(json({ detail: "down" }, 503));
    });
    delete held["/auth/logout"];
    expect(await screen.findByLabelText("Username")).toBeInTheDocument();
  };
}

describe("the sign-in form before the auth status answers (#2822)", () => {
  it("is there and usable while the status has not answered", async () => {
    renderGate();
    await waitFor(() => expect(statusCalls.length).toBe(1));

    const username = screen.getByLabelText("Username");
    fireEvent.change(username, { target: { value: "reader" } });
    expect(username).toHaveValue("reader");
    expect(screen.getByLabelText("Password")).toBeEnabled();
    expect(screen.queryByText(/loading balance/i)).not.toBeInTheDocument();
  });

  it("keeps what the reader typed when the answer says signed out", async () => {
    renderGate();
    fireEvent.change(screen.getByLabelText("Username"), { target: { value: "reader" } });

    await answerStatus(SIGNED_OUT);

    expect(screen.getByLabelText("Username")).toHaveValue("reader");
    expect(screen.queryByTestId("page")).not.toBeInTheDocument();
  });

  it("turns into the setup screen when the answer says setup is not complete", async () => {
    const { container } = renderGate();
    expect(screen.getByLabelText("Username")).toBeInTheDocument();

    await answerStatus(NOT_SET_UP);

    expect(container.querySelector('[data-mock="setup"]')).not.toBeNull();
    expect(screen.queryByLabelText("Username")).not.toBeInTheDocument();
  });

  it("opens the app when the answer says a session is already valid", async () => {
    signedIn = true;
    renderGate();
    expect(screen.getByLabelText("Username")).toBeInTheDocument();

    await answerStatus(SIGNED_IN);

    expect(await screen.findByTestId("page")).toBeInTheDocument();
    expect(screen.queryByLabelText("Username")).not.toBeInTheDocument();
  });

  it("still waits where the device holds a signed-in session's answers (#1763)", async () => {
    // Their first "signed out" empties them before the sign-in screen appears; a sign-in before
    // that answer would open the app on them.
    window.localStorage.setItem(
      "balance-rq-cache",
      JSON.stringify({ clientState: { queries: [{ queryKey: ["dashboard"] }] } }),
    );
    renderGate();
    await waitFor(() => expect(statusCalls.length).toBe(1));
    expect(screen.getByText(/loading balance/i)).toBeInTheDocument();
    expect(screen.queryByLabelText("Username")).not.toBeInTheDocument();

    await answerStatus(SIGNED_OUT);

    expect(await screen.findByLabelText("Username")).toBeInTheDocument();
  });

  it("stays signed in when the sign-in finishes before an answer read without its session", async () => {
    renderGate();
    await waitFor(() => expect(statusCalls.length).toBe(1));

    fireEvent.change(screen.getByLabelText("Username"), { target: { value: "reader" } });
    fireEvent.change(screen.getByLabelText("Password"), { target: { value: "a long password" } });
    fireEvent.click(screen.getByRole("button", { name: "Sign in" }));
    fireEvent.change(await screen.findByLabelText("Verification code"), {
      target: { value: "123456" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Verify" }));
    expect(await screen.findByTestId("page")).toBeInTheDocument();

    // The first status call left before the session existed: its "signed out" is old news.
    await answerStatus(SIGNED_OUT);
    expect(screen.getByTestId("page")).toBeInTheDocument();
    expect(screen.queryByLabelText("Username")).not.toBeInTheDocument();

    // A fresh read follows, with the session, and the app stays.
    await answerStatus(SIGNED_IN);
    expect(screen.getByTestId("page")).toBeInTheDocument();
  });

  it("does not bring a dead session back with a read that was out at the sign-out (#2824)", async () => {
    signedIn = true;
    function Page() {
      const { refresh, logout } = useAuth();
      return (
        <div data-testid="page">
          <button aria-label="re-read" onClick={() => void refresh()} />
          <button aria-label="sign out" onClick={() => void logout()} />
        </div>
      );
    }
    render(
      <AuthProvider>
        <AuthGate>
          <Page />
        </AuthGate>
      </AuthProvider>,
    );
    await answerStatus(SIGNED_IN);
    expect(await screen.findByTestId("page")).toBeInTheDocument();

    // A re-read leaves while the session is alive; the sign-out ends it before that read answers.
    fireEvent.click(screen.getByRole("button", { name: "re-read" }));
    await waitFor(() => expect(statusCalls.length).toBe(1));
    fireEvent.click(screen.getByRole("button", { name: "sign out" }));
    expect(await screen.findByLabelText("Username")).toBeInTheDocument();
    await waitFor(() => expect(statusCalls.length).toBe(2));

    // The re-read's "signed in" predates the sign-out: it is old news, and the form stays.
    await answerStatus(SIGNED_IN);
    expect(screen.queryByTestId("page")).not.toBeInTheDocument();
    expect(screen.getByLabelText("Username")).toBeInTheDocument();

    // The sign-out's own read answers signed out, and nothing reads again after it.
    await answerStatus(SIGNED_OUT);
    expect(screen.queryByTestId("page")).not.toBeInTheDocument();
    expect(statusCalls.length).toBe(0);
  });

  it("schedules no re-read from a read out at an unconfirmed sign-out whose me() fails (#3000)", async () => {
    signedIn = true;
    renderGateWithPage();
    await answerStatus(SIGNED_IN);
    expect(await screen.findByTestId("page")).toBeInTheDocument();

    // A re-read leaves whose me() fails; the sign-out starts while it is out.
    meFails = true;
    fireEvent.click(screen.getByRole("button", { name: "re-read" }));
    await waitFor(() => expect(statusCalls.length).toBe(1));
    const answerSignOut = await signOutUnconfirmed();

    // The read lands while the sign-out waits on the server: signed in, and no token read.
    await answerStatus(SIGNED_IN);
    await answerSignOut();

    // Past the first retry's 400 ms, nothing has read the still-live session again.
    await act(async () => {
      await new Promise((resolve) => setTimeout(resolve, 700));
    });
    expect(statusCalls.length).toBe(0);
    expect(screen.queryByTestId("page")).not.toBeInTheDocument();
    expect(screen.getByLabelText("Username")).toBeInTheDocument();
  });

  it("reads again when a sign-out and a sign-in both happen while one read is out (#3000)", async () => {
    renderGateWithPage();
    await waitFor(() => expect(statusCalls.length).toBe(1));

    // Signed in, out (unconfirmed, so no read of its own) and in again, all before the first answer.
    await signInThroughForm();
    const answerSignOut = await signOutUnconfirmed();
    await answerSignOut();
    await signInThroughForm();

    // The first read's "signed out" is old news; the latest is a sign-in, so a fresh read follows
    // rather than leaving the status at what the sign-in assumed.
    await answerStatus(SIGNED_OUT);
    expect(screen.getByTestId("page")).toBeInTheDocument();
    await waitFor(() => expect(statusCalls.length).toBe(1));
    await answerStatus(SIGNED_IN);
    expect(screen.getByTestId("page")).toBeInTheDocument();
  });

  it("takes a demo visitor who submitted before the answer on into the demo (#2824)", async () => {
    renderGate();
    await waitFor(() => expect(statusCalls.length).toBe(1));

    // The submit does not wait for the status: the password route answers with the code step.
    fireEvent.change(screen.getByLabelText("Username"), { target: { value: "demo" } });
    fireEvent.change(screen.getByLabelText("Password"), { target: { value: "balance" } });
    fireEvent.click(screen.getByRole("button", { name: "Sign in" }));
    expect(await screen.findByLabelText("Verification code")).toBeInTheDocument();

    // The answer says demo: the visitor does not stay on a step the demo account cannot pass, and
    // the form is busy while the demo sign-in runs (#3000).
    held["/auth/demo-login"] = [];
    await answerStatus(DEMO);
    await waitFor(() => expect(held["/auth/demo-login"]).toHaveLength(1));
    expect(screen.getByRole("button", { name: "Finishing…" })).toBeDisabled();
    await act(async () => {
      held["/auth/demo-login"]!.shift()!(json(ME));
    });
    expect(await screen.findByTestId("page")).toBeInTheDocument();
    expect(screen.queryByLabelText("Verification code")).not.toBeInTheDocument();
    const asked = vi.mocked(fetch).mock.calls.map(([url]) => String(url));
    expect(asked.filter((url) => url.endsWith("/auth/demo-login"))).toHaveLength(1);
  });

  it("reads again on a sign-in after a read an unconfirmed sign-out dropped (#3006)", async () => {
    // What the server says that `markAuthenticated` cannot know: a hosted tenant, its reset link.
    const SERVER = { ...SIGNED_OUT, hosted: true, forgot_password_url: "https://reset.example" };
    let signOut: Promise<void> | undefined;
    function StatusProbe() {
      return <output data-testid="status">{JSON.stringify(useAuth().status)}</output>;
    }
    function Page() {
      const { logout } = useAuth();
      return (
        <div data-testid="page">
          <button aria-label="sign out" onClick={() => (signOut = logout())} />
        </div>
      );
    }
    render(
      <AuthProvider>
        <StatusProbe />
        <AuthGate>
          <Page />
        </AuthGate>
      </AuthProvider>,
    );
    await waitFor(() => expect(statusCalls.length).toBe(1));

    // A sign-in before the first read answers, then a sign-out the server does not confirm.
    await signInThroughForm();
    await (
      await signOutUnconfirmed()
    )();
    await act(async () => {
      await signOut;
    });

    // The first read answers between that sign-out and the next sign-in: it is old news, dropped.
    await answerStatus(SERVER);
    expect(statusCalls.length).toBe(0);
    expect(screen.getByTestId("status")).not.toHaveTextContent("reset.example");

    // The next sign-in holds only the fields it assumed, so it reads the status again.
    await signInThroughForm();
    await answerStatus({ ...SERVER, authenticated: true, username: "reader" });
    expect(screen.getByTestId("status")).toHaveTextContent('"hosted":true');
    expect(screen.getByTestId("status")).toHaveTextContent("https://reset.example");
    expect(screen.getByTestId("page")).toBeInTheDocument();
    expect(statusCalls.length).toBe(0);
  });

  it("keeps the new session's data when a sign-in comes while logout()'s read is out (#3006)", async () => {
    signedIn = true;
    let client: QueryClient | undefined;
    let signOut: Promise<void> | undefined;
    function ClientProbe() {
      client = useQueryClient();
      return null;
    }
    function Page() {
      const { logout } = useAuth();
      return (
        <div data-testid="page">
          <button aria-label="sign out" onClick={() => (signOut = logout())} />
        </div>
      );
    }
    render(
      <AuthProvider>
        <ClientProbe />
        <AuthGate>
          <Page />
        </AuthGate>
      </AuthProvider>,
    );
    await answerStatus(SIGNED_IN);
    expect(await screen.findByTestId("page")).toBeInTheDocument();
    client!.setQueryData(["dashboard"], { owner: "previous session" });

    // A confirmed sign-out: the previous session's data goes, and `logout()` reads the status.
    fireEvent.click(screen.getByRole("button", { name: "sign out" }));
    await waitFor(() => expect(statusCalls.length).toBe(1));
    await waitFor(() => expect(client!.getQueryData(["dashboard"])).toBeUndefined());

    // The reader signs in again before that read answers, and the new session caches its data.
    await signInThroughForm();
    client!.setQueryData(["dashboard"], { owner: "new session" });

    // The sign-out's read answers; `logout()` finishes, and leaves the new session's data alone.
    await answerStatus(SIGNED_OUT);
    await act(async () => {
      await signOut;
    });
    expect(client!.getQueryData(["dashboard"])).toEqual({ owner: "new session" });
    expect(screen.getByTestId("page")).toBeInTheDocument();
    // The dropped read's place is taken by a fresh one (#2822), which finds the session.
    expect(statusCalls.length).toBe(1);
    await answerStatus(SIGNED_IN);
    expect(screen.getByTestId("page")).toBeInTheDocument();
    expect(client!.getQueryData(["dashboard"])).toEqual({ owner: "new session" });
  });
});

describe("the server-rendered first load as it hydrates (#2824)", () => {
  function Providers({ children }: { children: React.ReactNode }) {
    return (
      <QueryClientProvider client={new QueryClient()}>
        <I18nProvider>{children}</I18nProvider>
      </QueryClientProvider>
    );
  }
  const tree = (
    <AuthProvider>
      <AuthGate>
        <p data-testid="page" />
      </AuthGate>
    </AuthProvider>
  );

  /** Renders the gate as the server does, then hydrates that HTML in place. */
  function hydrateServerRender() {
    const container = document.createElement("div");
    container.innerHTML = renderToString(<Providers>{tree}</Providers>);
    document.body.appendChild(container);
    const serverHtml = container.innerHTML;
    rtlRender(tree, { container, hydrate: true, wrapper: Providers });
    return serverHtml;
  }

  it("is the loading screen on the server and the form once hydrated, with no mismatch", async () => {
    const errors = vi.spyOn(console, "error");
    const serverHtml = hydrateServerRender();

    // The server cannot see the device, so it renders the wait; the client knows it holds no
    // signed-in answers and shows the form while the status is still out.
    expect(serverHtml).toMatch(/loading balance/i);
    expect(serverHtml).not.toContain('type="password"');
    expect(await screen.findByLabelText("Username")).toBeInTheDocument();
    expect(statusCalls.length).toBe(1);
    expect(document.querySelector("[data-auth-shell]")).toHaveAttribute(
      "data-auth-status",
      "pending",
    );
    expect(errors.mock.calls.flat().join(" ")).not.toMatch(/hydrat|did not match/i);

    await answerStatus(SIGNED_OUT);
    expect(document.querySelector("[data-auth-shell]")).toHaveAttribute(
      "data-auth-status",
      "answered",
    );
  });

  it("stays on the loading screen where the device holds a signed-in session's answers", async () => {
    window.localStorage.setItem(
      "balance-rq-cache",
      JSON.stringify({ clientState: { queries: [{ queryKey: ["dashboard"] }] } }),
    );
    const errors = vi.spyOn(console, "error");
    hydrateServerRender();
    await waitFor(() => expect(statusCalls.length).toBe(1));

    expect(screen.getByText(/loading balance/i)).toBeInTheDocument();
    expect(screen.queryByLabelText("Username")).not.toBeInTheDocument();
    expect(errors.mock.calls.flat().join(" ")).not.toMatch(/hydrat|did not match/i);

    await answerStatus(SIGNED_OUT);
    expect(await screen.findByLabelText("Username")).toBeInTheDocument();
  });
});
