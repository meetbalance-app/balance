/**
 * PAPER AND COVER ARE PROPERTIES OF THE REPORT (her §4, §13), so they are SAVED with it.
 *
 * Measured 14 September 2026 (status, slices 1, 3, 8, 9): the studio kept both in its own
 * state, so a reader who chose Letter or switched the cover off lost it on the next visit,
 * *Opslaan als nieuw* did not carry it, and a scheduled send printed A4 with a cover regardless.
 * The one test here is the whole path: the reader answers on the canvas, presses "save now", and
 * the report the server receives carries the answer.
 */
import { beforeAll, beforeEach, describe, expect, it, vi } from "vitest";
import { act } from "@testing-library/react";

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
    "/api/v1/reports/templates/rpt_saved/lease": NO_ANSWER,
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

async function settle() {
  await act(async () => {
    await new Promise((resolve) => setTimeout(resolve, 0));
  });
}

describe("the cover's answer is saved with the report", () => {
  it("sends `cover` in config_json when the reader saves after switching the cover", async () => {
    vi.mocked(useApi.usePreviewReportTemplate).mockReturnValue({
      isPending: false,
      reset: vi.fn(),
      mutateAsync: vi.fn(async (payload: Ask) => ({
        template_id: "t1",
        generated_at: "2026-08-26T12:00:00Z",
        warnings: [],
        resolved_widgets: payload.config_json.widgets.map((w) => ({
          widget_id: w.id,
          widget_type: w.type,
          datasource_key: w.datasource.key,
          dataset: [{ month: "2026-01", income: 100, expenses: 60, net: 40 }],
        })),
      })),
    } as unknown as ReturnType<typeof useApi.usePreviewReportTemplate>);
    const create = vi.fn(async (payload: { config_json: Record<string, unknown> }) => ({
      id: "rpt_saved",
      name: "Saved",
      description: null,
      category: "builder",
      config_json: payload.config_json,
      created_at: "2026-09-14T06:00:00Z",
      updated_at: "2026-09-14T06:00:00Z",
    }));
    vi.mocked(useApi.useCreateReportTemplate).mockReturnValue({
      isPending: false,
      reset: vi.fn(),
      mutateAsync: create,
    } as unknown as ReturnType<typeof useApi.useCreateReportTemplate>);

    renderWithI18n(<ReportBuilderStudio />);
    await settle();

    const chip = document.querySelector("[data-cover-chip]") as HTMLButtonElement | null;
    expect(chip, "the cover chip stands above the stack").not.toBeNull();
    const before = chip!.getAttribute("aria-pressed") === "true";
    await act(async () => {
      chip!.click();
      await new Promise((resolve) => setTimeout(resolve, 0));
    });
    expect(chip!.getAttribute("aria-pressed")).toBe(before ? "false" : "true");

    const saveNow = document.querySelector("[data-save-now]") as HTMLButtonElement | null;
    expect(saveNow, "a new report offers `save now` (owner, 2 September)").not.toBeNull();
    await act(async () => {
      saveNow!.click();
      await new Promise((resolve) => setTimeout(resolve, 0));
    });

    expect(create).toHaveBeenCalledTimes(1);
    const sent = create.mock.calls[0]![0].config_json;
    // The answer travels: the config the server receives says what the canvas showed.
    expect(sent.cover).toBe(!before);
    // And paper, unchosen, is absent — A4 is the default, not a stored choice.
    expect(sent.paper).toBeUndefined();
  });
});
