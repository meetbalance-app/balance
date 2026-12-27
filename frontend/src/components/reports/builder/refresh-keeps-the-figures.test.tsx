/**
 * HER §19 ON A REFRESH THAT FAILS: "de oude cijfers en de oude tijd blijven staan; onder de balk
 * staat `niet bijgewerkt · opnieuw proberen`. Nooit lege blokken."
 *
 * Measured before (the status readers of 13 September, §19 row 7 and TOETS B2): the catch emptied
 * the config, the blocks, the caveat and the time, and put "Genereren mislukt" under the bar — a
 * report a reader had been looking at became a page of refusals because one refresh did not land.
 */
import { act } from "react";
import { beforeAll, beforeEach, describe, expect, it, vi } from "vitest";

import { renderWithI18n } from "@/test/render";
import type { ReportTemplateWidget } from "@/lib/types";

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

async function settle() {
  await act(async () => {
    await new Promise((resolve) => setTimeout(resolve, 0));
  });
}

async function click(el: Element | null | undefined, what: string) {
  if (!el) throw new Error(`no control to click: ${what}`);
  await act(async () => {
    (el as HTMLElement).click();
    await Promise.resolve();
  });
}

function figuresOnThePaper(): number {
  // Every block that answered draws figures; a refused or emptied one draws a notice instead.
  return document.querySelectorAll("[data-paper-page] [data-widget-id] .num").length;
}

describe("a refresh that fails leaves the report as it was", () => {
  it("keeps the figures and the time, and says `niet bijgewerkt · opnieuw proberen` under the bar", async () => {
    /* THE GALLERY ASKS TOO — the library's thumbnails resolve through the same mutation — so the
       failure is armed by hand right before Bijwerken rather than counted from the start. */
    let failNext = false;
    let calls = 0;
    const mutateAsync = vi.fn(
      async (payload: { config_json: { widgets: ReportTemplateWidget[] } }) => {
        calls += 1;
        if (failNext) {
          failNext = false;
          throw new Error("backend went away");
        }
        return {
          template_id: "t1",
          generated_at: "2026-09-13T08:00:00Z",
          warnings: [],
          fx_estimate_currencies: [],
          resolved_widgets: payload.config_json.widgets.map((w) => ({
            widget_id: w.id,
            widget_type: w.type,
            datasource_key: w.datasource?.key ?? "",
            dataset: [
              {
                month: "2026-01",
                label: "A",
                category: "A",
                income: 100,
                expense: 60,
                net: 40,
                amount: 100,
              },
              {
                month: "2026-02",
                label: "B",
                category: "B",
                income: 120,
                expense: 70,
                net: 50,
                amount: 120,
              },
            ],
          })),
        };
      },
    );
    vi.mocked(useApi.usePreviewReportTemplate).mockReturnValue({
      isPending: false,
      reset: vi.fn(),
      mutateAsync,
    } as unknown as ReturnType<typeof useApi.usePreviewReportTemplate>);

    const studio = renderWithI18n(<ReportBuilderStudio />);
    await click(document.querySelector("article button.w-full.text-left"), "the first preset");
    await settle();
    const before = figuresOnThePaper();
    expect(before, "the first answer drew figures — or nothing below is measured").toBeGreaterThan(
      0,
    );
    expect(document.querySelector("[data-refresh-failed]")).toBeNull();

    // BIJWERKEN, and the backend goes away.
    const update = Array.from(document.querySelectorAll("button")).find((b) =>
      /bijwerken|update/i.test(b.textContent ?? ""),
    );
    const asked = calls;
    failNext = true;
    await click(update, "the Bijwerken button");
    await settle();
    expect(calls).toBe(asked + 1);
    expect(failNext, "the failing answer was the refresh's").toBe(false);

    expect(figuresOnThePaper(), "the old figures stay on the paper").toBe(before);
    const line = document.querySelector("[data-refresh-failed]");
    expect(line?.textContent).toMatch(/niet bijgewerkt|not updated/);
    expect(line?.textContent).toMatch(/opnieuw proberen|try again/i);
    expect(document.body.textContent).not.toMatch(/Genereren mislukt/);

    // THE RETRY IS THE ACT ITSELF: one click asks again, and a landed answer takes the line away.
    await click(line?.querySelector("button"), "the retry");
    await settle();
    expect(calls).toBe(asked + 2);
    expect(document.querySelector("[data-refresh-failed]")).toBeNull();
    expect(figuresOnThePaper()).toBe(before);
    studio.unmount();
  });
});
