/**
 * `regels.json` R14 ON THE BUILDER — which action gets a dialog, which a pill, which nothing —
 * measured on the rendered screen rather than on props (#789, block "regels.json").
 *
 * Every sentence here was first measured on :3010 on 3 September 2026 and found wrong:
 *   - two blocks deleted in a row, one Undo pressed: 6 → 5 → 4 → 5, the first Undo thrown away;
 *   - Delete on a focused page chip: nothing (the chip demanded cmd/ctrl; her §21 says Delete);
 *   - two blocks deleted at once: the pill read "Deleted" with no number (R14: with the number);
 *   - a template added: "Profit & loss added · 1 page" where she writes "Sjabloon toegevoegd";
 *   - one Delete keypress: two `showToast` calls and two history snapshots in the code.
 */
import { beforeAll, beforeEach, describe, expect, it, vi } from "vitest";
import { act, fireEvent } from "@testing-library/react";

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

const stack = () => document.querySelector("[data-paper-stack]");
const blocks = () => Array.from(stack()?.querySelectorAll("[data-widget-id]") ?? []);
const sheets = () => stack()?.querySelectorAll("[data-paper-page]").length ?? 0;

/** The undo bar — the one `role=status` with a button, never the sr-only announcer. */
function pill() {
  return Array.from(document.querySelectorAll('[role="status"]')).find(
    (el) => !el.hasAttribute("data-move-announcer") && el.querySelector("button"),
  );
}
const pillText = () => (pill()?.textContent ?? "").replace(/\s+/g, " ").trim();
const undoButton = () =>
  Array.from(pill()?.querySelectorAll("button") ?? []).find((b) =>
    /^undo$/i.test((b.textContent ?? "").trim()),
  ) as HTMLButtonElement | undefined;

async function deleteFirstBlockByCross() {
  const target = blocks()[0] as HTMLElement;
  await act(async () => {
    target.click();
    await new Promise((resolve) => setTimeout(resolve, 0));
  });
  const cross = target.querySelector('button[aria-label="Delete block"]') as HTMLButtonElement;
  expect(cross, "the block carries its own delete control").toBeTruthy();
  await act(async () => {
    cross.click();
    await new Promise((resolve) => setTimeout(resolve, 0));
  });
}

describe("what a builder action gets: a dialog, a pill, or nothing", () => {
  it("merges two deletions into one pill whose single Undo brings both blocks back", async () => {
    answerAtOnce();
    const view = renderWithI18n(<ReportBuilderStudio />);
    await settle();
    const start = blocks().length;
    expect(start).toBeGreaterThan(2);

    await deleteFirstBlockByCross();
    expect(blocks().length).toBe(start - 1);
    expect(pillText()).toMatch(/^Deleted/);

    await deleteFirstBlockByCross();
    expect(blocks().length).toBe(start - 2);
    expect(pillText(), "the second bar counts, it does not replace").toMatch(/^2 blocks deleted/);

    await act(async () => {
      undoButton()!.click();
      await new Promise((resolve) => setTimeout(resolve, 0));
    });
    expect(blocks().length, "one Undo, both blocks").toBe(start);
    view.unmount();
  });

  it("raises exactly one pill for one Delete keypress, and it reads Deleted", async () => {
    answerAtOnce();
    const view = renderWithI18n(<ReportBuilderStudio />);
    await settle();
    const start = blocks().length;
    const target = blocks()[0] as HTMLElement;
    await act(async () => {
      target.click();
      await new Promise((resolve) => setTimeout(resolve, 0));
    });
    await act(async () => {
      fireEvent.keyDown(window, { key: "Delete" });
      await new Promise((resolve) => setTimeout(resolve, 0));
    });
    expect(blocks().length).toBe(start - 1);
    /* With merging in place, a second `showToast` for the same key would read "2 blocks deleted"
       for one block — which is what the duplicated call in the shortcut handler produced. */
    expect(pillText()).toMatch(/^Deleted/);
    expect(pillText()).not.toMatch(/2 blocks/);
    view.unmount();
  });

  it("says how many when several blocks go at once", async () => {
    answerAtOnce();
    const view = renderWithI18n(<ReportBuilderStudio />);
    await settle();
    const start = blocks().length;
    const [first, second] = blocks() as HTMLElement[];
    await act(async () => {
      first!.click();
      await new Promise((resolve) => setTimeout(resolve, 0));
    });
    await act(async () => {
      fireEvent.click(second!, { shiftKey: true });
      await new Promise((resolve) => setTimeout(resolve, 0));
    });
    const button = Array.from(document.querySelectorAll("button")).find((b) =>
      /^delete blocks$/i.test((b.textContent ?? "").trim()),
    ) as HTMLButtonElement;
    expect(button, "the multi-selection panel offers one delete for the set").toBeTruthy();
    await act(async () => {
      button.click();
      await new Promise((resolve) => setTimeout(resolve, 0));
    });
    expect(blocks().length).toBe(start - 2);
    expect(pillText()).toMatch(/^2 blocks deleted/);
    view.unmount();
  });

  it("Delete on a multi-selection removes every selected block, with the counted pill", async () => {
    /* Measured 13 September (status readers, §6 row 81): the key deleted the FIRST of the set and
       re-selected the next block, so the reader's selection was replaced instead of removed. */
    answerAtOnce();
    const view = renderWithI18n(<ReportBuilderStudio />);
    await settle();
    const start = blocks().length;
    const [first, second] = blocks() as HTMLElement[];
    await act(async () => {
      first!.click();
      await new Promise((resolve) => setTimeout(resolve, 0));
    });
    await act(async () => {
      fireEvent.click(second!, { shiftKey: true });
      await new Promise((resolve) => setTimeout(resolve, 0));
    });
    await act(async () => {
      fireEvent.keyDown(window, { key: "Delete" });
      await new Promise((resolve) => setTimeout(resolve, 0));
    });
    expect(blocks().length, "both selected blocks went").toBe(start - 2);
    expect(pillText()).toMatch(/^2 blocks deleted/);
    view.unmount();
  });

  it("deletes the page on a plain Delete on its chip, with the page pill and nothing else", async () => {
    answerAtOnce();
    const view = renderWithI18n(<ReportBuilderStudio />);
    await settle();
    const pagesBefore = sheets();
    expect(pagesBefore, "the opening report has a second page to lose").toBeGreaterThan(1);
    const blocksBefore = blocks().length;
    const chip = document.querySelector('[data-page-chip="2"]') as HTMLButtonElement;
    expect(chip).toBeTruthy();
    const onPageTwo = blocks().filter(
      (el) => el.closest("[data-paper-page]")?.getAttribute("data-paper-page") === "2",
    ).length;

    await act(async () => {
      chip.focus();
      fireEvent.keyDown(chip, { key: "Delete" });
      await new Promise((resolve) => setTimeout(resolve, 0));
    });

    expect(sheets()).toBe(pagesBefore - 1);
    /* The page went with ITS blocks and no other: the window shortcut did not also take a
       selected block. */
    expect(blocks().length).toBe(blocksBefore - onPageTwo);
    expect(pillText()).toMatch(/^Page 2 deleted · \d+ blocks?/);
    view.unmount();
  });

  it("says 'Template added' with the page count, not the template's name", async () => {
    answerAtOnce();
    const view = renderWithI18n(<ReportBuilderStudio />);
    await settle();
    const rows = Array.from(document.querySelectorAll("article button.w-full.text-left"));
    await act(async () => {
      (rows[1] as HTMLElement).click();
      await new Promise((resolve) => setTimeout(resolve, 0));
    });
    expect(pillText()).toMatch(/^Template added · \d+ pages?/);
    view.unmount();
  });
});
