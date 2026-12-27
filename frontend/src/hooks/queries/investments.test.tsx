import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, renderHook } from "@testing-library/react";
import type { ReactNode } from "react";
import { describe, expect, it, vi } from "vitest";

vi.mock("@/lib/api", () => ({
  api: { investments: { update: vi.fn(async () => ({})) } },
}));

import { useUpdateInvestment } from "./investments";

/**
 * A NEW VALUE LANDS IN THE HISTORY (#1565). The backend records a value typed on a holding as that
 * day's snapshot, so the holding's value history has to read again: without it the history the row
 * opens keeps its cached list for up to a minute, without the row the headline already stands on.
 */
describe("changing a holding's value", () => {
  it("refreshes that holding's value history", async () => {
    const qc = new QueryClient();
    const spy = vi.spyOn(qc, "invalidateQueries");
    const wrapper = ({ children }: { children: ReactNode }) => (
      <QueryClientProvider client={qc}>{children}</QueryClientProvider>
    );
    const { result } = renderHook(() => useUpdateInvestment(), { wrapper });
    await act(async () => {
      await result.current.mutateAsync({ id: "inv_1", body: { current_value: 11000 } });
    });
    const keys = spy.mock.calls.map((call) => JSON.stringify(call[0]?.queryKey));
    expect(keys).toContain(JSON.stringify(["investment-snapshots", "inv_1"]));
  });
});
