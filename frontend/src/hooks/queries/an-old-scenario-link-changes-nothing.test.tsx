import type { ReactNode } from "react";

import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { renderHook, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { api } from "@/lib/api";

import { useDashboardSummary } from "./dashboard";

/**
 * AN OLD LINK CHANGES NOTHING (#461; #1392 took the feature away).
 *
 * Scenario planning left the app with #1392. A bookmark saved while it was there can still carry
 * `?scenario=`, and nothing may honour it: not the request the dashboard sends, which once replaced
 * the headline figures with modelled ones, and not a "Simulated" mark over figures that were
 * measured. These two cases were the flag's while the sandbox sat behind one; the flag went with
 * the feature, and the two absences stay asserted.
 *
 * This asserts the request, not the render — the request is where the substitution happened.
 */

vi.mock("next/navigation", () => ({
  useSearchParams: () => new URLSearchParams("scenario=some-scenario-id"),
}));

vi.mock("@/lib/api", () => ({
  api: { dashboard: { summary: vi.fn().mockResolvedValue({}) } },
}));

function wrap({ children }: { children: ReactNode }) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return <QueryClientProvider client={client}>{children}</QueryClientProvider>;
}

beforeEach(() => vi.clearAllMocks());

describe("an old ?scenario= link", () => {
  it("is not passed to the dashboard query", async () => {
    renderHook(() => useDashboardSummary({}), { wrapper: wrap });
    await waitFor(() => expect(api.dashboard.summary).toHaveBeenCalled());
    const call = vi.mocked(api.dashboard.summary).mock.calls[0];
    expect(call).toBeDefined();
    expect(call?.[0]).not.toHaveProperty("scenario_id");
  });
});

/**
 * AND THE LABEL PATH (#461). Five components once read `?scenario=` raw and drew a "Simulated" mark
 * over measured figures — a true figure labelled as invented. This renders the surface that carried
 * the mark rather than asserting on a boolean.
 */
vi.mock("framer-motion", async () => {
  const React = await import("react");
  const motion = new Proxy(
    {},
    {
      get: (_t, key) => {
        const tag = typeof key === "string" ? key : "div";
        const Comp = React.forwardRef(
          ({ children, ...props }: { children?: ReactNode; [k: string]: unknown }, ref) =>
            React.createElement(tag, { ...props, ref }, children),
        );
        Comp.displayName = `motion.${tag}`;
        return Comp;
      },
    },
  );
  return { AnimatePresence: ({ children }: { children: ReactNode }) => <>{children}</>, motion };
});

vi.mock("@/hooks/use-fx-ready", () => ({
  useFxReady: () => ({ rates: {}, missing: [], isPending: false }),
}));

vi.mock("@/hooks/use-api", async (importOriginal) => {
  const stub = () => ({
    data: undefined,
    isLoading: false,
    isFetching: false,
    isError: false,
    isPending: false,
    mutate: vi.fn(),
    refetch: vi.fn(),
  });
  const actual = (await importOriginal()) as Record<string, unknown>;
  return Object.fromEntries(Object.keys(actual).map((name) => [name, vi.fn(stub)]));
});

describe("the Simulated mark", () => {
  it("is not drawn over figures that were measured", async () => {
    const { renderWithI18n, screen } = await import("@/test/render");
    const { KpiHero } = await import("@/components/dashboard/kpi-hero");

    renderWithI18n(<KpiHero period={{}} periodLabel="This month" />);

    // "Simulated" was the English of that mark. The URL asks for a scenario — the mock at the
    // top of this file sets `scenario=some-scenario-id` for every case here — and the answer must
    // be that nothing on the card says the figures are modelled.
    expect(screen.queryByText("Simulated")).toBeNull();
  });
});
