import type { ReactNode } from "react";

import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, renderHook } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { AssistantStatus, UpdateStatusResponse } from "@/lib/types";

vi.mock("@/lib/api", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@/lib/api")>();
  const system = {
    ...actual.api.system,
    updateConfig: vi.fn(async () => ({})),
    fxRefresh: vi.fn(async () => ({ updated: 1 })),
    updateStatus: vi.fn(),
  };
  return { ...actual, api: { ...actual.api, system } };
});

import { api } from "@/lib/api";

import { useFxRefresh, useUpdateStatus, useUpdateSystemConfig } from "./system";

/**
 * A save on the settings screen also marks the copilot's queries stale (brief §12).
 * `/assistant/status` carries `insights_enabled`, the flag Insights shows "Why?" on, and reads it
 * from the settings the save just wrote; left alone it answered from the cache for up to a minute.
 */
describe("useUpdateSystemConfig", () => {
  it("marks the copilot's status stale as well as the config", async () => {
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    const status: AssistantStatus = {
      llm_enabled: true,
      provider: "ollama",
      insights_enabled: false,
    };
    qc.setQueryData(["assistant", "status"], status);
    qc.setQueryData(["system", "config"], {});
    const wrapper = ({ children }: { children: ReactNode }) => (
      <QueryClientProvider client={qc}>{children}</QueryClientProvider>
    );
    const { result } = renderHook(() => useUpdateSystemConfig(), { wrapper });

    await act(async () => {
      await result.current.mutateAsync({ assistant_insights: true });
    });

    expect(qc.getQueryState(["system", "config"])?.isInvalidated).toBe(true);
    expect(qc.getQueryState(["assistant", "status"])?.isInvalidated).toBe(true);
  });
});

/* NEW RATES MOVE THE SERVER'S TOTALS (#1850): the accounts panel, an account's three terms, the
   investments card and the assets list read sums the server converted, so they are read again. */
describe("useFxRefresh", () => {
  it("marks every total the server converts stale", async () => {
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    const keys = [
      ["accounts", "summary"],
      ["transactions", "account-flows", "acc_1", "2026-09-01", "2026-09-30"],
      ["investments", "summary"],
      ["assets", "summary"],
      ["budgets"],
    ];
    for (const key of keys) qc.setQueryData(key, {});
    const wrapper = ({ children }: { children: ReactNode }) => (
      <QueryClientProvider client={qc}>{children}</QueryClientProvider>
    );
    const { result } = renderHook(() => useFxRefresh(), { wrapper });

    await act(async () => {
      await result.current.mutateAsync();
    });

    for (const key of keys) expect(qc.getQueryState(key)?.isInvalidated, key.join("/")).toBe(true);
  });
});

/**
 * A RUNNING UPDATE IS FOLLOWED (#2084). The status was read once, when the card opened, so a run
 * the button started showed nothing until the page was opened again. While it names a running
 * step it is asked again every few seconds; during the restart the backend does not answer, and the
 * question keeps being asked, with the last step kept, until it does.
 */
describe("useUpdateStatus", () => {
  const status = (over: Partial<UpdateStatusResponse>): UpdateStatusResponse => ({
    stage: "frontend_build",
    status: "in-progress",
    previous_commit: "a6b162c6f",
    started_at: "20261006T100000Z",
    stage_elapsed_seconds: 12,
    detail: null,
    ...over,
  });
  const asked = () => vi.mocked(api.system.updateStatus).mock.calls.length;
  /* A little past the interval: the answer settles, and the query tells its observer, after it. */
  const wait = (ms: number) => act(() => vi.advanceTimersByTimeAsync(ms + 50));

  function renderStatus(follow?: boolean, deployment: "selfhost" | "cloud" = "selfhost") {
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    // The update routes are asked only once the config says this is not a cloud tenant (#2208).
    qc.setQueryData(["system", "config"], { deployment });
    const wrapper = ({ children }: { children: ReactNode }) => (
      <QueryClientProvider client={qc}>{children}</QueryClientProvider>
    );
    return renderHook(() => useUpdateStatus(follow), { wrapper });
  }

  afterEach(() => {
    vi.useRealTimers();
    vi.mocked(api.system.updateStatus).mockReset();
  });

  it("never asks on a cloud tenant, where the hosting side updates and the route answers 403", async () => {
    vi.useFakeTimers();
    vi.mocked(api.system.updateStatus).mockResolvedValue(status({}));
    renderStatus(true, "cloud");
    await wait(10_000);
    expect(asked()).toBe(0);
  });

  it("asks again every few seconds while a step runs, and stops once the run is over", async () => {
    vi.useFakeTimers();
    vi.mocked(api.system.updateStatus)
      .mockResolvedValueOnce(status({}))
      .mockResolvedValueOnce(status({ stage: "landing_build", stage_elapsed_seconds: 1 }))
      .mockResolvedValue(status({ stage: "done", status: "ok", stage_elapsed_seconds: null }));
    const { result } = renderStatus();

    await wait(0);
    expect(asked()).toBe(1);
    await wait(3_000);
    expect(asked()).toBe(2);
    expect(result.current.data?.stage).toBe("landing_build");
    await wait(3_000);
    expect(result.current.data?.status).toBe("ok");
    await wait(60_000);
    expect(asked()).toBe(3);
  });

  it("keeps asking, and keeps the last step, while the backend does not answer during the restart", async () => {
    vi.useFakeTimers();
    vi.mocked(api.system.updateStatus)
      .mockResolvedValueOnce(status({ stage: "restart" }))
      .mockRejectedValueOnce(new TypeError("Failed to fetch"))
      .mockResolvedValue(status({ stage: "smoke", stage_elapsed_seconds: 2 }));
    const { result } = renderStatus();

    await wait(0);
    await wait(3_000);
    expect(result.current.isError).toBe(true);
    expect(result.current.data?.stage).toBe("restart");
    await wait(3_000);
    expect(asked()).toBe(3);
    expect(result.current.data?.stage).toBe("smoke");
  });

  it("follows a run the button started before that run has written its first step", async () => {
    vi.useFakeTimers();
    vi.mocked(api.system.updateStatus).mockResolvedValue(status({ stage: "done", status: "ok" }));
    renderStatus(true);

    await wait(0);
    await wait(6_000);
    expect(asked()).toBe(3);
  });

  it("asks once when nothing runs", async () => {
    vi.useFakeTimers();
    vi.mocked(api.system.updateStatus).mockResolvedValue(status({ stage: "done", status: "ok" }));
    renderStatus();

    await wait(60_000);
    expect(asked()).toBe(1);
  });
});
