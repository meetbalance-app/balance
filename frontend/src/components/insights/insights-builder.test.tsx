/**
 * The report builder on its own address (her brief of 25 September 2026, §11).
 *
 * It was the fifth tab of Reports; Insights replaced the other four and the builder did not change.
 * What this page adds is small and each piece carries something: the archive opens directly
 * (Insights' *Archief*), the way back stands where the tab row stood, the reports help stays
 * reachable, and the period the accounts panel reads is still published — the Reports page
 * published it on the builder tab too.
 */
import { fireEvent, renderWithI18n as render, screen } from "@/test/render";
import { afterAll, beforeAll, describe, expect, it, vi } from "vitest";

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

/* The studio has tests of its own; here it only has to say which view it was asked to open on. */
vi.mock("@/components/reports/builder/report-builder-studio", async () => {
  const { useEffect, useState } = await import("react");
  return {
    ReportBuilderStudio: ({
      initialView,
      onViewChange,
    }: {
      initialView?: "builder" | "archive";
      onViewChange?: (view: "builder" | "archive") => void;
    }) => {
      const [view, setView] = useState(initialView ?? "builder");
      useEffect(() => onViewChange?.(view), [view, onViewChange]);
      return (
        <div data-testid="the-studio" data-view={initialView ?? "builder"}>
          {view === "archive" && (
            <button aria-label="← Report builder" onClick={() => setView("builder")} />
          )}
        </div>
      );
    },
  };
});

import { useScreenPeriod } from "@/lib/screen-period";
import { InsightsBuilder } from "./insights-builder";

/** What the accounts panel would read while the builder is on screen. */
function PublishedPeriod() {
  const period = useScreenPeriod();
  return (
    <output data-testid="published">
      {period ? `${period.from_date}..${period.to_date}` : "nothing"}
    </output>
  );
}

describe("the report builder at /insights/builder", () => {
  beforeAll(() => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    vi.setSystemTime(new Date("2026-05-15T12:00:00"));
  });
  afterAll(() => {
    vi.useRealTimers();
  });

  it("opens the builder, and the archive when the address asks for it", () => {
    const { unmount } = render(<InsightsBuilder />);
    expect(screen.getByTestId("the-studio").dataset.view).toBe("builder");
    unmount();
    render(<InsightsBuilder view="archive" />);
    expect(screen.getByTestId("the-studio").dataset.view).toBe("archive");
  });

  it("leads back to Insights from where the tab row stood", () => {
    render(<InsightsBuilder />);
    expect(screen.getByRole("link", { name: "Back to Insights" })).toHaveAttribute(
      "href",
      "/insights",
    );
  });

  it("shows one way back in the archive, the studio's own, and Insights' again on the builder", () => {
    render(<InsightsBuilder view="archive" />);
    expect(screen.queryByRole("link", { name: "Back to Insights" })).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "← Report builder" }));
    expect(screen.getByRole("link", { name: "Back to Insights" })).toBeInTheDocument();
  });

  it("keeps the reports help under the builder until Insights has its own", () => {
    render(<InsightsBuilder />);
    expect(document.querySelector('a[href="/help?p=reports"]')).not.toBeNull();
  });

  it("publishes the period the Reports page published on its builder tab", () => {
    render(
      <>
        <InsightsBuilder />
        <PublishedPeriod />
      </>,
    );
    expect(screen.getByTestId("published")).toHaveTextContent("2026-01-01..2026-05-15");
  });
});
