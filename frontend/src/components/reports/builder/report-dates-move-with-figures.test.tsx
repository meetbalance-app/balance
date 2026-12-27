/**
 * Rule 38 — the dates move when the figures do.
 *
 * The window printed on the sheet is the window its figures were resolved for, never the one the
 * reader has just chosen while the old figures still stand. `generateReport` writes `fromDate` and
 * `toDate` only AFTER the resolve has landed; with those two writes above the await, every period
 * change showed last period's numbers under this period's dates — no spinner, no error, nothing to
 * tell it from a finished report. Held with the answer parked, which is the only moment it shows.
 */
import { beforeAll, beforeEach, describe, expect, it, vi } from "vitest";
import { act } from "react";

import { renderWithI18n } from "@/test/render";
import { formatMonthLabel, formatPaperPeriod } from "@/lib/utils";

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
  from_date: string;
  to_date: string;
};

const asks: Ask[] = [];
/** Held open so the test decides WHEN an answer lands — the rule is only visible in between. */
let release: (() => void)[] = [];

function answerLater() {
  asks.length = 0;
  release = [];
  vi.mocked(useApi.usePreviewReportTemplate).mockReturnValue({
    isPending: false,
    reset: vi.fn(),
    mutateAsync: vi.fn(async (payload: Ask) => {
      asks.push(payload);
      await new Promise<void>((resolve) => release.push(resolve));
      return {
        template_id: "t1",
        generated_at: "2026-08-26T12:00:00Z",
        warnings: [],
        resolved_widgets: payload.config_json.widgets.map((w) => ({
          widget_id: w.id,
          widget_type: w.type,
          datasource_key: w.datasource.key,
          question: {
            datasource_key: w.datasource.key,
            dimensions: (w.datasource as { dimensions?: string[] }).dimensions ?? [],
            metrics: (w.datasource as { metrics?: string[] }).metrics ?? [],
            filters: (w.datasource as { filters?: Record<string, unknown> }).filters ?? {},
            from_date: payload.from_date,
            to_date: payload.to_date,
          },
          dataset: [{ month: "2026-01", income: 100, expenses: 60, net: 40 }],
        })),
      };
    }),
  } as unknown as ReturnType<typeof useApi.usePreviewReportTemplate>);
}

async function settle() {
  await act(async () => {
    await new Promise((resolve) => setTimeout(resolve, 0));
  });
}

async function click(el: Element | undefined | null, what: string) {
  if (!el) throw new Error(`no control to click: ${what}`);
  await act(async () => {
    (el as HTMLElement).click();
    await Promise.resolve();
  });
}

/** Land every answer currently held open. */
async function land() {
  await act(async () => {
    release.splice(0).forEach((fn) => fn());
    await new Promise((resolve) => setTimeout(resolve, 0));
  });
}

const canvasAsks = () =>
  asks.filter((a) => !a.config_json.widgets.every((w) => w.id.startsWith("gallery__")));

const flat = (text: string | null | undefined) => (text ?? "").replace(/\s+/g, " ").trim();
/** The page-1 head: `Period <window> · compared with … · Source: …` (`ReportHead`). */
const headOf = () => flat(document.querySelector('[data-paper-page="1"] header')?.textContent);
/** THE WINDOW AS THE HEAD STATES IT — with its label, so the comparison window beside it cannot be
 *  read as the period. Measured on 21 September 2026: the opening window was 1 – 21 September, its
 *  comparison the 21 days before, "11 – 31 August", and `not.toContain("1 – 31 August 2026")` found
 *  that inside "11 – 31 August 2026". A calendar coincidence, on the 21st after a 31-day month. */
const periodOf = (window: string) => `Period ${window}`;
/** The window an ask was for, in the sheet's own words — never a date written into the test. */
const windowOf = (ask: Ask) => flat(formatPaperPeriod(ask.from_date, ask.to_date));
const blocksOnPaper = () => document.querySelectorAll("[data-paper-page] [data-widget-id]").length;
/** A block whose answer is for another window is drawn as not resolved (`widgetAnswerState`). */
const unresolvedOnPaper = () =>
  document.querySelectorAll("[data-paper-page] [data-canvas-unresolved]").length;
/** The period control by its own value — the filter button left of it declares `dialog`. */
const periodControl = () =>
  Array.from(document.querySelectorAll("button")).find(
    (b) => b.getAttribute("aria-haspopup") === "true",
  );

describe("the dates move when the figures do", () => {
  it("keeps the resolved window on the sheet while the chosen one is in flight, and moves it once the figures land", async () => {
    answerLater();
    const view = renderWithI18n(<ReportBuilderStudio />);
    await settle();
    /* THE OPENING ANSWER LANDS FIRST. The pane's period effect does not fire until something has
       been resolved, so before this a period change would ask for nothing. */
    await land();
    const opening = canvasAsks()[0];
    if (!opening) throw new Error("the opening resolve did not ask");
    expect(canvasAsks().length, "the opening resolve is the only ask so far").toBe(1);

    /* THE INSTRUMENT: a sheet with a head and answered blocks. Without this, an empty document
       would pass every `not.toContain` below. */
    expect(headOf(), "page 1 has a head").not.toBe("");
    expect(blocksOnPaper(), "the sheet holds blocks").toBeGreaterThan(0);
    expect(unresolvedOnPaper(), "and every block drew the opening answer").toBe(0);
    expect(headOf(), "the head names the resolved window").toContain(periodOf(windowOf(opening)));

    await click(periodControl(), "the period control");
    await settle();
    const previousMonth = Array.from(document.querySelectorAll("button")).find(
      (b) => (b.textContent ?? "").trim() === "Previous month",
    );
    await click(previousMonth, "Previous month");
    await settle();

    expect(canvasAsks().length, "a new window asks for the figures on its own").toBe(2);
    const chosen = canvasAsks()[1];
    if (!chosen) throw new Error("the period change did not ask");
    expect(windowOf(chosen), "the two windows must differ, or this proves nothing").not.toBe(
      windowOf(opening),
    );
    /* THE CONTROL HAS ALREADY MOVED — that is what "the one the reader has just chosen" means. */
    expect(periodControl()?.textContent ?? "", "the control says the chosen month").toContain(
      formatMonthLabel(chosen.from_date.slice(0, 7)),
    );

    /* IN FLIGHT. The figures on the sheet are still the opening window's, so the sheet must still
       say so — and still draw them: with the dates moved early, every block refuses its answer as
       a dataset for another window. Inversion: hoist the two writes above the await. */
    expect(headOf(), "in flight, the head names the window its figures are for").toContain(
      periodOf(windowOf(opening)),
    );
    expect(headOf(), "and not the one just chosen").not.toContain(periodOf(windowOf(chosen)));
    expect(unresolvedOnPaper(), "and the figures under it still stand").toBe(0);

    await land();

    /* LANDED. Inversion: delete the two writes — the half above would pass on its own against a
       function that never moves the dates at all. */
    expect(headOf(), "once the figures land, the dates move too").toContain(
      periodOf(windowOf(chosen)),
    );
    expect(headOf(), "and the window they left is gone").not.toContain(periodOf(windowOf(opening)));
    expect(unresolvedOnPaper(), "and every block drew the answer for the new window").toBe(0);
    view.unmount();
  });
});
