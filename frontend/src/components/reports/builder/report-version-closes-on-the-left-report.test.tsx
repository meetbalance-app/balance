/**
 * THE STUDIO HALF OF §19's "bij het verlaten van het rapport": the version that closes when a
 * reader switches from saved report X to saved report Y is closed on X.
 *
 * Measured 13 September (status readers, §19 row 9): the closer read `activeTemplateRef` at call
 * time, and by the time the autosave hook called it on leaving, the ref already held Y — the
 * version was closed on the report that was opened. The hook test proves the hook's half; this one
 * proves the id the studio hands the server.
 */
import { act } from "react";
import { fireEvent } from "@testing-library/react";
import { beforeAll, beforeEach, describe, expect, it, vi } from "vitest";

import { renderWithI18n } from "@/test/render";
import type { ReportTemplateRecord } from "@/lib/types";

const closeTemplateVersion = vi.fn(async () => ({}));
vi.mock("@/lib/api", async (importOriginal) => {
  const actual = (await importOriginal()) as { api: { reports: Record<string, unknown> } };
  return {
    ...actual,
    api: {
      ...actual.api,
      reports: {
        ...actual.api.reports,
        closeTemplateVersion: (...args: unknown[]) =>
          (closeTemplateVersion as unknown as (...a: unknown[]) => Promise<unknown>)(...args),
        claimTemplateLease: vi.fn(async () => ({ holder: "me", is_you: true })),
      },
    },
  };
});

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

function saved(id: string, name: string): ReportTemplateRecord {
  const widget = (wid: string) => ({
    id: wid,
    type: "table",
    datasource: { key: "monthly_summary", dimensions: ["month"], metrics: ["net"], filters: {} },
    style: { title: wid },
  });
  return {
    id,
    user_id: 1,
    name,
    description: null,
    category: null,
    config_json: {
      widgets: [widget(`${id}_a`), widget(`${id}_b`)],
      layout: [
        { widgetId: `${id}_a`, x: 0, y: 0, w: 12, h: 4 },
        { widgetId: `${id}_b`, x: 0, y: 4, w: 12, h: 4 },
      ],
    } as unknown as ReportTemplateRecord["config_json"],
    is_system: false,
    is_favorite: false,
    created_at: "2026-09-01T08:00:00Z",
    updated_at: "2026-09-01T08:00:00Z",
  };
}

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

const rowNamed = (name: string) =>
  Array.from(document.querySelectorAll("article button.w-full.text-left")).find((b) =>
    (b.textContent ?? "").includes(name),
  );
const blocks = () =>
  Array.from(
    document.querySelector("[data-paper-stack]")?.querySelectorAll("[data-widget-id]") ?? [],
  );

describe("switching between two saved reports", () => {
  it("closes the version on the report that was left, with that report's id", async () => {
    answerAtOnce();
    vi.mocked(useApi.useReportTemplates).mockReturnValue({
      data: [saved("rpt_x", "Report X"), saved("rpt_y", "Report Y")],
      isLoading: false,
      isError: false,
      error: null,
      refetch: vi.fn(),
    } as unknown as ReturnType<typeof useApi.useReportTemplates>);

    const view = renderWithI18n(<ReportBuilderStudio />);
    await settle();
    await click(rowNamed("Report X"), "the saved report X");
    await settle();
    expect(blocks().length, "X is on the paper").toBe(2);

    // A structural change on X: one block goes.
    await click(blocks()[0], "the first block");
    await act(async () => {
      fireEvent.keyDown(window, { key: "Delete" });
      await new Promise((resolve) => setTimeout(resolve, 0));
    });
    expect(blocks().length).toBe(1);
    expect(closeTemplateVersion, "nothing closes before the leaving").not.toHaveBeenCalled();

    // Then Y is opened (choosing folded the chooser; unfold it first).
    await click(document.querySelector('[data-library-section="templates"]'), "the chooser");
    await click(rowNamed("Report Y"), "the saved report Y");
    await settle();
    const ids = closeTemplateVersion.mock.calls.map((call) => (call as unknown[])[0]);
    expect(ids, "the version closed on X, and on nothing else").toEqual(["rpt_x"]);
    view.unmount();
  });
});
