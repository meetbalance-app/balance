/**
 * The report filter, on the two surfaces a reader can check it against — her §23.
 *
 * WHAT THIS FILE IS ABOUT. A filter that changes every figure on every page has to be legible in
 * three places at once: the button says how many are out, the panel says what they are and how to
 * undo it, and the SHEET says it in a line a reader can still find on paper months later. Her
 * ruling of 30 August is that last one — *"de gekozen filters staan als regel in de rapportkop, ook
 * op papier"* — and it is the one a screen test would otherwise never reach.
 *
 * THE NEUTRAL STATE IS THE FULL REPORT, and that is asserted first. Her list starts fully ticked
 * and you tick things OFF, so a report nobody has filtered and a report whose every box is ticked
 * are the same report: the button reads `Filter`, not `0 filters`, and the sheet carries no line.
 * A filter that shows itself when it is doing nothing is a filter a reader stops believing.
 */
import { beforeAll, describe, expect, it, vi } from "vitest";
import { act } from "react";

import { renderWithI18n } from "@/test/render";
import type { ReportResolvedWidget, ReportTemplateConfig } from "@/lib/types";
import nl from "@/lib/i18n/messages/nl.json";

import { LayoutGridCanvas } from "./layout-grid-canvas";
import { EMPTY_REPORT_FILTER, ReportFilterFlyout, reportFilterCount } from "./report-filter-flyout";

beforeAll(() => {
  globalThis.ResizeObserver = class {
    observe() {}
    unobserve() {}
    disconnect() {}
  } as unknown as typeof ResizeObserver;
});

const ACCOUNTS = [
  { id: "acc_main", name: "Betaalrekening", is_active: true },
  { id: "acc_business", name: "Zakelijke rekening", is_active: true },
  { id: "acc_closed", name: "Opgeheven", is_active: false },
] as unknown as Parameters<typeof ReportFilterFlyout>[0]["accounts"];

const CATEGORIES = [
  { id: "cat_holiday", name: "Vakantie" },
  { id: "cat_food", name: "Boodschappen" },
  { id: "cat_sub", name: "Deelcategorie", parent_id: "cat_food" },
  { id: "cat_gone", name: "Gearchiveerd", is_archived: true },
] as unknown as Parameters<typeof ReportFilterFlyout>[0]["categories"];

function mountPanel(value = EMPTY_REPORT_FILTER) {
  const onChange = vi.fn();
  const { container } = renderWithI18n(
    <ReportFilterFlyout
      value={value}
      onChange={onChange}
      accounts={ACCOUNTS}
      categories={CATEGORIES}
      open
      onOpenChange={() => {}}
    />,
  );
  return { container, onChange };
}

describe("the filter says how much of the household it left out", () => {
  it("reads `Filter` when nothing is excluded, and counts when something is", () => {
    expect(reportFilterCount(EMPTY_REPORT_FILTER)).toBe(0);
    expect(reportFilterCount(null)).toBe(0);
    expect(
      reportFilterCount({ exclude_account_ids: ["a"], exclude_category_ids: ["b", "c"] }),
    ).toBe(3);

    const quiet = mountPanel();
    const button = quiet.container.querySelector("[data-report-filter-button]");
    expect(button?.textContent?.trim(), "the neutral state is the whole report").toBe("Filter");

    const filtered = mountPanel({
      exclude_account_ids: ["acc_business"],
      exclude_category_ids: ["cat_holiday"],
    });
    expect(
      filtered.container.querySelector("[data-report-filter-button]")?.textContent,
      "a reader must tell two exclusions from one without opening anything",
    ).toContain("2");
  });

  it("offers only what a figure can actually read", () => {
    const { container } = mountPanel();
    /* The row's text starts with her tick glyph, so this reads the NAME rather than the whole
       node — a locator that included the mark would break the day the mark changes. */
    const rows = Array.from(container.querySelectorAll('[role="checkbox"]')).map((el) =>
      (el.textContent ?? "").replace("✓", "").trim(),
    );
    /* An inactive account and an archived category are not offered: excluding something no figure
       reads is a tick that changes nothing, and it would make the count at the foot untrue. A
       SUBcategory is not offered either — it has no envelope of its own. */
    expect(rows).toContain("Betaalrekening");
    expect(rows).toContain("Vakantie");
    expect(rows).not.toContain("Opgeheven");
    expect(rows).not.toContain("Gearchiveerd");
    expect(rows).not.toContain("Deelcategorie");
  });

  it("ticks OFF, and the panel is where you clear it", async () => {
    const { container, onChange } = mountPanel();
    /* HER DIRECTION (§23): everything starts counted, and a click removes it. The opposite spelling
       would make "no filter" and "nothing selected" two different reports. */
    const business = Array.from(container.querySelectorAll('[role="checkbox"]')).find((el) =>
      el.textContent?.includes("Zakelijke rekening"),
    );
    expect(business?.getAttribute("aria-checked"), "the neutral state counts everything").toBe(
      "true",
    );
    await act(async () => {
      (business as HTMLElement).click();
    });
    expect(onChange).toHaveBeenCalledWith({
      exclude_account_ids: ["acc_business"],
      exclude_category_ids: [],
    });
  });

  it("has no Clear to press while there is nothing to clear", () => {
    /* Absent, not disabled — "geen uitgeschakelde knop zonder uitleg" is her own rule, and a greyed
       Clear on an unfiltered report is exactly that. */
    expect(mountPanel().container.querySelector("[data-report-filter-clear]")).toBeNull();

    const filtered = mountPanel({
      exclude_account_ids: ["acc_business"],
      exclude_category_ids: [],
    });
    const clear = filtered.container.querySelector("[data-report-filter-clear]");
    expect(clear).not.toBeNull();
    (clear as HTMLElement).click();
    expect(filtered.onChange).toHaveBeenCalledWith(EMPTY_REPORT_FILTER);
  });
});

describe("her A3 — the panel says what it can see, and what it cannot", () => {
  /* `ANTWOORD-eigen-pakket-3-september.md` A3: "Zo is de neutrale stand ook de volledige stand" is
     not true and goes; what stands is "De neutrale stand is alles wat dit rapport kan zien." and,
     under it, only when something falls outside: "n handmatig bijgehouden rekeningen vallen buiten
     dit rapport" — "niet als waarschuwing, als mededeling … het getal noemt zijn grond". Measured
     14 September (status slices 3, 7): the old sentence stood and no line named the hand-kept
     accounts a cashflow block cannot read (#642). */
  it("opens on her sentence, in her words", () => {
    const { container } = mountPanel();
    const note = container.querySelector("[data-report-filter-note]");
    expect(note?.textContent).toMatch(/^The neutral state is everything this report can see\./);
    const nlUi = (nl as unknown as { reports: { builderUi: { filter: Record<string, string> } } })
      .reports.builderUi.filter;
    expect(nlUi.scopeNote).toMatch(/^De neutrale stand is alles wat dit rapport kan zien\./);
    expect(nlUi.scopeNote).not.toMatch(/volledige stand/);
    /* AND THE FOOT OF THE SAME PANEL MAY NOT TAKE IT BACK. With nothing excluded it said "elk
       cijfer telt het hele huishouden" — the full-state claim her A3 struck, one line under the
       sentence that replaced it (the second readers of 14 September). The hand-kept accounts a
       block cannot read are the reason it was never true. */
    expect(container.textContent).not.toMatch(/whole household|hele huishouden/);
    expect(nlUi.nothingExcluded).not.toMatch(/huishouden/);
  });

  it("names the hand-kept accounts that fall outside, and says nothing when none do", () => {
    const outside = renderWithI18n(
      <ReportFilterFlyout
        value={EMPTY_REPORT_FILTER}
        onChange={vi.fn()}
        accounts={ACCOUNTS}
        categories={CATEGORIES}
        open
        onOpenChange={() => {}}
        manualOutside={2}
      />,
    ).container;
    const line = outside.querySelector("[data-report-filter-manual-outside]");
    expect(line?.textContent).toBe("2 hand-kept accounts fall outside this report");
    expect(line?.className ?? "").not.toMatch(/danger|warning|error/);

    const none = mountPanel().container;
    expect(none.querySelector("[data-report-filter-manual-outside]")).toBeNull();
  });
});

// ── the trace on paper ─────────────────────────────────────────────────────────────────────────

const CONFIG: ReportTemplateConfig = {
  layout: [{ widgetId: "w1", x: 0, y: 0, w: 12, h: 5 }],
  widgets: [
    {
      id: "w1",
      type: "table",
      datasource: {
        key: "top_categories_by_spend",
        dimensions: ["category"],
        metrics: ["expense"],
        filters: {},
      },
      style: { title: "Waar het geld heen ging" },
    },
  ],
} as unknown as ReportTemplateConfig;

const ANSWER: ReportResolvedWidget[] = [
  {
    widget_id: "w1",
    widget_type: "table",
    datasource_key: "top_categories_by_spend",
    total_rows: 1,
    dataset: [{ category: "Boodschappen", expense: 120 }],
  } as unknown as ReportResolvedWidget,
];

function sheet(filterLine: string | null) {
  return renderWithI18n(
    <LayoutGridCanvas
      config={CONFIG}
      resolvedWidgets={ANSWER}
      period={{ fromDate: "2026-08-01", toDate: "2026-08-31" }}
      templateName="Huishoudelijke cashflow"
      templateDescription=""
      selectedWidgetId={null}
      onSelect={() => {}}
      onReorder={() => {}}
      onDelete={() => {}}
      filtered={Boolean(filterLine)}
      filterLine={filterLine}
    />,
  ).container;
}

describe("a filtered report says so on the sheet", () => {
  it("prints the whole line in the report head, and the word in the footer", () => {
    const container = sheet("zonder Zakelijke rekening · zonder Vakantie");

    const line = container.querySelector("[data-paper-filter-line]");
    expect(
      line,
      "her ruling of 30 August: the filters stand as a line in the report head",
    ).not.toBeNull();
    expect(line?.textContent).toContain("zonder Zakelijke rekening");
    expect(line?.textContent).toContain("zonder Vakantie");

    /* THE SIGNAL EVERYWHERE, THE LINE ONCE — her split. A reader holding page 3 has to be able to
       tell it came out of a filtered report without holding page 1.

       ASSERTED AGAINST THE UNFILTERED SHEET rather than against a word: the provider decides which
       language these tests render in, and pinning the Dutch spelling here would make this file fail
       on a locale change instead of on the defect it is about. */
    const footers = Array.from(container.querySelectorAll("footer")).map(
      (f) => f.textContent ?? "",
    );
    const quiet = Array.from(sheet(null).querySelectorAll("footer")).map(
      (f) => f.textContent ?? "",
    );
    expect(footers.length).toBeGreaterThan(0);
    expect(footers.length).toBe(quiet.length);
    expect(
      footers.every((text, index) => text.length > (quiet[index] ?? "").length),
      "every page of a filtered report carries the signal, not just page 1",
    ).toBe(true);
  });

  it("says nothing at all when nothing is filtered", () => {
    const container = sheet(null);
    expect(container.querySelector("[data-paper-filter-line]")).toBeNull();
  });
});
