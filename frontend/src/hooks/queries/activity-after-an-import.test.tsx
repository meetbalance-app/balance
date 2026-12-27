import type { ReactNode } from "react";

import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { renderHook, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { ActivityOutcome, ActivityRecent } from "@/lib/types";

import { useRecentActivity } from "./activity";

/**
 * AN IMPORT'S FILES LAND WHILE NO DIALOG WATCHES (#1541). The import is a task on the server and
 * its dialog may be closed before the first file is in, so the dialog can no longer be what asks
 * the ledger's screens again. The activity row's query does, once per file that arrives in its
 * list — never for the list it found on the first read, and never for a file that failed.
 */

const answers = vi.hoisted(() => ({ next: [] as ActivityRecent[] }));

vi.mock("@/lib/api", async (importOriginal) => {
  const actual = (await importOriginal()) as { api: Record<string, unknown> };
  return {
    ...actual,
    api: {
      ...actual.api,
      activity: {
        ...(actual.api.activity as Record<string, unknown>),
        recent: () => Promise.resolve(answers.next.shift() ?? { running: [], finished: [] }),
      },
    },
  };
});

function imported(id: string, failed = false): ActivityOutcome {
  return {
    id,
    kind: "import",
    finished_at: "2026-09-29T10:00:00Z",
    failed,
    detail: failed ? { filename: "b.csv", error: "Target account not found." } : { imported: 2 },
  };
}

function setup() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const invalidate = vi.spyOn(client, "invalidateQueries");
  const wrapper = ({ children }: { children: ReactNode }) => (
    <QueryClientProvider client={client}>{children}</QueryClientProvider>
  );
  const { result } = renderHook(() => useRecentActivity(), { wrapper });
  const ledgerAskedAgain = () =>
    invalidate.mock.calls.filter(([filters]) => filters?.queryKey?.[0] === "transactions").length;
  return { client, result, ledgerAskedAgain };
}

describe("useRecentActivity — the ledger after an import's file lands (#1541)", () => {
  beforeEach(() => {
    answers.next = [];
  });

  it("asks the ledger's screens again when a file arrives, and not for the first read", async () => {
    answers.next = [
      { running: [], finished: [imported("event:1")] },
      { running: [], finished: [imported("event:2"), imported("event:1")] },
    ];
    const { client, result, ledgerAskedAgain } = setup();
    await waitFor(() => expect(result.current.data?.finished).toHaveLength(1));
    expect(ledgerAskedAgain(), "the first read is history").toBe(0);

    await client.refetchQueries({ queryKey: ["activity-recent"] });
    await waitFor(() => expect(result.current.data?.finished).toHaveLength(2));
    expect(ledgerAskedAgain()).toBe(1);
  });

  it("leaves the ledger alone for a file that failed", async () => {
    answers.next = [
      { running: [], finished: [] },
      { running: [], finished: [imported("event:3", true)] },
    ];
    const { client, result, ledgerAskedAgain } = setup();
    await waitFor(() => expect(result.current.data).toBeDefined());

    await client.refetchQueries({ queryKey: ["activity-recent"] });
    await waitFor(() => expect(result.current.data?.finished).toHaveLength(1));
    expect(ledgerAskedAgain()).toBe(0);
  });
});
