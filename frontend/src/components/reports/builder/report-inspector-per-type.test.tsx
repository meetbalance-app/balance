/**
 * The inspector per block type — her `BOUWERSCHERM.md` §20.
 *
 * "Het frame is constant: titel bovenaan, periode als laatste veld, verwijderen onderaan.
 * Daartussen zit het type." Until this, one panel served eleven types: a table was offered a row
 * of chart series and a KPI a row limit, and neither of them draws one.
 *
 * WHAT THESE ASSERT IS ORDER AND MEMBERSHIP, not appearance. The frame is three positions and the
 * middle is a set — so the tests read the rendered labels as a LIST and check where the first and
 * last sit, and which of the middle ones are there for this type and not for that one.
 */
import { screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import type { ReportTemplateWidget } from "@/lib/types";
import { renderWithI18n } from "@/test/render";
import en from "@/lib/i18n/messages/en.json";

import { WidgetPropertiesPanel } from "./widget-properties-panel";

/* THE REAL CORPUS, not a mock that echoes the key. Half of this panel's labels go through a
   `tr(t, key, fallback)` helper that returns the FALLBACK when the key does not resolve — so a
   mocked translator makes those labels read "Series" and the rest read the key, and a test written
   against that is measuring the mock. These read what a reader reads. */
const B = en.reports.builderUi;
const render = renderWithI18n;

function widgetOf(type: string, datasourceKey = "cashflow_by_category"): ReportTemplateWidget {
  return {
    id: "w1",
    type,
    datasource: {
      key: datasourceKey,
      dimensions: ["month"],
      metrics: ["amount"],
      filters: {},
    },
    style: { title: "" },
  } as unknown as ReportTemplateWidget;
}

/** Every field label the panel drew, in the order it drew them. */
function labelsOf(container: HTMLElement): string[] {
  return Array.from(container.querySelectorAll(".panel-field-label")).map((el) =>
    (el.textContent ?? "").trim(),
  );
}

describe("the frame is constant", () => {
  it.each(["table", "bar", "pie", "kpi", "sankey", "statement"])(
    "puts the title first and the period last, on a %s",
    (type) => {
      const { container, unmount } = render(
        <WidgetPropertiesPanel widget={widgetOf(type)} onChange={vi.fn()} onDelete={vi.fn()} />,
      );
      const labels = labelsOf(container);
      expect(labels[0]).toBe(B.fieldTitle);
      expect(labels[labels.length - 1]).toBe(B.fieldPeriod);
      unmount();
    },
  );

  it("ends on the block's own destructive action, under the period", () => {
    const { container, unmount } = render(
      <WidgetPropertiesPanel widget={widgetOf("bar")} onChange={vi.fn()} onDelete={vi.fn()} />,
    );
    const text = container.textContent ?? "";
    expect(text.indexOf(B.fieldPeriod)).toBeLessThan(text.indexOf(en.common.widgetDeleteAria));
    unmount();
  });

  it.each([
    ["bar", "cashflow_by_category"],
    ["note", "cashflow_by_category"],
    ["sparkline", "net_worth_history"],
  ])("draws Widget verwijderen at 11.5px, the step of sluiten (her A6), on a %s", (type, key) => {
    /* Her A6 moved it from 12 to 11,5 — "dezelfde soort tekst als sluiten". Measured 13
       September: all three inspectors drew it at 12,5. */
    const { unmount } = render(
      <WidgetPropertiesPanel widget={widgetOf(type, key)} onChange={vi.fn()} onDelete={vi.fn()} />,
    );
    const remove = screen.getByRole("button", { name: en.common.widgetDeleteAria });
    expect(remove.className).toContain("text-[11.5px]");
    expect(remove.className).not.toContain("text-[12.5px]");
    unmount();
  });

  it("says the block follows the report's window rather than offering a dead switch", () => {
    /* Her second state — *"Eigen periode"* — is a per-block window the config has no field for. A
       switch with one working side would be the one thing §20 forbids: "Alles hier verandert het
       papier." So the slot carries the sentence, and the switch is owed. */
    render(<WidgetPropertiesPanel widget={widgetOf("bar")} onChange={vi.fn()} />);
    expect(screen.getByText(B.periodFollowsReport)).toBeInTheDocument();
  });
});

describe("between the frame sits the type", () => {
  it("calls the two pill rows Series and Group by on a bar chart", () => {
    const { container, unmount } = render(
      <WidgetPropertiesPanel widget={widgetOf("bar")} onChange={vi.fn()} />,
    );
    const labels = labelsOf(container);
    expect(labels).toContain(B.fieldSeries);
    expect(labels).toContain(B.fieldGroupBy);
    expect(labels).not.toContain(B.rowsLimit);
    unmount();
  });

  it("calls it Segmentation on a donut, and caps its segments", () => {
    const { container, unmount } = render(
      <WidgetPropertiesPanel widget={widgetOf("pie")} onChange={vi.fn()} />,
    );
    const labels = labelsOf(container);
    expect(labels).toContain(B.fieldSegmentation);
    expect(labels).toContain(B.fieldSegments);
    expect(labels).not.toContain(B.fieldGroupBy);
    unmount();
  });

  it("calls it The figure on a KPI, and offers it no rows at all", () => {
    const { container, unmount } = render(
      <WidgetPropertiesPanel widget={widgetOf("kpi")} onChange={vi.fn()} />,
    );
    const labels = labelsOf(container);
    expect(labels).toContain(B.fieldTheFigure);
    expect(labels).not.toContain(B.rowsLimit);
    expect(labels).not.toContain(B.fieldSegments);
    unmount();
  });

  it("calls it Columns on a table, and gives the table its rows", () => {
    const { container, unmount } = render(
      <WidgetPropertiesPanel widget={widgetOf("table")} onChange={vi.fn()} />,
    );
    const labels = labelsOf(container);
    expect(labels).toContain(B.fieldColumns);
    expect(labels).toContain(B.rowsLimit);
    unmount();
  });

  it("gives a statement no segmentation — a result sheet's layout is fixed", () => {
    /* Her §20, in her own words: "Geen segmentatie: de indeling van een resultaatstaat ligt vast." */
    const { container, unmount } = render(
      <WidgetPropertiesPanel widget={widgetOf("statement", "profit_loss")} onChange={vi.fn()} />,
    );
    const labels = labelsOf(container);
    expect(labels).not.toContain(B.fieldSegmentation);
    expect(labels).not.toContain(B.fieldGroupBy);
    unmount();
  });

  it("does not hand every type the same panel — a table and a KPI differ", () => {
    /* THE ASSERTION THAT WOULD HAVE FAILED BEFORE §20, and the reason it is written as a
       comparison: each of the tests above passes on the old one-shape panel too, because that
       panel showed everything to everyone. Only the difference between two types can tell the
       two designs apart. */
    const table = render(<WidgetPropertiesPanel widget={widgetOf("table")} onChange={vi.fn()} />);
    const tableLabels = labelsOf(table.container);
    table.unmount();
    const kpi = render(<WidgetPropertiesPanel widget={widgetOf("kpi")} onChange={vi.fn()} />);
    const kpiLabels = labelsOf(kpi.container);
    kpi.unmount();
    expect(tableLabels).not.toEqual(kpiLabels);
  });
});

describe("an empty title is not an error", () => {
  it("offers the type's own name as the placeholder", () => {
    /* Her builder spec, §20, as built on 2 September 2026 (#772): "de standaardnaam van het type
       verschijnt als placeholder en staat ook zo op papier." */
    render(<WidgetPropertiesPanel widget={widgetOf("pie")} onChange={vi.fn()} />);
    const field = screen.getByDisplayValue("");
    expect(field).toHaveAttribute("placeholder", B.widgetType.pie.label);
  });
});

describe("the panel does not carry what she leaves out", () => {
  it.each(["table", "bar", "pie", "kpi", "sankey"])(
    "offers no manual axis range, no per-series colour and no font size on a %s",
    (type) => {
      /* Her §20's own list of what is deliberately absent, with her reason for the first: "een
         afgesneden as maakt van 3%% een verdubbeling, en op papier valt dat niet te controleren." */
      const { container, unmount } = render(
        <WidgetPropertiesPanel widget={widgetOf(type)} onChange={vi.fn()} />,
      );
      const labels = labelsOf(container).join(" ");
      expect(labels).not.toMatch(/axisRange|seriesColor|fontSize|secondAxis/i);
      unmount();
    },
  );

  it("offers the custom kerncijfer no colour choice: the sign rule decides the ink", () => {
    /* Her §20 leaves "kleur per reeks" out; her KPI drawing carries no colour field; a saved
       `color_mode` is still read on paper but the panel no longer writes one (14 September). */
    const { container, unmount } = render(
      <WidgetPropertiesPanel widget={widgetOf("custom_kpi", "formula")} onChange={vi.fn()} />,
    );
    // The key itself is gone from every locale; the panel can no longer even name the field.
    expect(container.querySelector('[aria-label="Color"]')).toBeNull();
    expect(labelsOf(container).join(" ")).not.toMatch(/\bColou?r\b/);
    unmount();
  });

  it("offers no chart-type picker, which is a keep that was overruled", () => {
    /* THIS ASSERTION WAS THE OTHER WAY AROUND, AND THE REVERSAL IS THE OWNER'S. It read as a
       logged keep: her `inspecteur per bloktype` drawing has no type picker, ours did, and the
       reason given was that removing it makes a block's picture unchangeable after adding.

       What the keep did not weigh is what it cost on the page. Her §20 states the frame — "titel
       bovenaan, periode als laatste veld, verwijderen onderaan; daartussen zit het type" — and
       lists per type what may stand in between; chart type is in none of the seven rows. Ours
       drew eleven of them over four rows directly under the title, the loudest thing in a column
       284px wide, in a panel that was already three times the height of hers.

       THE LOSS IS REAL AND IS NOT HIDDEN: a block's picture now comes from the block you add, and
       cannot be changed afterwards. That is her shape. Putting it back is one row of markup. */
    const { container } = render(
      <WidgetPropertiesPanel widget={widgetOf("bar")} onChange={vi.fn()} />,
    );
    expect(labelsOf(container)).not.toContain(B.fieldWidgetType);
    expect(container.querySelector("[data-widget-type-picker]")).toBeNull();
  });
});

/**
 * Her §20 per type, the four rows the inventory of 20 September 2026 found still open: the amount
 * column is fixed on a table (row 31), the id columns are not on offer (they ride with the name
 * since #1135), `Week` is a grain a chart can group by, and the flow asks her three questions and
 * nothing else.
 */
describe("the panel's fields say what her §20 says (20 September 2026)", () => {
  it("keeps the amount column fixed on a table, right, and will not let it leave", () => {
    const onChange = vi.fn();
    const { container, unmount } = render(
      <WidgetPropertiesPanel widget={widgetOf("table")} onChange={onChange} />,
    );
    const fixed = container.querySelector("[data-fixed-column]") as HTMLElement | null;
    expect(fixed).not.toBeNull();
    expect(fixed!.getAttribute("aria-pressed")).toBe("true");
    expect(fixed!.getAttribute("aria-disabled")).toBe("true");
    expect(fixed!.textContent).toContain(B.fieldLabel.amount);
    expect(fixed!.textContent).toContain(B.fixedRight);
    fixed!.click();
    expect(onChange).not.toHaveBeenCalled();
    unmount();
  });

  it("offers no id column: the id rides beside the name and the paper skips it", () => {
    const { container, unmount } = render(
      <WidgetPropertiesPanel
        widget={widgetOf("table", "income_vs_expense_trend")}
        onChange={vi.fn()}
      />,
    );
    const pills = Array.from(container.querySelectorAll("[data-question-pill]")).map(
      (el) => el.textContent ?? "",
    );
    expect(pills.join(" ")).not.toMatch(/Category ID|Account ID/);
    unmount();
  });

  it("lets a chart group by week on the sources the planner knows it for", () => {
    for (const key of ["cashflow_by_category", "cashflow_by_account", "income_vs_expense_trend"]) {
      const { container, unmount } = render(
        <WidgetPropertiesPanel widget={widgetOf("bar", key)} onChange={vi.fn()} />,
      );
      // The tick glyph is always in the text (transparent when off); the label is what follows it.
      const pills = Array.from(container.querySelectorAll("[data-question-pill]")).map((el) =>
        (el.textContent ?? "").replace(/^\u2713/, ""),
      );
      expect(pills, key).toContain(B.fieldLabel.week);
      unmount();
    }
  });

  it("asks the flow her three questions and nothing else", () => {
    const { container, unmount } = render(
      <WidgetPropertiesPanel widget={widgetOf("sankey", "money_flow")} onChange={vi.fn()} />,
    );
    const labels = labelsOf(container).join(" ");
    expect(labels).not.toContain(B.fieldSegmentation);
    expect(labels).not.toContain(B.fieldSeries);
    unmount();
  });
});
