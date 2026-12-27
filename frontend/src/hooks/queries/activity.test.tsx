import type { ReactNode } from "react";

import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { renderHook, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import type { ActivityRecent } from "@/lib/types";

vi.mock("@/lib/api", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@/lib/api")>();
  const activity = { ...actual.api.activity, recent: vi.fn() };
  return { ...actual, api: { ...actual.api, activity } };
});

import { api } from "@/lib/api";

import { useRecentActivity } from "./activity";

function renderActivity(answer: unknown) {
  vi.mocked(api.activity.recent).mockResolvedValue(answer as ActivityRecent);
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const wrapper = ({ children }: { children: ReactNode }) => (
    <QueryClientProvider client={qc}>{children}</QueryClientProvider>
  );
  return renderHook(() => useRecentActivity(), { wrapper });
}

/**
 * An activity answer without `running` took every page down (#1786): the poll's interval read
 * `data.running.length`, and the row that lists the jobs read `data.finished`. The row sits in the
 * account menu and the phone header, so the throw reached every page.
 */
describe("useRecentActivity", () => {
  it.each([
    ["an empty object", {}],
    ["a list where the object belongs", [{ running: [], finished: [] }]],
    ["lists where none belong", { running: 3, finished: "x" }],
    ["null", null],
  ])("reads %s as nothing running and nothing finished", async (_, answer) => {
    const { result } = renderActivity(answer);

    await waitFor(() => expect(result.current.isSuccess).toBe(true));
    expect(result.current.data).toEqual({ running: [], finished: [] });
  });

  it("keeps a well-formed answer as it came", async () => {
    const answer: ActivityRecent = {
      running: [{ kind: "sync", phase: null, done: 1, total: 2 }],
      finished: [],
    };
    const { result } = renderActivity(answer);

    await waitFor(() => expect(result.current.isSuccess).toBe(true));
    expect(result.current.data).toEqual(answer);
  });
});
