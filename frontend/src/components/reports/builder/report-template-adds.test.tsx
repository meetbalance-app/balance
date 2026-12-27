/**
 * HER §25, AND THE ONE PLACE IN THIS SCREEN WHERE WORK DISAPPEARED WITHOUT BEING SEEN TO.
 *
 * "Een sjabloon kiezen terwijl er al inhoud staat: hij komt erachter, nooit in de plaats.
 * Vervangen zou de enige actie in dit scherm zijn die werk weggooit dat je niet zag verdwijnen.
 * Zweven over een sjabloonrij tekent de invoeglijn ná de laatste pagina met `Hier komen 3
 * pagina's`; na het toevoegen springt het canvas naar de eerste nieuwe pagina en zegt de pil
 * *Sjabloon toegevoegd · 3 pagina's · Ongedaan maken*."
 *
 * MEASURED BEFORE THIS EXISTED (round 19, B7): six blocks before, three after. Every workflow run
 * in this project chose a template at some point and each one recorded the replacement as ordinary
 * behaviour — the loss is invisible precisely because the report that remains looks correct.
 *
 * The shelf holds two kinds of row and they are not the same act: one of Balance's fourteen is a
 * TEMPLATE and is added; a report you saved is a REPORT and is opened.
 */
import { beforeAll, beforeEach, describe, expect, it, vi } from "vitest";
import { act } from "react";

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
}

async function settle() {
  await act(async () => {
    await new Promise((resolve) => setTimeout(resolve, 0));
  });
}

const rows = () => Array.from(document.querySelectorAll("article button.w-full.text-left"));
const blocks = () =>
  document.querySelector("[data-paper-stack]")?.querySelectorAll("[data-widget-id]").length ?? 0;

describe("choosing one of Balance's templates", () => {
  it("adds its pages behind the report instead of replacing it", async () => {
    answerAtOnce();
    const view = renderWithI18n(<ReportBuilderStudio />);
    await settle();

    const before = blocks();
    expect(before, "the opening report has blocks to lose").toBeGreaterThan(0);

    await act(async () => {
      (rows()[1] as HTMLElement).click();
      await new Promise((resolve) => setTimeout(resolve, 0));
    });

    expect(blocks(), "nothing that was on the paper left it").toBeGreaterThan(before);
    view.unmount();
  });

  it("says what it did, and offers the way back", async () => {
    answerAtOnce();
    const view = renderWithI18n(<ReportBuilderStudio />);
    await settle();
    const before = blocks();

    await act(async () => {
      (rows()[1] as HTMLElement).click();
      await new Promise((resolve) => setTimeout(resolve, 0));
    });

    /* HER PILL. The app's own undo bar is that pill (R14), so this is one component rather than a
       second one that looks like it. What matters here is that SOMETHING said it: the measured
       defect was a canvas that changed by five blocks in silence. */
    const pill = document.body.textContent ?? "";
    expect(pill, "the pill names what came in").toMatch(/added/i);
    const undo = Array.from(document.querySelectorAll("button")).find((b) =>
      /^undo$/i.test((b.textContent ?? "").trim()),
    );
    expect(undo, "and offers the way back").toBeTruthy();

    await act(async () => {
      (undo as HTMLButtonElement).click();
      await new Promise((resolve) => setTimeout(resolve, 0));
    });
    expect(blocks(), "which puts the report back as it was").toBe(before);
    view.unmount();
  });

  it("keeps every block's id unique, or two blocks answer to one name", async () => {
    answerAtOnce();
    const view = renderWithI18n(<ReportBuilderStudio />);
    await settle();
    await act(async () => {
      (rows()[1] as HTMLElement).click();
      await new Promise((resolve) => setTimeout(resolve, 0));
    });

    /* EVERY ONE OF BALANCE'S FOURTEEN NUMBERS ITS BLOCKS FROM w1, so appending any of them to any
       other would give two blocks the same name — and the resolved answers are joined to the
       config BY that name. A duplicate here is a block drawing another block's figures. */
    const ids = Array.from(
      document.querySelector("[data-paper-stack]")?.querySelectorAll("[data-widget-id]") ?? [],
    ).map((el) => el.getAttribute("data-widget-id"));
    expect(new Set(ids).size, "no two blocks share an id").toBe(ids.length);
    view.unmount();
  });
});
