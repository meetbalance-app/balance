/**
 * One export, one name.
 *
 * WHAT WENT WRONG. The name of a single export was computed four times in one file, and two of the
 * four disagreed. The two anchors carried the period; the two request payloads did not. So the same
 * PDF left as `Balance — Household cashflow — 2026-08-01–2026-08-28.pdf` on the reader's disk,
 * arrived at the server as `household-cashflow`, and was filed in the vault as
 * `Balance_Report_2026-08-28.pdf` under a row labelled only "Household cashflow" — seven exports of
 * one template on one day were seven identical rows.
 *
 * WHAT IS ASSERTED IS THE AGREEMENT, not the string. What the file is called is a design decision;
 * that the file, the request and the shelf agree about it is a correctness one, and it is the half
 * that broke. The server slugs the request's `file_name` for its `Content-Disposition` and stores
 * it verbatim as the archive's title, so this one string decides all three.
 */
import { beforeAll, beforeEach, describe, expect, it, vi } from "vitest";

import { downloadSafeName } from "@/lib/download-blob";
import { act } from "react";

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

const exported: { file_name?: string }[] = [];
vi.mock("@/lib/api", async (importOriginal) => {
  const actual = (await importOriginal()) as { api: Record<string, unknown> };
  return {
    ...actual,
    api: {
      ...actual.api,
      reports: {
        ...(actual.api.reports as Record<string, unknown>),
        exportPdf: vi.fn(async (payload: { file_name?: string }) => {
          exported.push(payload);
          return new Blob(["%PDF-1.4"], { type: "application/pdf" });
        }),
      },
    },
  };
});

import { renderWithI18n } from "@/test/render";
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
  // jsdom has no object URLs and no navigation; the anchor only has to be reachable.
  globalThis.URL.createObjectURL = vi.fn(() => "blob:report");
  globalThis.URL.revokeObjectURL = vi.fn();
});

function resolveEveryWidget() {
  vi.mocked(useApi.usePreviewReportTemplate).mockReturnValue({
    isPending: false,
    reset: vi.fn(),
    mutateAsync: vi.fn(
      async (payload: {
        config_json: { widgets: { id: string; type: string; datasource: { key: string } }[] };
      }) => ({
        template_id: "t1",
        generated_at: "2026-08-26T12:00:00Z",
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
            from_date: "2026-01-01",
            to_date: "2026-01-31",
          },
          dataset: [{ month: "2026-01", income: 100, expenses: 60, net: 40 }],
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

describe("exporting a report", () => {
  it("gives the file, the request and the shelf the same name", async () => {
    exported.length = 0;
    resolveEveryWidget();
    const view = renderWithI18n(<ReportBuilderStudio />);
    for (let i = 0; i < 6; i += 1) await settle();

    /* The anchor is created, clicked and removed inside the handler, so it is caught on its way
       out rather than looked for afterwards. */
    const names: (string | null)[] = [];
    const realClick = HTMLAnchorElement.prototype.click;
    HTMLAnchorElement.prototype.click = function (this: HTMLAnchorElement) {
      if (this.hasAttribute("download")) names.push(this.getAttribute("download"));
    };

    const button = Array.from(document.querySelectorAll("button")).find(
      (b) => (b.textContent ?? "").trim() === "PDF",
    );
    expect(button, "the export control must be on the page").toBeTruthy();
    await act(async () => {
      (button as HTMLButtonElement).click();
      await new Promise((resolve) => setTimeout(resolve, 0));
    });
    for (let i = 0; i < 2; i += 1) await settle();

    /* PDF NOW ASKS FIRST (her section 13), so the export is two gestures rather than one. The name
       the dialog opens on is the same string this test is about, which is worth asserting on the
       way past: if the field seeded from something else, the file on disk and the shelf's label
       would part company at the point a reader can edit either. */
    const field = document.querySelector<HTMLInputElement>('[aria-label="File name"]');
    expect(field, "the PDF button opens her dialog").toBeTruthy();
    const offered = field?.value ?? "";
    expect(offered, "and it opens on the report's own name").toMatch(/\d{4}-\d{2}-\d{2}/);

    const save = document.querySelector<HTMLButtonElement>("[data-export-save]");
    expect(save, "the dialog carries the control that performs it").toBeTruthy();
    await act(async () => {
      save?.click();
      await new Promise((resolve) => setTimeout(resolve, 0));
    });
    for (let i = 0; i < 4; i += 1) await settle();
    HTMLAnchorElement.prototype.click = realClick;

    expect(exported.length, "the export reached the server").toBe(1);
    expect(names.length, "and the browser was handed a file to save").toBe(1);

    const requested = exported[0]?.file_name ?? "";
    expect(requested, "the request carries a name at all").not.toBe("");
    /* THE FILE ON DISK IS WHAT THE SERVER WOULD CALL IT, which is the same agreement one step more
       honestly stated. This used to compare the anchor's `download` against the RAW request name,
       and that comparison was never true of a real browser: measured on 2 September in three of
       them, including a headed Chromium in a real window, one non-ASCII character in the attribute
       costs the WHOLE name and the file arrives called `download`. So the raw string was the one
       name that could not land.

       Both ends now slug, by the same rule — `downloadSafeName` here,
       `_safe_download_filename` → `slug_download_name` on the server, which is what writes the
       `Content-Disposition`. The invariant this file exists for is unchanged and is now checkable:
       the file, the request and the shelf are one string, and the two that a browser has to carry
       are spelled the way a browser can carry them. */
    expect(
      names[0],
      "the file on disk is the name the server was given, slugged as it slugs it",
    ).toBe(downloadSafeName(`${requested}.pdf`));
    /* THE PERIOD IS THE POINT. Two runs of one report differ by nothing else, and the vault labels
       its rows with exactly this string. */
    expect(requested, "and that name says which period it covers").toMatch(/\d{4}-\d{2}-\d{2}/);
    expect(requested, "the name the dialog offered is the name that was used").toBe(offered);
    view.unmount();
  });
});
