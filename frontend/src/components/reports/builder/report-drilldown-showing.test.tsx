/**
 * The drilldown says how many of the matching rows it shows (#788 rule 48).
 *
 * The backend counts the whole population and serves a page of it
 * (`test_report_drilldown_count.py`); the panel's line — "showing N of M" — was rendered by no
 * test, because the panel opens on a chart click that jsdom cannot make. It also opens on a
 * `drilldownRequest`, which is how the canvas asks the pane since #694, and a request is a prop.
 */
import { beforeAll, describe, expect, it, vi } from "vitest";

import { renderWithI18n } from "@/test/render";
import type { ReportResolvedWidget, ReportTemplateConfig, ReportTemplateWidget } from "@/lib/types";

/** Typed with its argument, so the call the pane makes can be read back off the mock. */
const drilldown = vi.fn<(request: unknown) => Promise<{ rows: object[]; total_rows: number }>>(
  async () => ({
    rows: [
      { id: "t1", booking_date: "2026-01-04", amount: -1200, category_name: "Rent" },
      { id: "t2", booking_date: "2026-02-04", amount: -1200, category_name: "Rent" },
    ],
    total_rows: 1412,
  }),
);

vi.mock("@/hooks/use-api", async (importOriginal) => {
  const stub = () => ({
    data: undefined,
    isLoading: false,
    isPending: false,
    isError: false,
    error: null,
    mutate: vi.fn(),
    mutateAsync: vi.fn(async () => ({})),
    reset: vi.fn(),
    refetch: vi.fn(),
  });
  const actual = (await importOriginal()) as Record<string, unknown>;
  const mocked = Object.fromEntries(Object.keys(actual).map((n) => [n, vi.fn(stub)]));
  mocked.useReportDrilldown = vi.fn(() => ({
    ...stub(),
    mutateAsync: drilldown,
  })) as unknown as (typeof mocked)[string];
  return mocked;
});

import { RenderPreviewPane } from "./render-preview-pane";

beforeAll(() => {
  globalThis.ResizeObserver = class {
    observe() {}
    unobserve() {}
    disconnect() {}
  } as unknown as typeof ResizeObserver;
});

const WIDGET: ReportTemplateWidget = {
  id: "w1",
  type: "bar",
  datasource: {
    key: "cashflow_by_category",
    dimensions: ["category"],
    metrics: ["expense"],
    filters: {},
  },
  style: { title: "Per category" },
};
const CONFIG: ReportTemplateConfig = {
  layout: [{ widgetId: "w1", x: 0, y: 0, w: 12, h: 4 }],
  widgets: [WIDGET],
};
const RESOLVED: ReportResolvedWidget[] = [
  {
    widget_id: "w1",
    widget_type: "bar",
    datasource_key: "cashflow_by_category",
    dataset: [{ category: "Rent", expense: 14400 }],
    total_rows: 1,
    drilldown_supported: true,
  } as unknown as ReportResolvedWidget,
];

describe("the drilldown panel's line", () => {
  it("says how many rows it shows of how many the datasource held — the population, not the page", async () => {
    const noop = () => {};
    const view = renderWithI18n(
      <RenderPreviewPane
        fromDate="2026-01-01"
        toDate="2026-03-31"
        onGenerate={noop}
        onUpdate={noop}
        isUpdating={false}
        onDownloadPdf={noop}
        onDownloadXlsx={noop}
        onSharePdf={async () => {}}
        onSaveAsNewReport={noop}
        onSaveAsTemplate={noop}
        onArchive={noop}
        onRecurring={noop}
        onDeleteReport={null}
        isSystemReport={false}
        isDownloadingPdf={false}
        isDownloadingXlsx={false}
        isSharingPdf={false}
        shareNotice={null}
        error={null}
        generatedConfig={CONFIG}
        generatedWidgets={RESOLVED}
        drilldownRequest={{ widget: WIDGET, row: { category: "Rent" } }}
      />,
    );

    const line = await view.findByText(/showing 2 of 1,412/);
    expect(line, "two rows delivered, 1,412 in the population").toBeTruthy();
    expect(drilldown).toHaveBeenCalledTimes(1);
    const asked = drilldown.mock.calls[0]?.[0] as
      { selected_row?: unknown; limit?: number } | undefined;
    expect(asked?.selected_row, "the clicked row is the question").toEqual({ category: "Rent" });
    expect(asked?.limit, "and the page size is the page's, not the population's").toBe(200);
    view.unmount();
  });

  it("asks under the report's own filter, the one its figures were drawn under (#2825, RPT-8)", async () => {
    drilldown.mockClear();
    const noop = () => {};
    const filtered: ReportTemplateConfig = {
      ...CONFIG,
      filters: { exclude_account_ids: ["acc_business"], exclude_category_ids: [] },
    };
    const view = renderWithI18n(
      <RenderPreviewPane
        fromDate="2026-01-01"
        toDate="2026-03-31"
        onGenerate={noop}
        onUpdate={noop}
        isUpdating={false}
        onDownloadPdf={noop}
        onDownloadXlsx={noop}
        onSharePdf={async () => {}}
        onSaveAsNewReport={noop}
        onSaveAsTemplate={noop}
        onArchive={noop}
        onRecurring={noop}
        onDeleteReport={null}
        isSystemReport={false}
        isDownloadingPdf={false}
        isDownloadingXlsx={false}
        isSharingPdf={false}
        shareNotice={null}
        error={null}
        generatedConfig={filtered}
        generatedWidgets={RESOLVED}
        drilldownRequest={{ widget: WIDGET, row: { category: "Rent" } }}
      />,
    );

    await view.findByText(/showing 2 of 1,412/);
    const asked = drilldown.mock.calls[0]?.[0] as { report_filter?: unknown } | undefined;
    expect(asked?.report_filter).toEqual({
      exclude_account_ids: ["acc_business"],
      exclude_category_ids: [],
    });
    view.unmount();
  });
});
