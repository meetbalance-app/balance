/**
 * HER NALOOP RULING (NALOOPLIJST-bouwer.md, "Ongedaan maken geldt overal"): "toevoegen,
 * verplaatsen, elke instelling in de inspecteur, de periode, het filter en alle pagina-acties.
 * Niet in de stapel: thema, selectie, scrollpositie en Bijwerken."
 *
 * Measured 13 September (status readers, §20 row 41): an inspector setting, the period and the
 * report filter were not on the stack — cmd-Z after any of them did nothing.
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
  from_date: string;
  to_date: string;
  config_json: {
    widgets: { id: string; type: string; datasource: { key: string } }[];
    compare?: boolean;
  };
};

function answerAtOnce() {
  const mutateAsync = vi.fn(async (payload: Ask) => ({
    template_id: "t1",
    generated_at: "2026-09-13T12:00:00Z",
    warnings: [],
    resolved_widgets: payload.config_json.widgets.map((w) => ({
      widget_id: w.id,
      widget_type: w.type,
      datasource_key: w.datasource.key,
      dataset: [{ month: "2026-01", income: 100, expenses: 60, net: 40 }],
    })),
  }));
  vi.mocked(useApi.usePreviewReportTemplate).mockReturnValue({
    isPending: false,
    reset: vi.fn(),
    mutateAsync,
  } as unknown as ReturnType<typeof useApi.usePreviewReportTemplate>);
  return mutateAsync;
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

async function undo() {
  await act(async () => {
    fireEvent.keyDown(window, { key: "z", metaKey: true });
    await new Promise((resolve) => setTimeout(resolve, 0));
  });
}

const blocks = () =>
  Array.from(
    document.querySelector("[data-paper-stack]")?.querySelectorAll("[data-widget-id]") ?? [],
  );
const inspector = () =>
  document.querySelector('aside[aria-label="Widget settings"]') as HTMLElement | null;
const headingSwitch = () => inspector()?.querySelector('[role="switch"]') as HTMLElement | null;
const titleField = () =>
  Array.from(inspector()?.querySelectorAll("label") ?? [])
    .find((label) => label.textContent?.trim().startsWith("Title"))
    ?.querySelector("input") as HTMLInputElement | null;

describe("cmd-Z reaches everywhere her list says", () => {
  it("takes back an inspector setting", async () => {
    answerAtOnce();
    const view = renderWithI18n(<ReportBuilderStudio />);
    await settle();
    await click(blocks()[0], "the first block");
    const was = headingSwitch()?.getAttribute("aria-checked");
    expect(was, "the inspector opened on a switch").toBeTruthy();
    await click(headingSwitch(), "the heading switch");
    expect(headingSwitch()?.getAttribute("aria-checked")).not.toBe(was);
    await undo();
    expect(headingSwitch()?.getAttribute("aria-checked"), "one cmd-Z, the switch is back").toBe(
      was,
    );
    view.unmount();
  });

  it("takes back a typed title as a whole, not a letter at a time", async () => {
    answerAtOnce();
    const view = renderWithI18n(<ReportBuilderStudio />);
    await settle();
    await click(blocks()[0], "the first block");
    if (headingSwitch()?.getAttribute("aria-checked") !== "true") {
      await click(headingSwitch(), "the heading switch, so the title field shows");
    }
    const field = titleField();
    expect(field, "the title field").toBeTruthy();
    const original = field!.value;
    for (const typed of ["R", "Ro", "Roo", "Roof"]) {
      await act(async () => {
        fireEvent.change(field!, { target: { value: typed } });
        await new Promise((resolve) => setTimeout(resolve, 0));
      });
    }
    expect(titleField()?.value).toBe("Roof");
    await undo();
    expect(titleField()?.value, "one cmd-Z takes back the word").toBe(original);
    view.unmount();
  });

  it("takes back the compare switch and asks for the figures again", async () => {
    const asks = answerAtOnce();
    const view = renderWithI18n(<ReportBuilderStudio />);
    await settle();
    expect(blocks().length).toBeGreaterThan(0);
    await click(
      document.querySelector('button[aria-haspopup="true"][aria-controls]'),
      "the period button",
    );
    const compare = document.querySelector("[data-period-compare]") as HTMLElement | null;
    expect(compare, "her §9 switch, in the period panel").toBeTruthy();
    const before = asks.mock.calls.length;
    await click(compare, "the compare switch");
    await settle();
    expect(asks.mock.calls.length, "a report-level change re-resolves").toBe(before + 1);
    expect((asks.mock.calls[before]![0] as Ask).config_json.compare).toBe(false);
    await act(async () => {
      fireEvent.keyDown(window, { key: "Escape" });
      await new Promise((resolve) => setTimeout(resolve, 0));
    });
    await undo();
    await settle();
    expect(asks.mock.calls.length, "the step back re-resolves too").toBe(before + 2);
    expect(
      (asks.mock.calls[before + 1]![0] as Ask).config_json.compare,
      "with the switch back on (absent reads on)",
    ).toBeUndefined();
    view.unmount();
  });

  it("takes back a period change, through the pane that owns the period", async () => {
    const asks = answerAtOnce();
    const view = renderWithI18n(<ReportBuilderStudio />);
    await settle();
    expect(blocks().length).toBeGreaterThan(0);
    /* THE GALLERY ASKS TOO — the library's thumbnails resolve through the same mutation with the
       fourteen lead blocks — so the canvas's own asks are told apart by their block count. */
    const first = asks.mock.calls[0]![0] as Ask;
    const canvasAsks = () =>
      asks.mock.calls
        .map((call) => call[0] as Ask)
        .filter((ask) => ask.config_json.widgets.length === first.config_json.widgets.length);
    await click(
      document.querySelector('button[aria-haspopup="true"][aria-controls]'),
      "the period button",
    );
    await click(document.querySelector('button[aria-label="One month back"]'), "one month back");
    await settle();
    const moved = canvasAsks().at(-1)!;
    expect(moved.from_date, "the pane asked for the earlier month").not.toBe(first.from_date);
    await act(async () => {
      fireEvent.keyDown(window, { key: "Escape" });
      await new Promise((resolve) => setTimeout(resolve, 0));
    });
    const before = canvasAsks().length;
    await undo();
    await settle();
    expect(
      canvasAsks().length,
      "the step back asks for the figures of the window it restores",
    ).toBe(before + 1);
    const back = canvasAsks().at(-1)!;
    expect([back.from_date, back.to_date]).toEqual([first.from_date, first.to_date]);
    view.unmount();
  });
});
