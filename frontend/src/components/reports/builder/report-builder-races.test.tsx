/**
 * Two answers that arrive after the reader has moved on (#688).
 *
 * Both were found by an adversarial review of this build, both were real, and both became reachable
 * BECAUSE the builder now resolves on opening: before that, a resolve could only be in flight after
 * a deliberate button press, by which time no switch was pending.
 *
 *   1 · THE DOCUMENT. `mutateAsync` cannot be cancelled — `reset()` removes the observer and the
 *       request settles anyway — so picking another template while the opening resolve was in the
 *       air filled the document with the PREVIOUS template's blocks under the new template's name.
 *       The export path scrapes that same document and names the file after the new template, so
 *       the mismatch reached a PDF.
 *
 *   2 · THE GALLERY. Its answers are stamped with the window they were asked for. The period picker
 *       moves that window with nothing pressed, and the renderer REFUSES an answer for another
 *       window — so every row lost its picture at the first period change and showed "these
 *       settings have not been run yet" on a row that has no settings and no run.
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
import { widgetQuestion } from "./resolution-scope";
import { REPORT_TEMPLATE_PRESETS, galleryAskId, galleryProbeConfig } from "./template-presets";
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
/** Held open so a test can decide WHEN an answer lands — the whole subject here is late answers. */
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

const canvasAsks = () =>
  asks.filter((a) => !a.config_json.widgets.every((w) => w.id.startsWith("gallery__")));

describe("an answer for a report the reader has left", () => {
  it("loses to the answer for the report the reader is on", async () => {
    answerLater();
    const view = renderWithI18n(<ReportBuilderStudio />);
    await settle();
    expect(canvasAsks().length, "the opening resolve is in flight").toBe(1);

    // Pick a different template WHILE that resolve is unanswered.
    const rows = Array.from(document.querySelectorAll("article button.w-full.text-left"));
    await click(rows[1], "the second template");

    /* THE CHOSEN ANSWER FIRST, THE STALE ONE AFTER IT — the only order in which a late answer can
       actually overwrite a fresh one, and therefore the only order that tests the guard. */
    await act(async () => {
      [...release].reverse().forEach((fn) => fn());
      await new Promise((resolve) => setTimeout(resolve, 0));
    });

    /* WHAT THIS ASSERTED BEFORE, AND WHY IT CHANGED — TWICE.

       First it read "the export control stays disabled", which passed for a reason that had
       nothing to do with the guard: picking another report asked for nothing at all, so there was
       never a second answer to prefer. Then it read "the paper holds the chosen report's blocks",
       which was true only while choosing a template REPLACED the canvas.

       Since her §25 landed, a template is ADDED behind what is there — so the reader never leaves,
       the report keeps its id, and the paper holds BOTH sets of blocks. That also removed the
       guard's grip: `askedFor !== activeTemplateLocalIdRef.current` cannot see two asks for the
       same report, and the older one settling last would wipe the answers for the blocks that had
       just arrived. The guard is now a sequence, and this is what proves it: the stale answer is
       released LAST and must still not be the one on the paper. */
    const opening = canvasAsks()[0];
    const added = canvasAsks()[1];
    expect(canvasAsks().length, "adding a template asks about the blocks it brought").toBe(2);
    expect(
      added?.config_json.widgets.length,
      "the two asks must differ in size, or this proves nothing",
    ).not.toBe(opening?.config_json.widgets.length);

    /* THE PAPER IS WHAT THE PDF SCRAPES. This read `[data-export-source]` — the off-screen second
       drawing, removed on 3 September once nothing had read it for a day and it was found
       rendering every block twice. The claim is unchanged and the subject is the canvas. */
    const stack = document.querySelector("[data-paper-stack]");
    expect(stack, "a resolved report leaves paper in the document").not.toBeNull();
    expect(
      stack?.querySelectorAll("[data-widget-id]").length,
      "the paper holds what was there AND what the template brought — nothing was replaced",
    ).toBe((opening?.config_json.widgets.length ?? 0) + (added?.config_json.widgets.length ?? 0));

    /* AND EVERY ONE OF THEM ANSWERED. This is the half the block count cannot show: the paper
       draws its blocks from the CONFIG, so eleven boxes appear whether or not eleven answers
       arrived. The stale answer settled last and carries only the opening report's blocks — if it
       had won, the five the template brought would each be standing here as `data-canvas-unresolved`
       — the type's grey preview under "nog niet opgehaald" — instead of a figure. Without the
       sequence guard this assertion fails and the one above does not.

       NOT `[data-block-notice]`, which was the first thing this reached for and measured nothing:
       that attribute is set from `resolved.empty_reason`, so it exists only on a block that WAS
       answered and came back empty. This fixture answers with empty datasets, so eight of them
       carry it in every ordering. */
    expect(
      stack?.querySelectorAll("[data-canvas-unresolved]").length,
      "no block is left without its answer by an answer that arrived out of order",
    ).toBe(0);

    const pdf = Array.from(document.querySelectorAll("button")).find((b) =>
      /^PDF$/.test((b.textContent ?? "").replace(/\s+/g, " ").trim()),
    );
    expect(pdf, "the export control must exist").toBeTruthy();
    expect(
      (pdf as HTMLButtonElement).disabled,
      "and that document is exportable — the stale answer changed nothing",
    ).toBe(false);
    view.unmount();
  });
});

describe("the gallery follows the window", () => {
  it("makes every ask name the window it is for, so a stale one is recognisable", async () => {
    answerLater();
    const view = renderWithI18n(<ReportBuilderStudio />);
    await settle();
    await act(async () => {
      release.forEach((fn) => fn());
      await new Promise((resolve) => setTimeout(resolve, 0));
    });

    const galleryAsks = () =>
      asks.filter((a) => a.config_json.widgets.every((w) => w.id.startsWith("gallery__")));
    expect(galleryAsks().length, "the gallery asks once on opening").toBe(1);
    const asked = galleryAsks()[0];
    if (!asked) throw new Error("the gallery did not ask at all");

    /* THE ASK CARRIES ITS WINDOW, which is what makes both halves work: the effect re-runs when the
       window moves, and a late answer for a window the reader has left can be recognised and
       dropped. Asserted on the identity the studio actually uses, not on a copy of the rule. */
    const probe = galleryProbeConfig(
      REPORT_TEMPLATE_PRESETS.map((preset) => ({ id: preset.id, config: preset.config })),
      widgetQuestion,
    );
    const idNow = galleryAskId(asked.from_date, asked.to_date, probe, widgetQuestion);
    const idNextMonth = galleryAskId("2026-02-01", "2026-02-28", probe, widgetQuestion);
    expect(idNow, "the same window is the same request").toBe(
      galleryAskId(asked.from_date, asked.to_date, probe, widgetQuestion),
    );
    expect(idNextMonth, "another window is another request").not.toBe(idNow);

    view.unmount();
  });
});
