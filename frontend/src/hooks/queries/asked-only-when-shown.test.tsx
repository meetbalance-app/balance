/**
 * TWO READS THE FIRST LOAD NO LONGER MAKES (#2673): the task list behind a shut import dialog and
 * the version behind a shut menu. Off, each hook asks nothing; on, each asks once.
 */
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { renderHook, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";
import { describe, expect, it, vi } from "vitest";

const listTasks = vi.hoisted(() => vi.fn(async () => ({ tasks: [] })));
const version = vi.hoisted(() => vi.fn(async () => ({ app_version: "1.0.0" })));
vi.mock("@/lib/api", () => ({ api: { sync: { listTasks }, system: { version } } }));

import { useSystemVersion } from "./system";
import { useTask } from "./tasks";

function wrapper() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  function Wrapper({ children }: { children: ReactNode }) {
    return <QueryClientProvider client={client}>{children}</QueryClientProvider>;
  }
  return Wrapper;
}

describe("reads made only where they are shown (#2673)", () => {
  it("useTask off asks for no task list; on, it asks once", async () => {
    renderHook(() => useTask("import", false), { wrapper: wrapper() });
    await new Promise((r) => setTimeout(r, 20));
    expect(listTasks).not.toHaveBeenCalled();

    renderHook(() => useTask("import"), { wrapper: wrapper() });
    await waitFor(() => expect(listTasks).toHaveBeenCalledTimes(1));
  });

  it("useSystemVersion off asks for no version; on, it asks once", async () => {
    renderHook(() => useSystemVersion(false), { wrapper: wrapper() });
    await new Promise((r) => setTimeout(r, 20));
    expect(version).not.toHaveBeenCalled();

    renderHook(() => useSystemVersion(true), { wrapper: wrapper() });
    await waitFor(() => expect(version).toHaveBeenCalledTimes(1));
  });
});
