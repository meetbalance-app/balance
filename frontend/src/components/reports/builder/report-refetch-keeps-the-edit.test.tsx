/**
 * AN EDIT MADE WHILE A SAVE IS IN FLIGHT SURVIVES THE ANSWER (#2537).
 *
 * Every autosave PATCH invalidates the template list, so a GET follows it. The studio replaced
 * every saved report in its state with the server's copy on that refetch, and the open one with the
 * PATCH's own answer, so a change made while either was in the air vanished from the canvas. The
 * autosave records what it SENT as saved, so the canvas matched it again and the change was never
 * sent at all (`report-chain.spec.ts:533` failed this way in CI, #2138).
 *
 * The scenario is the issue's: change A goes out, change B is made while A's PATCH is unanswered,
 * the PATCH answers with A and the GET after it brings A. B must stay on the canvas and go out with
 * the next autosave. A report without unsaved changes still takes the server's copy.
 */
import { act } from "react";
import { beforeAll, beforeEach, describe, expect, it, vi } from "vitest";

import { renderWithI18n } from "@/test/render";
import type { ReportTemplateRecord } from "@/lib/types";

vi.mock("@/lib/api", async (importOriginal) => {
  const actual = (await importOriginal()) as { api: { reports: Record<string, unknown> } };
  return {
    ...actual,
    api: {
      ...actual.api,
      reports: {
        ...actual.api.reports,
        closeTemplateVersion: vi.fn(async () => ({})),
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

/** Longer than the autosave's 800 ms debounce, so the save that was due has gone out. */
const PAST_THE_DEBOUNCE_MS = 1_000;

function saved(
  id: string,
  name: string,
  extra: Record<string, unknown> = {},
  updatedAt = "2026-09-01T08:00:00Z",
): ReportTemplateRecord {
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
      ...extra,
    } as unknown as ReportTemplateRecord["config_json"],
    is_system: false,
    is_favorite: false,
    created_at: "2026-09-01T08:00:00Z",
    updated_at: updatedAt,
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

/** The template list as the query hands it out; replacing it is a refetch landing. */
let templatesAnswer: { data: ReportTemplateRecord[] };
function serveTemplates(data: ReportTemplateRecord[]) {
  templatesAnswer = { data };
}

type Sent = { name: string; config_json: Record<string, unknown> };
const sent: Sent[] = [];
/** Held open, so the test decides when a PATCH answers — the subject is the edit made meanwhile. */
const answer: (() => void)[] = [];

function patchLater() {
  sent.length = 0;
  answer.length = 0;
  vi.mocked(useApi.useUpdateReportTemplate).mockReturnValue({
    isPending: false,
    reset: vi.fn(),
    mutateAsync: vi.fn(async ({ templateId, body }: { templateId: string; body: Sent }) => {
      sent.push(body);
      await new Promise<void>((resolve) => answer.push(resolve));
      // The server stores what it was sent and answers with it.
      return {
        ...saved(templateId, body.name),
        config_json: body.config_json,
        updated_at: "2026-09-01T09:00:00Z",
      };
    }),
  } as unknown as ReturnType<typeof useApi.useUpdateReportTemplate>);
}

async function wait(ms: number) {
  await act(async () => {
    await new Promise((resolve) => setTimeout(resolve, ms));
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
const coverChip = () => document.querySelector("[data-cover-chip]") as HTMLButtonElement | null;
const coverShown = () => coverChip()?.getAttribute("aria-pressed") === "true";

beforeEach(() => {
  answerAtOnce();
  patchLater();
  vi.mocked(useApi.useReportTemplates).mockImplementation(
    () => templatesAnswer as unknown as ReturnType<typeof useApi.useReportTemplates>,
  );
});

describe("a template refetch while the open report has an unsaved change", () => {
  it("keeps the change on the canvas and saves it with the next autosave", async () => {
    serveTemplates([saved("rpt_x", "Report X")]);
    const view = renderWithI18n(<ReportBuilderStudio />);
    await wait(0);
    await click(rowNamed("Report X"), "the saved report X");
    await wait(0);
    const before = coverShown();

    // Change A, and its autosave goes out.
    await click(coverChip(), "the cover chip (change A)");
    await wait(PAST_THE_DEBOUNCE_MS);
    expect(sent.length, "change A's PATCH is in flight").toBe(1);
    expect(sent[0]!.config_json.cover).toBe(!before);

    // Change B while that PATCH is unanswered.
    await click(coverChip(), "the cover chip (change B)");
    expect(coverShown()).toBe(before);

    // The PATCH answers with A, and the GET its invalidation starts brings A too.
    await act(async () => {
      answer.shift()!();
      await new Promise((resolve) => setTimeout(resolve, 0));
    });
    serveTemplates([saved("rpt_x", "Report X", { cover: !before }, "2026-09-01T09:00:00Z")]);
    view.rerender(<ReportBuilderStudio />);
    await wait(0);

    expect(coverShown(), "change B is still on the canvas").toBe(before);
    await wait(PAST_THE_DEBOUNCE_MS);
    expect(sent.length, "change B went out with the next autosave").toBe(2);
    expect(sent[1]!.config_json.cover).toBe(before);

    await act(async () => {
      answer.shift()?.();
      await new Promise((resolve) => setTimeout(resolve, 0));
    });
    view.unmount();
  });

  it("still gives every report without an unsaved change the server's copy", async () => {
    serveTemplates([saved("rpt_x", "Report X"), saved("rpt_y", "Report Y")]);
    const view = renderWithI18n(<ReportBuilderStudio />);
    await wait(0);
    await click(rowNamed("Report X"), "the saved report X");
    await wait(0);
    const before = coverShown();

    // Both change on the server (a restored version, another window): nothing here is unsaved.
    serveTemplates([
      saved("rpt_x", "Report X", { cover: !before }, "2026-09-01T09:00:00Z"),
      saved("rpt_y", "Report Y, renamed", {}, "2026-09-01T09:00:00Z"),
    ]);
    view.rerender(<ReportBuilderStudio />);
    await wait(0);

    expect(coverShown(), "the open report takes the server's copy").toBe(!before);
    await click(document.querySelector('[data-library-section="templates"]'), "the chooser");
    expect(rowNamed("Report Y, renamed"), "the other report takes it too").toBeDefined();
    view.unmount();
  });
});
