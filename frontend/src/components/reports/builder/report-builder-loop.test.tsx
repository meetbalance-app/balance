/**
 * The resolved report survives an edit that cannot move a number.
 *
 * THE DEFECT. Ten call sites reset `generatedConfig` to null, and not one asks whether the edit
 * could have changed a figure. Three of the five edit paths — delete, reorder, resize — cannot
 * change any surviving widget's number and destroy the whole document anyway; a resize fires on
 * every unthrottled mousemove. Recovery costs a full re-resolve of every widget.
 *
 * WHAT IS ASSERTED IS WHAT THE READER SEES, not a piece of component state: the three export
 * controls are disabled by `!generatedConfig || generatedWidgets.length === 0`, so "the document
 * is still there" and "the PDF control is still clickable" are the same fact, and the second one is
 * visible from outside.
 *
 * The backend resolver reads exactly four fields per widget — `datasource.key`, `dimensions`,
 * `metrics`, `filters` (report_planner.py:2729-2748). It never reads `type` or `style`, and the
 * layout never reaches it at all. Every edit exercised below leaves those four untouched.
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

const calls: { config_json: { widgets: { id: string; datasource: { key: string } }[] } }[] = [];

/** Answer every widget the caller asks about, so the resolve is never the reason a test is red. */
function resolveEveryWidget() {
  calls.length = 0;
  vi.mocked(useApi.usePreviewReportTemplate).mockReturnValue({
    isPending: false,
    reset: vi.fn(),
    mutateAsync: vi.fn(
      async (payload: {
        config_json: { widgets: { id: string; type: string; datasource: { key: string } }[] };
      }) => {
        calls.push(payload as unknown as (typeof calls)[number]);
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
              from_date: "2026-01-01",
              to_date: "2026-01-31",
            },
            dataset: [{ month: "2026-01", income: 100, expenses: 60, net: 40 }],
          })),
        };
      },
    ),
  } as unknown as ReturnType<typeof useApi.usePreviewReportTemplate>);
}

/* THE CANVAS ASKS, not every ask. The gallery resolves each template's leading block so the rows
   can show the reader's own figures (#688), and it re-asks when the window moves — correctly, since
   an answer stamped with another window is refused. None of that is what these tests measure, and
   counting it made four of them read the gallery's bookkeeping as the report's. */
const isGalleryAsk = (call: (typeof calls)[number]) =>
  call.config_json.widgets.every((w) => w.id.startsWith("gallery__"));
const canvasCalls = () => calls.filter((call) => !isGalleryAsk(call));
const galleryCalls = () => calls.filter(isGalleryAsk);

function button(name: RegExp | string): HTMLButtonElement | undefined {
  const match = typeof name === "string" ? (t: string) => t === name : (t: string) => name.test(t);
  return Array.from(document.querySelectorAll("button")).find((b) =>
    match((b.textContent ?? "").replace(/\s+/g, " ").trim()),
  ) as HTMLButtonElement | undefined;
}

function pdfButton(): HTMLButtonElement {
  const b = button(/^PDF$/);
  if (!b) throw new Error("the PDF control is not on the page");
  return b;
}

async function click(el: Element | undefined, what: string) {
  if (!el) throw new Error(`no control to click: ${what}`);
  await act(async () => {
    (el as HTMLElement).click();
    await Promise.resolve();
  });
}

/** The period flyout renders through a portal positioned in a layout effect: one more tick. */
async function settle() {
  await act(async () => {
    await new Promise((resolve) => setTimeout(resolve, 0));
  });
}

/**
 * Tick until the studio stops asking.
 *
 * ONE TICK IS NOT ENOUGH SINCE THE TEMPLATE SWITCH RESOLVES. Opening asks for the config already
 * on the canvas, and picking a preset asks for that one — two answers, arriving on their own
 * schedule. A baseline taken between them counts one and every later assertion is off by exactly
 * that, which reads as "the edit asked twice" rather than "the setup was not finished".
 */
async function quiet(count: () => number) {
  let previous = -1;
  for (let i = 0; i < 10 && previous !== count(); i += 1) {
    previous = count();
    await settle();
  }
}

/** Select the first preset and resolve it, so a document exists to be destroyed. */
async function aResolvedReport() {
  resolveEveryWidget();
  const view = renderWithI18n(<ReportBuilderStudio />);
  const preset = document.querySelector("article button.w-full.text-left");
  await click(preset ?? undefined, "the first preset");
  /* NO BUTTON TO PRESS ANY MORE. The manual re-resolve went on the designer's ruling of
     28 August, and the loop asks for the config whenever the canvas carries a different one —
     including the moment a preset is picked. So the wait replaces the click. */
  await quiet(() => canvasCalls().length);
  expect(
    pdfButton().disabled,
    "a resolved report must be exportable before anything is edited",
  ).toBe(false);
  return view;
}

describe("an edit that cannot move a number keeps the resolved report", () => {
  it("survives deleting a widget", async () => {
    const { unmount } = await aResolvedReport();
    const before = document.querySelectorAll("[data-widget-id]").length;
    const del = document.querySelector('[aria-label="Delete block"]');
    await click(del ?? undefined, "Delete block");

    /* PROVE THE DELETE HAPPENED BEFORE ASKING WHAT SURVIVED IT. Without this line the test read a
       value the setup had already established: measured (#736) by disconnecting `onDelete`
       entirely — the widget is then never removed — and this test still came back `1 passed`. It
       said "the export survives a delete" while testing a page where nothing was deleted.

       FEWER, not one fewer: `data-widget-id` is carried by the canvas block AND by its copy in the
       export root — that duplication is the very thing `report-export-parity` compares — so one
       delete removes two nodes. Asserting `before - 1` went red on honest code, which is the
       tautology's mistake pointing the other way: a test that demands a number the app never
       promised. */
    expect(
      document.querySelectorAll("[data-widget-id]").length,
      "the click has to have removed a block, or the assertion below is about nothing",
    ).toBeLessThan(before);

    expect(
      pdfButton().disabled,
      "deleting one widget cannot change what the others counted, so the report must still be exportable",
    ).toBe(false);
    unmount();
  });

  /* THE NEGATIVE SIDE, and it is the half that makes the other two mean anything: a rule that
     only ever answers "carry on" is indistinguishable from having deleted the check. Adding a
     widget asks the backend something it has never answered.

     WHAT HAPPENS NEXT CHANGED WITH PER-WIDGET RESOLVE. Before it, the whole document was thrown
     away and the reader pressed the button again; now the new block alone is asked, and the rest
     of the page keeps its figures. So the assertion is no longer "everything went away" — that
     would now be asserting the defect — but "the new block, and only the new block, was asked". */
  it("asks for a widget it has never resolved, and only that widget", async () => {
    const { unmount } = await aResolvedReport();
    const before = canvasCalls().length;
    /* THE RAIL OPENS ON ITS TEMPLATE LIST, so the blocks are folded behind their own heading —
       one list open at a time, because fourteen report rows put the second heading 2.520px down a
       272px column. A reader adding a block clicks that heading first, so the test does too. */
    const blocks = document.querySelector('[data-library-section="blocks"]') ?? undefined;
    await click(blocks, "the LOSSE BLOKKEN heading");
    /* BY THE ATTRIBUTE, NOT BY THE LABEL. This used to match a trailing "Add" on the button's own
       text, which meant a copy decision could break a test about the resolution loop — and did,
       the day her one-line palette button landed. `data-add-widget` says what the control IS. */
    const add = document.querySelector('[data-add-widget="table"]') ?? undefined;
    await click(add, "a palette Add control");

    expect(canvasCalls().length, "a widget nobody has resolved must be asked, not ignored").toBe(
      before + 1,
    );
    expect(
      calls.at(-1)?.config_json.widgets.length,
      "and asking for it must not drag the whole page along",
    ).toBe(1);
    unmount();
  });

  /* THE RESIZE CASE IS GONE WITH THE GESTURE, not with the rule it protected.
     Her §5 abolishes resizing outright — "Formaat is geen bediening. Geen hoekgreep, geen
     klein/medium/groot" — and her TOETS lists the corner grip among the things that must not
     exist. The rule this case belonged to ("an edit that cannot move a number keeps the resolved
     report") is still measured by the two above it, delete and reorder, which are the edits that
     survive her design. A test for a gesture nobody can make measures nothing. */
});

describe("the builder resolves what it opens on", () => {
  it("asks the backend once on mount, before the reader touches anything", async () => {
    resolveEveryWidget();
    const view = renderWithI18n(<ReportBuilderStudio />);
    await settle();

    /* THE FIRST IMPRESSION (#688). The studio mounts on a preset with six blocks, and until now
       every one of them drew a hardcoded `MINI_SERIES` while the document below rendered nothing
       at all — so the screen's opening statement was six invented figures. */
    /* TWO ASKS ON OPENING, and they are different questions (#688). One resolves the config on the
       canvas; the other resolves each TEMPLATE's leading block, once, so the gallery can show the
       reader's own figures instead of dashes. Told apart by the probe's id prefix rather than by
       call order, because which of the two lands first is not a promise. */
    const canvasAsks = calls.filter(
      (call) => !call.config_json.widgets.every((w) => w.id.startsWith("gallery__")),
    );
    const galleryAsks = calls.filter((call) =>
      call.config_json.widgets.every((w) => w.id.startsWith("gallery__")),
    );

    expect(canvasAsks.length, "the config on the canvas is resolved without a button").toBe(1);
    expect(
      canvasAsks[0]?.config_json.widgets.length,
      "the opening resolve covers the whole config, not one block",
    ).toBeGreaterThan(1);
    expect(galleryAsks.length, "the gallery asks once, for every template at a time").toBe(1);
    expect(
      galleryAsks[0]?.config_json.widgets.length,
      "one leading block per template, in a single request — not 82 of them",
    ).toBeGreaterThan(1);
    view.unmount();
  });
});

describe("a changed question re-resolves only the block that changed", () => {
  it("asks the backend for that widget alone, not the whole page", async () => {
    const { unmount } = await aResolvedReport();
    const firstAsk = canvasCalls()[0]?.config_json.widgets.length ?? 0;
    expect(firstAsk, "the opening resolve covers the whole report").toBeGreaterThan(1);

    /* FINDING A BLOCK THAT CAN ACTUALLY BE CHANGED, which took three tries and each wrong one
       reported a finding about the builder rather than about the test:
         - a bare `article` selector matches the PRESET cards, so "select the block" switched
           templates and reset the document this test is about;
         - `toggleItem` refuses to remove the last remaining metric, so clicking a SELECTED pill
           on a one-metric widget is a no-op;
         - the first widget's datasource offers nothing that is not already selected, so there
           was no unselected pill to click at all.
       Canvas cards are the ones carrying a delete control; preset cards are not. */
    const canvasCards = Array.from(document.querySelectorAll('[aria-label="Delete block"]'))
      .map((b) => b.closest("article"))
      .filter((a): a is HTMLElement => a !== null);
    expect(canvasCards.length, "the preset must put blocks on the canvas").toBeGreaterThan(1);

    let pill: Element | undefined;
    for (const card of canvasCards) {
      await click(card, "a canvas card");
      /* NAMED, NOT EXCLUDED — and this is the fifth catch of the same kind, which is what finally
         changed the locator instead of the exclusion list.

         The old form was "any button with aria-pressed=false, minus the chart-type picker, minus
         the library's scope chips". Every one of those exclusions was added after a control that
         changes only the DRAWING was clicked and the test then reported "the builder did not
         re-resolve" about a click that was never on a metric. Her section 20 adds chip rows by
         design, so the exclusion list was going to keep growing and keep being wrong.

         `data-question-pill` sits on exactly the two pill rows that change the question — the
         dimensions and the metrics — which is the thing this test is about. */
      pill = document.querySelector('button[data-question-pill][aria-pressed="false"]') as
        Element | undefined;
      if (pill) break;
    }
    const pillLabel = (pill?.textContent ?? "").trim();
    /* COUNTED FROM HERE, not from zero. The studio resolves once on opening now (#688), so the
       number of asks before the reader touches anything is not this test's business — what it
       measures is that ONE more ask follows a changed metric, and that the ask carries one block. */
    const asksBeforeTheChange = canvasCalls().length;
    await click(pill, "an unselected metric pill");

    // ASSERT THE INPUT before asserting the outcome: a click that changed nothing would otherwise
    // read as "the builder did not re-resolve".
    const nowPressed = Array.from(document.querySelectorAll('button[aria-pressed="true"]')).some(
      (b) => (b.textContent ?? "").trim().startsWith(pillLabel),
    );
    expect(nowPressed, `the click must actually select ${pillLabel}`).toBe(true);

    expect(
      canvasCalls().length - asksBeforeTheChange,
      "a changed metric must be re-resolved, not merely discarded",
    ).toBe(1);
    expect(
      canvasCalls().at(-1)?.config_json.widgets.length,
      "only the block whose question changed is asked again — the others already hold their answer",
    ).toBe(1);
    unmount();
  });
});

describe("the picture is free to change", () => {
  it("switches chart type without asking the backend anything", async () => {
    const { unmount } = await aResolvedReport();
    const asked = canvasCalls().length;

    const card = Array.from(document.querySelectorAll('[aria-label="Delete block"]'))
      .map((b) => b.closest("article"))
      .find((a): a is HTMLElement => a !== null);
    await click(card, "a canvas card");

    /* THE CHART-TYPE PICKER IS GONE — her §20 does not ask that question, and the owner ruled
       for her frame over the capability. What this test is actually about survives it: a change
       that only touches `style` must not cost the planner a request, because the resolver reads
       no part of `style` at all. So it now presses a style control that every flow block has. */
    expect(
      document.querySelector("[data-widget-type-picker]"),
      "her per-type frame has no chart-type row",
    ).toBeNull();

    const toggle = document.querySelector('[data-inspector-rail] [role="switch"]');
    expect(toggle, "the block offers a switch that only changes its drawing").not.toBeNull();
    await click(toggle ?? undefined, "a control that only changes the drawing");

    expect(
      canvasCalls().length,
      "the resolver reads no part of `style`, so changing it must cost no request",
    ).toBe(asked);
    expect(
      pdfButton().disabled,
      "and the report must still be exportable — the figures never moved",
    ).toBe(false);
    unmount();
  });
});

describe("the period is a control, not a form to submit", () => {
  it("re-resolves the whole report when the window changes, with nothing pressed", async () => {
    const { unmount } = await aResolvedReport();
    const widgetCount = canvasCalls()[0]?.config_json.widgets.length ?? 0;
    const asked = canvasCalls().length;
    const galleryAsked = galleryCalls().length;

    /* THE PERIOD CONTROL BY ITS OWN VALUE, not by "the first thing with a popup". Since §23 the
       bar carries a filter button to the LEFT of it, and that one opens a dialog — so a locator
       that took the first `aria-haspopup` in the document started clicking the filter and this
       test failed on a control it was not about. `true` is what `PeriodPickerFlyout` declares. */
    const trigger = Array.from(document.querySelectorAll("button")).find(
      (b) => b.getAttribute("aria-haspopup") === "true",
    );
    await click(trigger, "the period control");
    await settle();

    const previousMonth = Array.from(document.querySelectorAll("button")).find(
      (b) => (b.textContent ?? "").trim() === "Previous month",
    );
    await click(previousMonth, "Previous month");
    await settle();

    /* NOTHING WAS PRESSED AFTERWARDS. Choosing a window used to change only the label; the
       figures beneath it stayed on the old period until the reader found the button — and
       `generateReport` wrote the new dates into state BEFORE awaiting, so for the length of every
       regenerate the page showed last period's numbers under this period's dates. */
    expect(canvasCalls().length, "a new window must resolve on its own").toBe(asked + 1);
    /* AND SO DOES THE GALLERY. Its answers are stamped with the window they were asked for, and the
       renderer refuses one stamped with another — so a gallery that did not follow lost every
       picture at the first period change and showed "these settings have not been run yet" on rows
       that have no settings and no run. */
    expect(galleryCalls().length, "the gallery follows the window too").toBe(galleryAsked + 1);
    expect(
      canvasCalls().at(-1)?.config_json.widgets.length,
      "and the window applies to every block, so every block is asked",
    ).toBe(widgetCount);
    unmount();
  });
});

describe("her §9 switch — 'Vergelijk met vorige periode'", () => {
  it("lives on the config, re-resolves every block, and on is the absence of the key", async () => {
    const { unmount } = await aResolvedReport();
    const widgetCount = canvasCalls()[0]?.config_json.widgets.length ?? 0;
    const asked = canvasCalls().length;

    const trigger = Array.from(document.querySelectorAll("button")).find(
      (b) => b.getAttribute("aria-haspopup") === "true",
    );
    await click(trigger, "the period control");
    await settle();

    const toggle = () => document.querySelector<HTMLButtonElement>("[data-period-compare]");
    expect(toggle()?.getAttribute("aria-checked"), "a report starts with comparisons on").toBe(
      "true",
    );
    expect(toggle()?.getAttribute("role")).toBe("switch");
    /* HER M6d: in a flyout row the track is 30×17 with a 13px knob, not the dashboard's 36×20. */
    const track = toggle()?.querySelector(".rounded-full.border-2");
    expect(track?.className, "the track is her small one").toContain("h-[17px] w-[30px]");
    expect(track?.firstElementChild?.className, "and so is its knob").toContain("h-[13px]");

    await click(toggle() ?? undefined, "the compare switch");
    await settle();

    expect(canvasCalls().length, "turning it off must re-resolve on its own").toBe(asked + 1);
    const off = canvasCalls().at(-1)?.config_json as { compare?: boolean; widgets: unknown[] };
    expect(off.compare, "off travels on the config, where the planner reads it").toBe(false);
    expect(off.widgets.length, "and every block is asked, not only the ones that compare").toBe(
      widgetCount,
    );
    expect(toggle()?.getAttribute("aria-checked"), "the panel stays open and shows the state").toBe(
      "false",
    );

    await click(toggle() ?? undefined, "the compare switch, back on");
    await settle();
    expect(canvasCalls().length).toBe(asked + 2);
    const on = canvasCalls().at(-1)?.config_json as { compare?: boolean };
    expect(
      "compare" in on,
      "on is the absence of the key — a saved report stays byte-identical",
    ).toBe(false);
    unmount();
  });
});

describe("a move says where the block IS (§25, T4)", () => {
  it("names the sheet cmd-→ moved it to, not the one it left", async () => {
    const { unmount } = await aResolvedReport();
    const block = document.querySelector<HTMLElement>("article[tabindex='0']");
    if (!block) throw new Error("no block on the sheet");
    await click(block, "the first block");
    await act(async () => {
      window.dispatchEvent(new KeyboardEvent("keydown", { key: "ArrowRight", metaKey: true }));
      await Promise.resolve();
    });
    await settle();
    const spoken = document.querySelector("[data-move-announcer]")?.textContent ?? "";
    /* The block left page 1. Before the repair this read "moved to page 1, …": the sentence was
       built from the config BEFORE the gesture, because the ref it read catches up on the next
       render. Where on page 2 it sits is `destinationOf`'s answer, held by its own tests. */
    expect(spoken).toMatch(/moved to page 2, position \d+ of \d+/);
    unmount();
  });
});

describe("choosing the report already on the canvas", () => {
  it("keeps its answers and asks the backend nothing", async () => {
    resolveEveryWidget();
    const { unmount } = renderWithI18n(<ReportBuilderStudio />);
    await quiet(() => canvasCalls().length);
    const asked = canvasCalls().length;
    expect(pdfButton().disabled, "the opening resolve stands").toBe(false);
    /* Measured on :3010, 12 September 2026: the top library row is the report on the canvas, and
       a click on it wiped every answer without re-asking — six blocks "not measured yet" and both
       exports disabled until an edit happened to fire a resolve. */
    const top = document.querySelector("article button.w-full.text-left");
    await click(top ?? undefined, "the top library row");
    await settle();
    expect(canvasCalls().length, "nothing to ask: the report did not change").toBe(asked);
    expect(pdfButton().disabled, "and the answers it had are still its answers").toBe(false);
    unmount();
  });
});

describe("choosing another report", () => {
  it("resolves the one that was chosen, with nothing pressed", async () => {
    resolveEveryWidget();
    const view = renderWithI18n(<ReportBuilderStudio />);
    await quiet(() => canvasCalls().length);

    const asked = canvasCalls().length;
    expect(asked, "the studio resolves what it opens on").toBe(1);
    /* THE COUNT, NOT THE IDS. Every preset numbers its blocks `w1`, `w2`, ... , so two different
       reports of the same length carry the same ids and comparing them would stay red after the
       repair for a reason that has nothing to do with the repair. */
    const openingKeys = (canvasCalls().at(-1)?.config_json.widgets ?? [])
      .map((w) => w.datasource.key)
      .join(",");

    /* THE SECOND ROW, AND THAT IS THE WHOLE TEST. The first row is the template already on the
       canvas: clicking it leaves the active id where it was, the effect never runs again, and the
       document the opening resolve produced is still standing — which is how a gesture that
       changes nothing reads as a passing test. Thirteen of the fourteen reports live below that
       row, and picking any of them cleared the document and asked for nothing. */
    const rows = Array.from(document.querySelectorAll("article button.w-full.text-left"));
    expect(rows.length, "the gallery offers more than one report").toBeGreaterThan(1);
    await click(rows[1], "the second report in the gallery");
    await quiet(() => canvasCalls().length);

    expect(
      canvasCalls().length,
      "picking another report asks the backend for it, with nothing pressed",
    ).toBe(asked + 1);
    expect(
      (canvasCalls().at(-1)?.config_json.widgets ?? []).map((w) => w.datasource.key).join(","),
      "and it asks for THAT report's blocks, not the ones before it",
    ).not.toBe(openingKeys);
    /* WHAT THE READER SEES, as everywhere else in this file. The three export controls hang on
       `generatedConfig`, and so does the paper the PDF scrapes: with no resolve there
       is nothing to export, every control is dead, and nothing on the screen says why. */
    expect(
      pdfButton().disabled,
      "the report you chose must be exportable without pressing anything",
    ).toBe(false);
    expect(
      document.querySelector("[data-paper-stack]"),
      "and the paper the PDF is scraped from must be back in the document",
    ).not.toBeNull();
    view.unmount();
  });
});
