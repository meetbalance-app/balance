/**
 * The first load's reads travel as one request, and nothing is lost when they cannot (#2696).
 *
 * Each read still resolves with what its own route answers: the bundle only carries the answers.
 * A bundle that fails, a part that is not a 200, every read after the first screen is in and every
 * read off the first screen's list go out on their own, as before.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { abortPendingReads, api } from "./api";
import { ReadDeadlineError } from "./read-deadline";
import {
  armFirstScreenForTest,
  BOARD_PATHS,
  firstScreenRendered,
  firstScreenSettled,
  FIRST_SCREEN_PATHS,
  stopFirstScreen,
} from "./first-screen";

type Answer = { status: number; body: unknown };

/** A fetch that answers the bundle with `bundle(parts)` and every other read with `alone(path)`. */
function stubFetch(bundle: (parts: string[]) => Answer, alone: (path: string) => Answer) {
  const seen: string[] = [];
  const fetchStub = vi.fn(async (input: string) => {
    const url = new URL(input, window.location.href);
    seen.push(url.pathname + url.search);
    const answer =
      url.pathname === "/api/v1/first-screen"
        ? bundle(url.searchParams.getAll("part"))
        : alone(url.pathname + url.search);
    return new Response(JSON.stringify(answer.body), {
      status: answer.status,
      headers: { "Content-Type": "application/json" },
    });
  });
  vi.stubGlobal("fetch", fetchStub);
  return seen;
}

const ALERTS = [{ id: "a1", amount: "12.34" }];
const ACCOUNTS = [{ id: "acc-1", balance: "100.00" }];

function answersOf(path: string): unknown {
  if (path.startsWith("/api/v1/dashboard/alerts")) return ALERTS;
  if (path.startsWith("/api/v1/accounts")) return ACCOUNTS;
  return { path };
}

beforeEach(() => armFirstScreenForTest());
afterEach(() => {
  stopFirstScreen();
  vi.unstubAllGlobals();
});

describe("the first load of /", () => {
  it("sends the reads of one task as one request, each answered with its own part", async () => {
    const seen = stubFetch(
      (parts) => ({
        status: 200,
        body: { parts: parts.map((p) => ({ status: 200, body: answersOf(p) })) },
      }),
      () => ({ status: 500, body: null }),
    );
    expect(firstScreenSettled()).toBe(false);
    const reads = Promise.all([api.dashboard.alerts(), api.accounts.list()]);
    firstScreenRendered(); // the dashboard's effect, after its cards have started their reads
    const [alerts, accounts] = await reads;
    expect(alerts).toEqual(ALERTS);
    expect(accounts).toEqual(ACCOUNTS);
    expect(seen).toEqual([
      "/api/v1/first-screen?part=%2Fapi%2Fv1%2Fdashboard%2Falerts&part=%2Fapi%2Fv1%2Faccounts",
    ]);
    await vi.waitFor(() => expect(firstScreenSettled()).toBe(true));
  });

  it("asks a read made twice once, and answers both", async () => {
    const seen = stubFetch(
      (parts) => ({
        status: 200,
        body: { parts: parts.map((p) => ({ status: 200, body: answersOf(p) })) },
      }),
      () => ({ status: 500, body: null }),
    );
    const [a, b] = await Promise.all([api.dashboard.alerts(), api.dashboard.alerts()]);
    expect(a).toEqual(ALERTS);
    expect(b).toEqual(ALERTS);
    expect(a).not.toBe(b);
    expect(seen).toHaveLength(1);
    expect(new URL(seen[0]!, window.location.href).searchParams.getAll("part")).toEqual([
      "/api/v1/dashboard/alerts",
    ]);
  });

  it.each([
    ["a backend without the route", { status: 404, body: { detail: "Not Found" } }],
    ["no session", { status: 401, body: { detail: "Authentication required." } }],
    ["an answer of another shape", { status: 200, body: { parts: [] } }],
  ])("reads each part on its own after %s", async (_name, answer) => {
    const seen = stubFetch(
      () => answer,
      (path) => ({ status: 200, body: answersOf(path) }),
    );
    const reads = Promise.all([api.dashboard.alerts(), api.accounts.list()]);
    firstScreenRendered();
    const [alerts, accounts] = await reads;
    expect(alerts).toEqual(ALERTS);
    expect(accounts).toEqual(ACCOUNTS);
    expect(seen.slice(1).sort()).toEqual(["/api/v1/accounts", "/api/v1/dashboard/alerts"]);
    await vi.waitFor(() => expect(firstScreenSettled()).toBe(true));
  });

  it("reads a part the bundle did not answer 200 on its own, with the route's own answer", async () => {
    const seen = stubFetch(
      (parts) => ({
        status: 200,
        body: {
          parts: parts.map((p) =>
            p.startsWith("/api/v1/accounts")
              ? { status: 403 }
              : { status: 200, body: answersOf(p) },
          ),
        },
      }),
      (path) =>
        path === "/api/v1/accounts"
          ? { status: 403, body: { detail: "refused" } }
          : { status: 500, body: null },
    );
    const accounts = api.accounts.list();
    const alerts = await api.dashboard.alerts();
    expect(alerts).toEqual(ALERTS);
    await expect(accounts).rejects.toMatchObject({ status: 403 });
    expect(seen).toHaveLength(2);
    expect(seen[1]).toBe("/api/v1/accounts");
  });

  it("sends the reads of a later task of the first load as a bundle of their own", async () => {
    // Measured on a production build: the shell reads preferences and region straight after the
    // auth answer and the dashboard's figures follow a task or two later. With one send only, the
    // figures all went out on their own (40 requests a first load).
    const seen = stubFetch(
      (parts) => ({
        status: 200,
        body: { parts: parts.map((p) => ({ status: 200, body: answersOf(p) })) },
      }),
      () => ({ status: 500, body: null }),
    );
    expect(await api.preferences.read()).toEqual({ path: "/api/v1/preferences" });
    const [alerts, accounts] = await Promise.all([api.dashboard.alerts(), api.accounts.list()]);
    expect(alerts).toEqual(ALERTS);
    expect(accounts).toEqual(ACCOUNTS);
    expect(seen).toEqual([
      "/api/v1/first-screen?part=%2Fapi%2Fv1%2Fpreferences",
      "/api/v1/first-screen?part=%2Fapi%2Fv1%2Fdashboard%2Falerts&part=%2Fapi%2Fv1%2Faccounts",
    ]);
  });

  it("sends a read made after the first screen is in on its own", async () => {
    const seen = stubFetch(
      (parts) => ({
        status: 200,
        body: { parts: parts.map((p) => ({ status: 200, body: answersOf(p) })) },
      }),
      (path) => ({ status: 200, body: answersOf(path) }),
    );
    const alerts = api.dashboard.alerts();
    firstScreenRendered();
    expect(await alerts).toEqual(ALERTS);
    await vi.waitFor(() => expect(firstScreenSettled()).toBe(true));
    expect(await api.dashboard.alerts()).toEqual(ALERTS);
    expect(await api.accounts.list()).toEqual(ACCOUNTS);
    expect(seen).toEqual([
      "/api/v1/first-screen?part=%2Fapi%2Fv1%2Fdashboard%2Falerts",
      "/api/v1/dashboard/alerts",
      "/api/v1/accounts",
    ]);
  });

  it("never bundles a read off the first screen's list", async () => {
    const seen = stubFetch(
      () => ({ status: 500, body: null }),
      (path) => ({ status: 200, body: answersOf(path) }),
    );
    await api.accounts.summary();
    expect(seen).toEqual(["/api/v1/accounts/summary"]);
    expect(FIRST_SCREEN_PATHS.has("/api/v1/accounts/summary")).toBe(false);
  });

  it("is off on every other page", async () => {
    window.history.replaceState(null, "", "/transactions");
    try {
      const seen = stubFetch(
        () => ({ status: 500, body: null }),
        (path) => ({ status: 200, body: answersOf(path) }),
      );
      await api.dashboard.alerts();
      expect(seen).toEqual(["/api/v1/dashboard/alerts"]);
    } finally {
      window.history.replaceState(null, "", "/");
    }
  });

  it("reads each part on its own when the bundle's fetch fails", async () => {
    const seen: string[] = [];
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: string) => {
        const url = new URL(input, window.location.href);
        seen.push(url.pathname);
        if (url.pathname === "/api/v1/first-screen") throw new TypeError("Failed to fetch");
        return new Response(JSON.stringify(answersOf(url.pathname)), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        });
      }),
    );
    expect(await api.dashboard.alerts()).toEqual(ALERTS);
    expect(seen).toEqual(["/api/v1/first-screen", "/api/v1/dashboard/alerts"]);
  });

  it("asks a bundle for an address once: a read of it again on the first load goes to its route", async () => {
    const seen: string[] = [];
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: string) => {
        const url = new URL(input, window.location.href);
        seen.push(url.pathname);
        if (url.pathname === "/api/v1/first-screen") return new Response("boom", { status: 500 });
        return new Response(JSON.stringify(answersOf(url.pathname)), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        });
      }),
    );
    expect(await api.dashboard.alerts()).toEqual(ALERTS);
    // Still the first load (nothing settled it): the retry of a read the bundle failed is not bundled again.
    expect(await api.dashboard.alerts()).toEqual(ALERTS);
    expect(seen).toEqual([
      "/api/v1/first-screen",
      "/api/v1/dashboard/alerts",
      "/api/v1/dashboard/alerts",
    ]);
  });

  it("waits for a slow bundle as long as a read's own deadline, then reads that address on its own", async () => {
    vi.useFakeTimers();
    try {
      const signals: AbortSignal[] = [];
      const seen: string[] = [];
      vi.stubGlobal(
        "fetch",
        vi.fn((input: string, init?: RequestInit) => {
          const url = new URL(input, window.location.href);
          seen.push(url.pathname);
          if (url.pathname === "/api/v1/first-screen") {
            signals.push(init!.signal!);
            return new Promise<Response>((_resolve, reject) =>
              init!.signal!.addEventListener("abort", () =>
                reject(new DOMException("aborted", "AbortError")),
              ),
            );
          }
          return Promise.resolve(
            new Response(JSON.stringify(answersOf(url.pathname)), {
              status: 200,
              headers: { "Content-Type": "application/json" },
            }),
          );
        }),
      );
      const alerts = api.dashboard.alerts();
      const failed = expect(alerts).rejects.toBeInstanceOf(ReadDeadlineError);
      // Past the old 8 s the bundle is still waited for: its reads do not ask the backend again.
      await vi.advanceTimersByTimeAsync(14_000);
      expect(signals[0]?.aborted).toBe(false);
      expect(seen).toEqual(["/api/v1/first-screen"]);
      await vi.advanceTimersByTimeAsync(1_001);
      await failed;
      expect(signals[0]?.aborted).toBe(true);
      expect(seen).toEqual(["/api/v1/first-screen"]);
      // Its retry reads the route.
      expect(await api.dashboard.alerts()).toEqual(ALERTS);
      expect(seen).toEqual(["/api/v1/first-screen", "/api/v1/dashboard/alerts"]);
    } finally {
      vi.useRealTimers();
    }
  });

  it("drops the bundle on its way at the sign-out", async () => {
    const signals: AbortSignal[] = [];
    vi.stubGlobal(
      "fetch",
      vi.fn((_input: string, init?: RequestInit) => {
        signals.push(init!.signal!);
        return new Promise<Response>(() => {});
      }),
    );
    void api.dashboard.alerts().catch(() => {});
    await new Promise((r) => setTimeout(r, 5));
    abortPendingReads();
    expect(signals[0]?.aborted).toBe(true);
  });

  it("drops every bundle on its way at the sign-out, an earlier task's too", async () => {
    const signals: AbortSignal[] = [];
    vi.stubGlobal(
      "fetch",
      vi.fn((_input: string, init?: RequestInit) => {
        signals.push(init!.signal!);
        return new Promise<Response>(() => {});
      }),
    );
    void api.preferences.read().catch(() => {});
    await new Promise((r) => setTimeout(r, 5));
    void api.dashboard.alerts().catch(() => {});
    await new Promise((r) => setTimeout(r, 5));
    expect(signals).toHaveLength(2);
    abortPendingReads();
    expect(signals.map((signal) => signal.aborted)).toEqual([true, true]);
  });

  it("drops a waiting read at the sign-out, as a fetch would be dropped", async () => {
    stubFetch(
      () => ({ status: 200, body: { parts: [{ status: 200, body: ALERTS }] } }),
      () => ({ status: 500, body: null }),
    );
    const alerts = api.dashboard.alerts();
    abortPendingReads();
    await expect(alerts).rejects.toMatchObject({ name: "AbortError" });
  });
});

describe("the cards below the fold wait for the figures", () => {
  it("not for a bundle of the shell's reads made before the figures", async () => {
    // Measured on a production build: preferences and region, read by the shell straight after the
    // auth answer, are the first bundle; the figures travel a task later in a bundle of their own.
    const seen = stubFetch(
      (parts) => ({
        status: 200,
        body: { parts: parts.map((p) => ({ status: 200, body: answersOf(p) })) },
      }),
      (path) => ({ status: 200, body: answersOf(path) }),
    );
    await api.preferences.read();
    await new Promise((r) => setTimeout(r, 20));
    expect(firstScreenSettled()).toBe(false);
    const alerts = api.dashboard.alerts();
    firstScreenRendered();
    expect(await alerts).toEqual(ALERTS);
    expect(seen).toEqual([
      "/api/v1/first-screen?part=%2Fapi%2Fv1%2Fpreferences",
      "/api/v1/first-screen?part=%2Fapi%2Fv1%2Fdashboard%2Falerts",
    ]);
    await vi.waitFor(() => expect(firstScreenSettled()).toBe(true));
  });

  it("while one figure read is still out", async () => {
    let answerInsights: () => void = () => {};
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: string) => {
        const url = new URL(input, window.location.href);
        if (url.pathname === "/api/v1/dashboard/insights") {
          await new Promise<void>((resolve) => (answerInsights = resolve));
        }
        return new Response(JSON.stringify(answersOf(url.pathname)), {
          status: url.pathname === "/api/v1/first-screen" ? 404 : 200,
          headers: { "Content-Type": "application/json" },
        });
      }),
    );
    const insights = api.dashboard.insights();
    const alerts = api.dashboard.alerts();
    firstScreenRendered();
    expect(await alerts).toEqual(ALERTS);
    await new Promise((r) => setTimeout(r, 20));
    expect(firstScreenSettled()).toBe(false);
    answerInsights();
    await insights;
    await vi.waitFor(() => expect(firstScreenSettled()).toBe(true));
  });

  it("and a figure read that fails releases them too", async () => {
    stubFetch(
      () => ({ status: 500, body: null }),
      () => ({ status: 500, body: { detail: "fixture-canary" } }),
    );
    const alerts = api.dashboard.alerts();
    firstScreenRendered();
    await expect(alerts).rejects.toMatchObject({ status: 500 });
    await vi.waitFor(() => expect(firstScreenSettled()).toBe(true));
  });

  it("and a dashboard that reads no figure, every one fresh in the cache, releases them once it has rendered", async () => {
    const seen = stubFetch(
      () => ({ status: 500, body: null }),
      () => ({ status: 500, body: null }),
    );
    expect(firstScreenSettled()).toBe(false);
    firstScreenRendered();
    await vi.waitFor(() => expect(firstScreenSettled()).toBe(true));
    expect(seen).toEqual([]);
  });

  it("not before the dashboard has rendered, when a figure is answered first", async () => {
    stubFetch(
      () => ({ status: 404, body: null }),
      (path) => ({ status: 200, body: answersOf(path) }),
    );
    expect(await api.dashboard.alerts()).toEqual(ALERTS);
    await new Promise((r) => setTimeout(r, 20));
    expect(firstScreenSettled()).toBe(false);
    firstScreenRendered();
    await vi.waitFor(() => expect(firstScreenSettled()).toBe(true));
  });
});

describe("the board's first reads, just after the first screen is in", () => {
  const bundled = (parts: string[]) => ({
    status: 200,
    body: { parts: parts.map((p) => ({ status: 200, body: answersOf(p) })) },
  });

  /** The first screen of a load that reads one figure, settled. */
  async function settleTheFirstScreen() {
    const alerts = api.dashboard.alerts();
    firstScreenRendered();
    await alerts;
    await vi.waitFor(() => expect(firstScreenSettled()).toBe(true));
  }

  it("sends the reads the cards make together as one bundle, each answered with its own part", async () => {
    const seen = stubFetch(bundled, () => ({ status: 500, body: null }));
    await settleTheFirstScreen();
    const [recurring, forecast, accounts] = await Promise.all([
      api.dashboard.recurring(),
      api.dashboard.forecast(),
      api.accounts.summary(),
    ]);
    expect(recurring).toEqual({ path: "/api/v1/dashboard/recurring" });
    expect(forecast).toEqual({ path: "/api/v1/dashboard/forecast" });
    expect(accounts).toEqual(ACCOUNTS);
    expect(seen).toEqual([
      "/api/v1/first-screen?part=%2Fapi%2Fv1%2Fdashboard%2Falerts",
      "/api/v1/first-screen?part=%2Fapi%2Fv1%2Fdashboard%2Frecurring&part=%2Fapi%2Fv1%2Fdashboard%2Fforecast&part=%2Fapi%2Fv1%2Faccounts%2Fsummary",
    ]);
  });

  it("waits two frames for the cards that come near after the first, and sends them in the same bundle", async () => {
    const seen = stubFetch(bundled, () => ({ status: 500, body: null }));
    await settleTheFirstScreen();
    const frames: FrameRequestCallback[] = [];
    vi.stubGlobal("requestAnimationFrame", (callback: FrameRequestCallback) =>
      frames.push(callback),
    );
    const nextFrame = async () => {
      frames.splice(0).forEach((callback) => callback(0));
      await new Promise((resolve) => setTimeout(resolve, 0));
    };
    const recurring = api.dashboard.recurring();
    // A task later, as a card the observer has just told it is near.
    await new Promise((resolve) => setTimeout(resolve, 0));
    const forecast = api.dashboard.forecast();
    await nextFrame();
    // A frame later still, before the second.
    const accounts = api.accounts.summary();
    await nextFrame();
    await nextFrame();
    expect(await Promise.all([recurring, forecast, accounts])).toEqual([
      { path: "/api/v1/dashboard/recurring" },
      { path: "/api/v1/dashboard/forecast" },
      ACCOUNTS,
    ]);
    expect(seen).toEqual([
      "/api/v1/first-screen?part=%2Fapi%2Fv1%2Fdashboard%2Falerts",
      "/api/v1/first-screen?part=%2Fapi%2Fv1%2Fdashboard%2Frecurring&part=%2Fapi%2Fv1%2Fdashboard%2Fforecast&part=%2Fapi%2Fv1%2Faccounts%2Fsummary",
    ]);
  });

  it("sends the board's bundle without its frames when none is drawn, as in a hidden tab", async () => {
    const seen = stubFetch(bundled, () => ({ status: 500, body: null }));
    await settleTheFirstScreen();
    vi.stubGlobal("requestAnimationFrame", () => 0);
    expect(await api.dashboard.recurring()).toEqual({ path: "/api/v1/dashboard/recurring" });
    expect(seen).toEqual([
      "/api/v1/first-screen?part=%2Fapi%2Fv1%2Fdashboard%2Falerts",
      "/api/v1/first-screen?part=%2Fapi%2Fv1%2Fdashboard%2Frecurring",
    ]);
  });

  it("bundles an address once: its refetch reads its own route", async () => {
    const seen = stubFetch(bundled, (path) => ({ status: 200, body: answersOf(path) }));
    await settleTheFirstScreen();
    await api.dashboard.recurring();
    await api.dashboard.recurring();
    expect(seen.slice(1)).toEqual([
      "/api/v1/first-screen?part=%2Fapi%2Fv1%2Fdashboard%2Frecurring",
      "/api/v1/dashboard/recurring",
    ]);
  });

  it("never before the first screen is in, never off its list, never after its window", async () => {
    const seen = stubFetch(bundled, (path) => ({ status: 200, body: answersOf(path) }));
    // Before: the board's reads are not the first screen's.
    await api.dashboard.forecast();
    await settleTheFirstScreen();
    // Off the list: the update check waits on GitHub.
    expect(BOARD_PATHS.has("/api/v1/system/update/check")).toBe(false);
    await api.system.updateCheck().catch(() => undefined);
    vi.useFakeTimers({ toFake: ["Date"] });
    try {
      vi.setSystemTime(Date.now() + 5_001);
      await api.dashboard.savingsGoals();
    } finally {
      vi.useRealTimers();
    }
    expect(seen).toEqual([
      "/api/v1/dashboard/forecast",
      "/api/v1/first-screen?part=%2Fapi%2Fv1%2Fdashboard%2Falerts",
      "/api/v1/system/update/check",
      "/api/v1/dashboard/savings-goals",
    ]);
  });

  it("reads each part on its own when the board's bundle fails", async () => {
    const seen = stubFetch(
      (parts) =>
        parts.includes("/api/v1/dashboard/alerts") ? bundled(parts) : { status: 404, body: null },
      (path) => ({ status: 200, body: answersOf(path) }),
    );
    await settleTheFirstScreen();
    expect(await api.dashboard.recurring()).toEqual({ path: "/api/v1/dashboard/recurring" });
    expect(seen.slice(1)).toEqual([
      "/api/v1/first-screen?part=%2Fapi%2Fv1%2Fdashboard%2Frecurring",
      "/api/v1/dashboard/recurring",
    ]);
  });

  it("is off when the first load was not of /", async () => {
    stopFirstScreen();
    const seen = stubFetch(bundled, (path) => ({ status: 200, body: answersOf(path) }));
    await api.dashboard.recurring();
    expect(seen).toEqual(["/api/v1/dashboard/recurring"]);
  });
});
