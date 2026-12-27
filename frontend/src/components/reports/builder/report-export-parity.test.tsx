/**
 * The reader sees the report ONCE, and there is no second copy of it anywhere in the builder.
 *
 * WHAT THIS FILE USED TO BE. Fork A put the printed document off screen at `left:-10000px` as THE
 * EXPORT SOURCE, because the PDF and the share path scraped its `outerHTML`. Two representations of
 * one state can drift, and the last time they did a reader got a finished, timestamped PDF carrying
 * one report's blocks under another report's name — so this file measured that the hidden one and
 * the visible one drew the same configuration.
 *
 * WHY IT IS A DIFFERENT CLAIM NOW. Since 2 September the export scrapes the CANVAS
 * (`data-paper-stack`), and on 3 September the off-screen document left the builder: nothing had
 * read it since, and it was rendering every block a second time — the builder's DOM carried twelve
 * `data-widget-id` articles for a report of six. Parity between two drawings is not a thing to
 * check when there is one drawing. The check that replaces it is the stronger one this whole fork
 * was after: EVERY block on the page is on the paper, and no block is drawn twice.
 *
 * AND THE ASSERTION PROVES IT CAN FAIL. `drawnTwice()` is run over the real studio, where it must
 * find nothing, and over a tree built to hold a duplicate, where it must find it. A check that has
 * never seen the thing it looks for is a check nobody has tested.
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

function resolveEveryWidget() {
  vi.mocked(useApi.usePreviewReportTemplate).mockReturnValue({
    isPending: false,
    reset: vi.fn(),
    mutateAsync: vi.fn(
      async (payload: {
        config_json: {
          widgets: {
            id: string;
            type: string;
            datasource: { key: string; dimensions?: string[]; metrics?: string[] };
          }[];
        };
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
            dimensions: w.datasource.dimensions ?? [],
            metrics: w.datasource.metrics ?? [],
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

/** One more tick, so an effect that fires on a changed config has landed before we look. */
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

/** Every block drawn in this tree, by id, with where it was drawn. */
function drawing(root: ParentNode) {
  const stack = root.querySelector("[data-paper-stack]");
  const all = Array.from(root.querySelectorAll("[data-widget-id]"));
  const ids = all.map((el) => el.getAttribute("data-widget-id") ?? "");
  const offThePaper = all
    .filter((el) => !stack || !stack.contains(el))
    .map((el) => el.getAttribute("data-widget-id") ?? "");
  const seen = new Map<string, number>();
  for (const id of ids) seen.set(id, (seen.get(id) ?? 0) + 1);
  return {
    ids,
    offThePaper,
    drawnTwice: [...seen.entries()].filter(([, n]) => n > 1).map(([id]) => id),
  };
}

async function aResolvedReport() {
  resolveEveryWidget();
  const view = renderWithI18n(<ReportBuilderStudio />);
  await click(document.querySelector("article button.w-full.text-left"), "the first preset");
  /* NO BUTTON TO PRESS ANY MORE. The manual re-resolve went on the designer's ruling of
     28 August, and the loop asks for the config whenever the canvas carries a different one —
     including the moment a preset is picked. So the wait replaces the click. */
  await settle();
  return view;
}

describe("the reader sees the report once", () => {
  it("draws every block of the config, and draws it once", async () => {
    const { unmount } = await aResolvedReport();

    const state = drawing(document);
    expect(state.ids.length, "the canvas draws every block of the config").toBeGreaterThan(0);
    expect(
      state.drawnTwice,
      `these blocks are in the builder's DOM more than once: ${state.drawnTwice.join(", ")}`,
    ).toEqual([]);

    unmount();
  });

  it("draws no block anywhere but on the paper", async () => {
    const { unmount } = await aResolvedReport();

    const state = drawing(document);
    expect(
      state.offThePaper,
      `blocks outside [data-paper-stack]: ${state.offThePaper.join(", ")}`,
    ).toEqual([]);
    /* THE SECOND DRAWER ITSELF, by name. Removing the mount without this would let it come back
       as an import somebody re-added while every other assertion still passed. */
    expect(
      document.querySelector("[data-export-source]"),
      "the off-screen export source is gone: the export takes the canvas",
    ).toBeNull();

    unmount();
  });

  it("and says so when a block IS drawn twice — the same check, over a tree built to repeat one", () => {
    /* THE INVERSION. Without this, a `drawing()` that always returned an empty list would pass
       both tests above and nothing would notice. */
    const root = document.createElement("div");
    root.innerHTML = `
      <div data-paper-stack>
        <div data-widget-id="w1"></div>
        <div data-widget-id="w2"></div>
      </div>
      <div data-export-source aria-hidden="true">
        <div data-widget-id="w1"></div>
      </div>
    `;
    const state = drawing(root);
    expect(state.ids).toEqual(["w1", "w2", "w1"]);
    expect(state.drawnTwice, "a block drawn twice must be visible to this check").toEqual(["w1"]);
    expect(state.offThePaper, "and so must a block drawn off the paper").toEqual(["w1"]);
  });
});
