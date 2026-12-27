/**
 * THE WORKBOOK'S NAMES TRAVEL IN THE READER'S LANGUAGE (#1782).
 *
 * The workbook is written on the server from the planner's rows, and every translation in this app
 * lives in the client — so the export sends the words (`labels`). It sent the column heads, the tab
 * names and the empty sentences, and not the names IN the cells: the planner's own (`Income`,
 * `Drawdown`) and the curated categories (`Groceries`) reached a Dutch workbook in English. The
 * export now sends the spelling the sheet prints, only where it differs from what is stored: a
 * category by its id (`category.<id>`) wherever it stands, and a planner's name by its column and
 * name (`cell.<column>.<name>`) — so the reader's own category called "Income" is not given the
 * hub's word.
 */
import { act } from "react";
import { beforeAll, beforeEach, describe, expect, it, vi } from "vitest";

import nl from "@/lib/i18n/messages/nl.json";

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
  return mocked;
});

const exported: { labels?: Record<string, string> }[] = [];
vi.mock("@/lib/api", async (importOriginal) => {
  const actual = (await importOriginal()) as { api: Record<string, unknown> };
  return {
    ...actual,
    api: {
      ...actual.api,
      reports: {
        ...(actual.api.reports as Record<string, unknown>),
        exportXlsx: vi.fn(async (payload: { labels?: Record<string, string> }) => {
          exported.push(payload);
          return new Blob(["PK"], { type: "application/octet-stream" });
        }),
      },
    },
  };
});

import { renderWithI18n, waitFor } from "@/test/render";
import * as useApi from "@/hooks/use-api";
import { ReportBuilderStudio } from "./report-builder-studio";
import { answerFetches, NO_ANSWER } from "@/test/network-brake";

// What its screens fetch beyond this file's mocks, answered by nothing, as in CI (#1907).
beforeEach(() =>
  answerFetches({
    "/api/v1/accounts": NO_ANSWER,
    "/api/v1/categories": NO_ANSWER,
    "/api/v1/region": NO_ANSWER,
  }),
);

beforeAll(() => {
  globalThis.ResizeObserver = class {
    observe() {}
    unobserve() {}
    disconnect() {}
  } as unknown as typeof ResizeObserver;
  globalThis.URL.createObjectURL = vi.fn(() => "blob:report");
  globalThis.URL.revokeObjectURL = vi.fn();
});

/* Every block answers with the same rows: a flow's kinds of name, a category row, a statement line. */
const ROWS = [
  { source: "Income", target: "Groceries", target_category_id: "cat_groceries", amount: 420 },
  { source: "Drawdown", target: "Income", amount: 120 },
  { source: "Income", target: "Vioolles", target_category_id: "c_9f2a", amount: 60 },
  { source: "Income", target: "Income", source_category_id: "c_named_income", amount: 50 },
  { category: "Groceries", category_id: "cat_groceries", amount: 420 },
  { label: "Salary", label_category_id: "cat_salary", kind: "line", amount: 3200 },
];

function resolveEveryWidget() {
  vi.mocked(useApi.usePreviewReportTemplate).mockReturnValue({
    isPending: false,
    reset: vi.fn(),
    mutateAsync: vi.fn(
      async (payload: {
        config_json: { widgets: { id: string; type: string; datasource: { key: string } }[] };
      }) => ({
        template_id: "t1",
        generated_at: "2026-09-01T06:12:00Z",
        warnings: [],
        resolved_widgets: payload.config_json.widgets.map((w) => ({
          widget_id: w.id,
          widget_type: w.type,
          datasource_key: w.datasource.key,
          question: {
            datasource_key: w.datasource.key,
            dimensions: [],
            metrics: [],
            filters: {},
            from_date: "2026-08-01",
            to_date: "2026-08-31",
          },
          dataset: ROWS,
        })),
      }),
    ),
  } as unknown as ReturnType<typeof useApi.usePreviewReportTemplate>);
}

async function settle() {
  await act(async () => {
    await new Promise((resolve) => setTimeout(resolve, 0));
  });
}

/* WAITS FOR THE CONTROL, NOT FOR A NUMBER OF TICKS. The Dutch messages load through a dynamic
   import (messages/index.ts), and under the whole suite six ticks were once not enough: the bar's
   menu was not there yet ("no control to press", the push gate of 5 October 2026). */
async function press(find: () => Element | null | undefined, what: string) {
  const el = await waitFor(
    () => {
      const found = find();
      if (!found) throw new Error(`no control to press: ${what}`);
      return found;
    },
    { timeout: 10_000 },
  );
  await act(async () => {
    (el as HTMLElement).click();
    await new Promise((resolve) => setTimeout(resolve, 0));
  });
}

describe("the Excel export", () => {
  it("sends the Dutch spelling of each name the cells carry", async () => {
    exported.length = 0;
    window.localStorage.setItem("balance.locale", "nl");
    resolveEveryWidget();
    const view = renderWithI18n(<ReportBuilderStudio />);
    for (let i = 0; i < 6; i += 1) await settle();

    const B = nl.reports.builderUi;
    await press(
      () => document.querySelector(`button[aria-label="${B.bar.more}"]`),
      "the bar's menu",
    );
    await press(
      () =>
        Array.from(document.querySelectorAll('[role="menuitem"]')).find(
          (item) => (item.textContent ?? "").trim() === B.downloadExcel,
        ),
      "Excel",
    );
    await press(() => document.querySelector("[data-excel-save]"), "the dialog's download");

    await waitFor(() => expect(exported.length, "the export reached the server").toBe(1), {
      timeout: 10_000,
    });
    const labels = exported[0]?.labels ?? {};
    expect(labels["category.cat_groceries"]).toBe(nl.categoryNames.cat_groceries);
    expect(labels["category.cat_salary"]).toBe(nl.categoryNames.cat_salary);
    expect(labels["cell.source.Income"]).toBe(B.serverLabel.income);
    expect(labels["cell.target.Income"]).toBe(B.serverLabel.income);
    expect(labels["cell.source.Drawdown"]).toBe(B.serverLabel.drawdown);
    // A name the dictionary does not hold stands as stored, and is not sent.
    expect(labels).not.toHaveProperty("category.c_9f2a");
    expect(labels).not.toHaveProperty("category.c_named_income");
    expect(
      Object.keys(labels)
        .filter((key) => key.startsWith("cell."))
        .sort(),
    ).toEqual(["cell.source.Drawdown", "cell.source.Income", "cell.target.Income"]);
    view.unmount();
  });
});
