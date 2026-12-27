/**
 * The builder opens the builder, on the demo too (#1360).
 *
 * On the demo it was a description card, because the demo's database is wiped nightly. The owner's
 * ruling of 24 September: the builder works in the demo — the demo fills the report tables, and a
 * visitor who can only read about the tool cannot try it. The demo login is the one that mattered,
 * so it is the one this renders with.
 *
 * The ruling was made on the Reports page's builder tab. Insights replaced that page (the
 * designer's brief of 25 September 2026) and the builder has an address of its own, so this renders
 * what `/insights/builder` renders.
 */
import { renderWithI18n as render, screen } from "@/test/render";
import { describe, expect, it, vi } from "vitest";

vi.mock("next/navigation", () => ({
  usePathname: () => "/insights/builder",
  useRouter: () => ({ replace: vi.fn(), push: vi.fn(), prefetch: vi.fn() }),
  useSearchParams: () => new URLSearchParams(""),
}));

vi.mock("@/hooks/use-api", () => ({
  useTransactionsDateRange: vi.fn(() => ({
    data: { earliest: "2024-01-15", latest: "2026-05-15" },
  })),
  useSystemConfig: vi.fn(() => ({ data: { salary_cycle_enabled: false } })),
  useSalaryPeriods: vi.fn(() => ({ data: [] })),
}));

vi.mock("@/lib/auth/context", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/auth/context")>()),
  useAuth: () => ({ status: { demo_instance: true } }),
}));

vi.mock("@/components/reports/builder/report-builder-studio", () => ({
  ReportBuilderStudio: () => <div data-testid="the-studio" />,
}));

import { InsightsBuilder } from "./insights-builder";

describe("the builder on the demo (#1360)", () => {
  it("opens the builder itself", () => {
    render(<InsightsBuilder />);
    expect(screen.getByTestId("the-studio")).toBeInTheDocument();
  });
});
