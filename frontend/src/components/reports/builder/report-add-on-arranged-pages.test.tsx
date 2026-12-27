/**
 * A BLOCK ADDED AFTER THE READER ARRANGED THE PAGES STANDS ON A SHEET.
 *
 * Measured 13 September (status readers, §7 row 86): once `config.pages` is explicit — after a
 * template was added, a page inserted or a block moved — the paper draws only the ids in the
 * assignment, and `addWidget` / `duplicateSelected` put the new block in `widgets` and `layout`
 * and on no sheet. The shelf counted it; nothing drew it; the page controls could not reach it.
 */
import { act } from "react";
import { fireEvent } from "@testing-library/react";
import { beforeAll, beforeEach, describe, expect, it, vi } from "vitest";

import { renderWithI18n } from "@/test/render";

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
});

type Ask = {
  config_json: { widgets: { id: string; type: string; datasource: { key: string } }[] };
};

function answerAtOnce() {
  vi.mocked(useApi.usePreviewReportTemplate).mockReturnValue({
    isPending: false,
    reset: vi.fn(),
    mutateAsync: vi.fn(async (payload: Ask) => ({
      template_id: "t1",
      generated_at: "2026-09-13T12:00:00Z",
      warnings: [],
      resolved_widgets: payload.config_json.widgets.map((w) => ({
        widget_id: w.id,
        widget_type: w.type,
        datasource_key: w.datasource.key,
        dataset: [{ month: "2026-01", income: 100, expenses: 60, net: 40 }],
      })),
    })),
  } as unknown as ReturnType<typeof useApi.usePreviewReportTemplate>);
}

async function settle() {
  await act(async () => {
    await new Promise((resolve) => setTimeout(resolve, 0));
  });
}

async function click(el: Element | null | undefined, what: string) {
  if (!el) throw new Error(`no control to click: ${what}`);
  await act(async () => {
    (el as HTMLElement).click();
    await new Promise((resolve) => setTimeout(resolve, 0));
  });
}

const rows = () => Array.from(document.querySelectorAll("article button.w-full.text-left"));
const blocks = () =>
  document.querySelector("[data-paper-stack]")?.querySelectorAll("[data-widget-id]").length ?? 0;

async function arrangeThePages() {
  // Adding a template turns the flow into an explicit assignment.
  await click(rows()[1], "the second shelf row");
  await settle();
}

describe("adding to a report whose pages are arranged", () => {
  it("draws a block added from the palette", async () => {
    answerAtOnce();
    const view = renderWithI18n(<ReportBuilderStudio />);
    await settle();
    await arrangeThePages();
    const before = blocks();
    expect(before).toBeGreaterThan(0);
    await click(document.querySelector('[data-add-widget="table"]'), "a palette add");
    await settle();
    expect(blocks(), "the new block is drawn on the paper").toBe(before + 1);
    view.unmount();
  });

  it("draws a duplicated block, directly behind its original", async () => {
    answerAtOnce();
    const view = renderWithI18n(<ReportBuilderStudio />);
    await settle();
    await arrangeThePages();
    const before = blocks();
    const first = document.querySelector("[data-paper-stack] [data-widget-id]") as HTMLElement;
    const firstId = first.getAttribute("data-widget-id");
    await click(first, "the first block");
    await act(async () => {
      fireEvent.keyDown(window, { key: "d", metaKey: true });
      await new Promise((resolve) => setTimeout(resolve, 0));
    });
    await settle();
    expect(blocks(), "the copy is drawn on the paper").toBe(before + 1);
    const drawn = Array.from(document.querySelectorAll("[data-paper-stack] [data-widget-id]")).map(
      (el) => el.getAttribute("data-widget-id"),
    );
    expect(drawn.indexOf(firstId), "the original still leads").toBe(0);
    expect(drawn[1], "and the copy stands directly behind it").not.toBe(firstId);
    view.unmount();
  });
});
