/**
 * Re-sort on the phone refreshes what it changed once it has finished (#2004).
 *
 * The large screen's Filing section reads again, once, everything a finished task rewrote — the
 * questions among them (#1891) — through `useInvalidateAfterTask`. The phone's Re-sort started the
 * same task and never called it, so the question share, the lists and the dashboard kept their
 * figures from before the re-sort until something else refetched them.
 */
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { renderWithI18n as render } from "@/test/render";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { TaskRead } from "@/lib/types";

const task = vi.hoisted(() => ({ current: undefined as Partial<TaskRead> | undefined }));

vi.mock("@/hooks/use-api", async (importOriginal) => {
  const stub = () => ({ data: undefined, isLoading: false, isPending: false, mutate: vi.fn() });
  const actual = (await importOriginal()) as Record<string, unknown>;
  return {
    ...Object.fromEntries(Object.keys(actual).map((name) => [name, vi.fn(stub)])),
    useTask: () => task.current,
    // The real one: what a finished task refreshes is the point.
    useInvalidateAfterTask: actual.useInvalidateAfterTask,
  };
});

const params = new URLSearchParams("s=engine");
vi.mock("next/navigation", () => ({
  usePathname: () => "/settings",
  useRouter: () => ({ push: vi.fn(), replace: vi.fn(), back: vi.fn() }),
  useSearchParams: () => params,
}));

import { MobileSettings } from "./mobile-settings";

const RUNNING = { kind: "recategorize", status: "running", phase: null, result: {}, error: null };
const DONE = {
  ...RUNNING,
  status: "done",
  finished_at: "2026-10-04T12:00:05",
  result: { memory_rows_touched: 3, matched: 10, recategorized: 4 },
};

function screenWith(qc: QueryClient) {
  return (
    <QueryClientProvider client={qc}>
      <MobileSettings />
    </QueryClientProvider>
  );
}

beforeEach(() => {
  window.innerWidth = 392;
  task.current = undefined;
});

describe("Re-sort on the phone (#2004)", () => {
  it("refreshes the questions and the rest once the task has finished", () => {
    const qc = new QueryClient();
    const invalidate = vi.spyOn(qc, "invalidateQueries");
    task.current = RUNNING as Partial<TaskRead>;
    const { rerender } = render(screenWith(qc));
    expect(invalidate).not.toHaveBeenCalled();

    task.current = DONE as Partial<TaskRead>;
    rerender(screenWith(qc));

    const keys = invalidate.mock.calls.map(([filters]) => JSON.stringify(filters?.queryKey));
    for (const key of ["questions", "transactions", "dashboard", "categories"]) {
      expect(keys).toContain(JSON.stringify([key]));
    }
  });

  it("does not refresh again on a redraw of the same finished task", () => {
    const qc = new QueryClient();
    const invalidate = vi.spyOn(qc, "invalidateQueries");
    task.current = DONE as Partial<TaskRead>;
    const { rerender } = render(screenWith(qc));
    const after = invalidate.mock.calls.length;

    rerender(screenWith(qc));

    expect(invalidate.mock.calls.length).toBe(after);
  });
});
