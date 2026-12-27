/**
 * THE PHONE SETTINGS HUB ON THE DEMO DRAWS NO LOAD ERROR FOR A BANK SURFACE IT DOES NOT HAVE
 * (#2169, item 3).
 *
 * The demo has no bank surface (#1117): the sync router and SimpleFIN's answer 404 there. The hub
 * asked `/sync/list-sessions` all the same, read the 404 as a failed read and drew the load-error
 * card over a hub where nothing had failed. On the demo it asks neither; elsewhere a 404 there is
 * still a failed read, which the control case below holds.
 *
 * The two reads are the real hooks over a server that answers 404, as the demo's does. A read the
 * hub does not ask can still hold a failed answer: the Bank connections view asks the sessions on
 * the demo too, and the desktop accounts panel asks SimpleFIN on its route, both under the key the
 * hub reads. The hub left them out of its retry but still counted their failure, so coming back
 * drew a load error that Try again could not clear (the review of #2169).
 *
 * EVERY WAIT ALLOWS TEN SECONDS AND THE FIRST RENDER IS PAID BEFORE THE FIRST TEST, as in the
 * hidden-entry test (#2484). Under load the hub's first render took about 3 s against about 1 s
 * after it, and the control case took 1.5 to 2.5 s for its 404 to reach the hub as the load-error
 * card: past the one-second default of `findByRole`, which failed it on a loaded runner (run
 * 39406332949, 20 Oct 2026) and in three of three local runs under load. With the warm-up a render
 * of the hub still took up to 5 s and the control case up to 4.4 s under load, so the wait here is
 * ten seconds, not the five of #2484. A wait that is met returns at once, so this costs nothing on
 * a quiet box.
 */
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { configure } from "@testing-library/react";
import { renderWithI18n as render, screen, waitFor } from "@/test/render";
import { beforeAll, beforeEach, describe, expect, it, vi } from "vitest";

import { useSimpleFinStatus } from "@/hooks/use-api";

import type { BankRouteAnswer } from "@/lib/bank-route";

vi.mock("@/lib/security/app-lock", () => ({
  isAppLockSupported: () => true,
  readAppLockState: () => ({ enabled: false, credentialId: null }),
  subscribeAppLockEvents: () => () => {},
  registerAppLockPasskey: vi.fn(),
  disableAppLock: vi.fn(),
  isPasskeyAlreadyOnDevice: () => false,
}));
vi.mock("@/hooks/use-api", async (importOriginal) => {
  const stub = () => ({ data: undefined, isLoading: false, isPending: false, mutate: vi.fn() });
  const actual = (await importOriginal()) as Record<string, unknown>;
  return {
    ...Object.fromEntries(Object.keys(actual).map((name) => [name, vi.fn(stub)])),
    useSyncSessions: actual.useSyncSessions,
    useSimpleFinStatus: actual.useSimpleFinStatus,
  };
});
vi.mock("@/hooks/queries/system", async (importOriginal) => {
  const stub = () => ({ data: undefined, isLoading: false, isPending: false, mutate: vi.fn() });
  const actual = (await importOriginal()) as Record<string, unknown>;
  return Object.fromEntries(Object.keys(actual).map((name) => [name, vi.fn(stub)]));
});

const instance = { demo: true };
/** The query string the address holds: `s=banks` opens the Bank connections view. */
const nav = { query: "" };
vi.mock("@/lib/auth/context", () => ({
  useAuth: () => ({ user: null, logout: vi.fn(), status: { demo_instance: instance.demo } }),
}));
vi.mock("next/navigation", () => ({
  usePathname: () => "/settings",
  useRouter: () => ({ push: vi.fn(), replace: vi.fn(), back: vi.fn() }),
  useSearchParams: () => new URLSearchParams(nav.query),
}));

let answer: BankRouteAnswer = { route: "enable_banking", country: "NL" };
vi.mock("@/lib/bank-route", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/bank-route")>()),
  useBankRoute: () => answer,
}));

import { MobileSettings } from "./mobile-settings";

/** The paths the hub asked, each answered 404 as the demo's bank routes answer. */
let asked: string[] = [];

/** Every path answers 404, as the demo's bank routes answer; the path asked is noted. */
function answerNotFound() {
  vi.spyOn(globalThis, "fetch").mockImplementation((input: RequestInfo | URL) => {
    const raw = typeof input === "string" ? input : input instanceof URL ? input.href : input.url;
    asked.push(new URL(raw, window.location.href).pathname);
    return Promise.resolve(
      new Response(JSON.stringify({ detail: "Not found." }), {
        status: 404,
        headers: { "Content-Type": "application/json" },
      }),
    );
  });
}

configure({ asyncUtilTimeout: 10_000 });

/** How long the warm-up may take: the hub's first render measured about 3 s under load. */
const WARM_UP_MS = 60_000;

// The hub's first render, on the demo where it asks nothing, drawn once and thrown away.
beforeAll(() => {
  instance.demo = true;
  answerNotFound();
  const { unmount } = render(<MobileSettings />);
  unmount();
}, WARM_UP_MS);

beforeEach(() => {
  asked = [];
  nav.query = "";
  answerNotFound();
});

/** One query cache across the screens, as the app keeps it: the helper's rerender builds anew. */
const inOneCache = (client: QueryClient, ui: React.ReactElement) => (
  <QueryClientProvider client={client}>{ui}</QueryClientProvider>
);

const newClient = () => new QueryClient({ defaultOptions: { queries: { retry: false } } });

/**
 * THE HUB DRAWN ON EVERY READ IT ASKED, ANSWERED (#2486). A fixed 150 ms settle passed without a
 * 404 having reached the hub at all on a loaded runner, where that took up to 4.4 s, so an absence
 * after it proved nothing. This waits until no read in the cache is in flight, then draws the hub
 * again: a render reads each query's state as it stands, so the hub is drawn on every answer it
 * asked for, and its heading, found, is the anchor that it was. Only then is an absence worth
 * asserting.
 */
async function drawnOnItsAnswers(
  client: QueryClient,
  rerender: (ui: React.ReactElement) => void,
): Promise<void> {
  await waitFor(() => expect(client.isFetching()).toBe(0));
  rerender(inOneCache(client, <MobileSettings />));
  await screen.findByRole("heading", { level: 1, name: "Settings" });
}

/** Asks SimpleFIN's status as the desktop accounts panel does on that route. */
function AsksTheBridge() {
  useSimpleFinStatus();
  return null;
}

describe("the phone settings hub on the demo", () => {
  it("asks no bank sessions and draws no load error", async () => {
    instance.demo = true;
    answer = { route: "enable_banking", country: "NL" };
    const client = newClient();
    const { rerender } = render(inOneCache(client, <MobileSettings />));
    await drawnOnItsAnswers(client, rerender);
    expect(screen.queryByRole("button", { name: "Try again" })).toBeNull();
    expect(asked).not.toContain("/api/v1/sync/list-sessions");
  });

  it("asks SimpleFIN nothing either on its route", async () => {
    instance.demo = true;
    answer = { route: "simplefin", country: "US" };
    const client = newClient();
    const { rerender } = render(inOneCache(client, <MobileSettings />));
    await drawnOnItsAnswers(client, rerender);
    expect(screen.queryByRole("button", { name: "Try again" })).toBeNull();
    expect(asked).not.toContain("/api/v1/simplefin/status");
    expect(asked).not.toContain("/api/v1/sync/list-sessions");
  });

  it("draws no load error on coming back from Bank connections, which asked the sessions", async () => {
    instance.demo = true;
    answer = { route: "enable_banking", country: "NL" };
    const client = newClient();
    nav.query = "s=banks";
    const { rerender } = render(inOneCache(client, <MobileSettings />));
    await waitFor(() => expect(client.getQueryState(["sync-sessions"])?.status).toBe("error"));
    nav.query = "";
    rerender(inOneCache(client, <MobileSettings />));
    await drawnOnItsAnswers(client, rerender);
    expect(screen.queryByRole("button", { name: "Try again" })).toBeNull();
    // The row counts the demo's no connections rather than a dash for a read it does not make.
    expect(screen.getByText("0 active connections")).toBeInTheDocument();
  });

  it("draws no load error for SimpleFIN's status another screen asked on its route", async () => {
    instance.demo = true;
    answer = { route: "simplefin", country: "US" };
    const client = newClient();
    const { rerender } = render(inOneCache(client, <AsksTheBridge />));
    await waitFor(() => expect(client.getQueryState(["simplefin-status"])?.status).toBe("error"));
    rerender(inOneCache(client, <MobileSettings />));
    await drawnOnItsAnswers(client, rerender);
    expect(screen.queryByRole("button", { name: "Try again" })).toBeNull();
  });

  it("still reads a 404 there as a failed read on an installation that is not the demo", async () => {
    instance.demo = false;
    answer = { route: "enable_banking", country: "NL" };
    render(<MobileSettings />);
    // Waited for by its text, then checked by its role once: a role lookup over the hub took up to
    // 850 ms under load (measured), and inside the one-second wait it failed the test while the
    // card itself was drawn in under 260 ms (the merge queue's run 39496432875, 20 Oct 2026).
    const retry = await screen.findByText("Try again", { selector: "button" });
    expect(screen.getByRole("button", { name: "Try again" })).toBe(retry);
    expect(asked).toContain("/api/v1/sync/list-sessions");
  });
});
