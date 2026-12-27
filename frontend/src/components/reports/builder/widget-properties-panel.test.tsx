import { render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import en from "@/lib/i18n/messages/en.json";
import type { ReportTemplateWidget } from "@/lib/types";

import { WidgetPropertiesPanel } from "./widget-properties-panel";

vi.mock("@/lib/i18n/context", () => ({
  useT: () => (key: string) => key,
}));

describe("WidgetPropertiesPanel regressions", () => {
  const baseWidget: ReportTemplateWidget = {
    id: "widget_cashflow",
    type: "bar",
    datasource: {
      key: "cashflow_by_category",
      dimensions: ["month", "category"],
      metrics: ["amount", "income"],
      filters: { limit: 200, exclude_internal: true },
    },
    style: { title: "Cashflow" },
  };

  it("renders fallback datasource and field labels when i18n keys are missing", () => {
    render(<WidgetPropertiesPanel widget={baseWidget} onChange={vi.fn()} />);

    /* SCOPED, because "Cashflow" is now on the panel twice and for two different reasons: the
       DATASOURCE's fallback label, which is what this test is about, and the block's own title,
       which the header started showing so the panel names the block the reader can see (#688).
       `getByText` matching both is the test meeting a second fact, not a defect. */
    const datasource = screen.getByRole("combobox", {
      name: "reports.builderUi.fieldDatasource",
    });
    expect(datasource.textContent).toContain("Cashflow");
    /* THE DATASOURCE'S DESCRIPTION IS GONE, not renamed. Her panel carries one paragraph of prose
       and it explains the choice just made; a sentence under every source is the panel talking
       when it should be listing. The fallback path this test is about is still exercised by the
       label above and the two field names below. */
    expect(screen.getByText("Month")).toBeInTheDocument();
    expect(screen.getByText("Amount")).toBeInTheDocument();
  });

  it("gives the note block a delete button and a heading toggle that read as words, not keys", () => {
    /* Both labels rendered raw keys for as long as the note block existed — `deleteWidget` and
       `note.showHeading` were in no locale file — because nothing rendered this inspector. */
    const note: ReportTemplateWidget = {
      id: "widget_note",
      type: "note",
      datasource: { key: "none", dimensions: [], metrics: [], filters: {} },
      style: { text: "" },
    } as ReportTemplateWidget;
    render(<WidgetPropertiesPanel widget={note} onChange={vi.fn()} onDelete={vi.fn()} />);

    expect(screen.getByRole("button", { name: "common.widgetDeleteAria" })).toBeInTheDocument();
    expect(screen.getByText("reports.builderUi.note.showHeading")).toBeInTheDocument();
    expect(screen.queryByText("reports.builderUi.deleteWidget")).toBeNull();
  });

  it("offers the note its width — full row or half — and nothing a note cannot use (§22)", () => {
    const note: ReportTemplateWidget = {
      id: "widget_note",
      type: "note",
      datasource: { key: "none", dimensions: [], metrics: [], filters: {} },
      style: { text: "" },
    } as ReportTemplateWidget;
    const onPick = vi.fn();
    render(
      <WidgetPropertiesPanel
        widget={note}
        onChange={vi.fn()}
        onDelete={vi.fn()}
        span={{ w: 6, onPick }}
      />,
    );
    const half = screen.getByRole("button", { name: "reports.builderUi.note.widthHalf" });
    const full = screen.getByRole("button", { name: "reports.builderUi.note.widthFull" });
    expect(half.getAttribute("aria-pressed")).toBe("true");
    full.click();
    expect(onPick).toHaveBeenCalledWith(12);
    expect(screen.getByText("reports.builderUi.note.readsNothing")).toBeInTheDocument();
    /* No source, no segmentation, no period — a choice that does nothing is worse than a missing one. */
    expect(
      screen.queryByRole("combobox", { name: "reports.builderUi.fieldDatasource" }),
    ).toBeNull();
  });

  it("gives a donut three legend choices, and no name-only fourth (§20)", () => {
    const pie: ReportTemplateWidget = {
      ...baseWidget,
      id: "widget_pie",
      type: "pie",
    } as ReportTemplateWidget;
    const { container } = render(<WidgetPropertiesPanel widget={pie} onChange={vi.fn()} />);
    const chips = Array.from(
      container.querySelectorAll('[data-panel-field="legendValue"] button[aria-pressed]'),
    ).map((chip) => chip.textContent?.trim());
    expect(chips).toEqual(["Amount", "Percentage", "Both"]);
  });

  it("keeps datasource select discoverable via aria-label", () => {
    render(<WidgetPropertiesPanel widget={baseWidget} onChange={vi.fn()} />);

    expect(
      screen.getByRole("combobox", { name: "reports.builderUi.fieldDatasource" }),
    ).toBeInTheDocument();
  });
});

describe("her §26.6 — a block whose category no longer exists", () => {
  /* The planner produces `source_deleted` since 14 September; the panel owed the reader "de keuze
     om een andere bron te kiezen of het blok te verwijderen" and gave nothing — the box was
     deliberately left out while the reason could not arrive. */
  const sparkline: ReportTemplateWidget = {
    id: "widget_spark",
    type: "sparkline",
    datasource: {
      key: "cashflow_by_category",
      dimensions: ["month"],
      metrics: ["expense"],
      filters: { category_id: "cat_gone" },
    },
    style: { title: "" },
  } as ReportTemplateWidget;

  it("names the deleted category and offers to delete the block", () => {
    const onDelete = vi.fn();
    render(
      <WidgetPropertiesPanel
        widget={sparkline}
        onChange={vi.fn()}
        onDelete={onDelete}
        emptyReason="source_deleted"
      />,
    );
    const box = document.querySelector('[data-block-solution="source_deleted"]');
    expect(box).not.toBeNull();
    expect(box?.textContent).toContain("reports.builderUi.inspector.sourceDeletedTitle");
    expect(box?.textContent).toContain("reports.builderUi.inspector.sourceDeletedBody");
    const action = box?.querySelector("button");
    expect(action?.textContent).toBe("reports.builderUi.deleteWidget");
    action?.click();
    expect(onDelete).toHaveBeenCalledTimes(1);
  });

  /* #1269 RULE 47 — THE CHIP IS THE STAMP. The panel lit what the widget ASKED, and a fresh block
     asked 200: a number none of her four chips carries, so nothing was lit while the server drew
     its own default. The chips now read the limit the stamp says applied. */
  const table: ReportTemplateWidget = {
    id: "widget_table",
    type: "table",
    datasource: {
      key: "top_merchants",
      dimensions: ["merchant"],
      metrics: ["amount"],
      filters: { exclude_internal: true },
    },
    style: { title: "Merchants" },
  };

  it("lights the chip the stamp says applied, not the one the widget asked", () => {
    render(
      <WidgetPropertiesPanel
        widget={{
          ...table,
          datasource: {
            key: "top_merchants",
            dimensions: ["merchant"],
            metrics: ["amount"],
            filters: { limit: 50 },
          },
        }}
        onChange={vi.fn()}
        appliedLimit={25}
      />,
    );
    expect(screen.getByRole("button", { name: "25" }).getAttribute("aria-pressed")).toBe("true");
    expect(screen.getByRole("button", { name: "50" }).getAttribute("aria-pressed")).toBe("false");
  });

  it("lights none when what applied is not one of the four, rather than a wrong one", () => {
    render(<WidgetPropertiesPanel widget={table} onChange={vi.fn()} appliedLimit={24} />);
    for (const name of ["10", "25", "50"]) {
      expect(screen.getByRole("button", { name }).getAttribute("aria-pressed")).toBe("false");
    }
  });
});

describe("the English fallback for a field name (#1782)", () => {
  it("names the net-worth metric in English when no locale holds its key", () => {
    render(
      <WidgetPropertiesPanel
        widget={{
          id: "widget_worth",
          type: "line",
          datasource: {
            key: "net_worth_history",
            dimensions: ["month"],
            metrics: ["net_worth"],
            filters: {},
          },
          style: { title: "Worth" },
        }}
        onChange={vi.fn()}
      />,
    );
    const named = screen.getAllByText(en.reports.builderUi.fieldLabel.net_worth);
    expect(named.length).toBeGreaterThan(0);
  });

  it("names a holding's value in the base currency, never in a fixed one (#1928)", () => {
    render(
      <WidgetPropertiesPanel
        widget={{
          id: "widget_holdings",
          type: "line",
          datasource: {
            key: "investment_value_history",
            dimensions: ["month"],
            metrics: ["value_eur"],
            filters: {},
          },
          style: { title: "Holdings" },
        }}
        onChange={vi.fn()}
      />,
    );
    expect(screen.getAllByText(en.reports.builderUi.fieldLabel.value_eur).length).toBeGreaterThan(
      0,
    );
    expect(screen.queryAllByText(/EUR|€/)).toEqual([]);
  });
});
