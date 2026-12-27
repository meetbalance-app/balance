/**
 * Her fourteen, and the two that still cannot honestly be built.
 *
 * `spec/sjablonen-14.md` lists fourteen templates with a scope, a block count and a layout. Twelve
 * now map onto a datasource the planner has — ten always did, and `Vaste lasten` and `Abonnementen`
 * joined them once the recurring detector learned to answer inside a scope. Two do not:
 * `Spaardoelen` needs a series per goal where the app stores one goal per account, and
 * `Belastingoverzicht` needs a deductibility classification that exists nowhere in the product.
 * Her B3 (3 September) says what the shelf does about that: it shows the twelve, and one line
 * under the list names the two that wait for data. The two presets of ours that used to fill the
 * shelf out to fourteen went with that line (the owner's decision, 13 September).
 *
 * WHAT THIS PINS IS THE COMPOSITION, so it cannot drift back quietly: her twelve stand in HER
 * ORDER, with her eighth and twelfth in their own places rather than appended where a swap
 * happened to leave them; nothing of ours pads the shelf; and no template reads a datasource that
 * does not exist, which is the failure this whole exercise is against — a report whose name says
 * one thing and whose blocks read another.
 *
 * THIS FILE WENT RED ON THE SWAP AND THAT WAS THE POINT. Making it green by editing the expected
 * array would have left two templates in the wrong place in a library people read by position.
 */
import { readFileSync } from "node:fs";
import { join } from "node:path";

import { describe, expect, it } from "vitest";

import { presetTextKey, REPORT_TEMPLATE_PRESETS, scopeOfConfig } from "./template-presets";

/** Every key the planner answers. A block on anything else resolves to nothing at all. */
const DATASOURCES = new Set([
  "balance_statement",
  "budget_vs_actual_envelope",
  "cashflow_by_account",
  "cashflow_by_category",
  "cashflow_statement",
  "formula",
  "income_vs_expense_trend",
  "investment_value_history",
  "money_flow",
  "net_worth_history",
  "profit_loss",
  "top_categories_by_spend",
  "top_merchants_by_volume",
  "transaction_volume_trend",
  // The two that answer the recurring detector inside the report's scope.
  "fixed_costs",
  "subscriptions",
]);

const HERS = [
  "household_cashflow",
  "net_worth_year",
  "income_statement",
  "spending_pattern",
  "counterparties",
  "month_comparison",
  "budget_vs_actual",
  "fixed_costs", // her eighth
  "quarterly_report",
  "investment_allocation",
  "subscriptions", // her twelfth
  "wealth_by_year",
];

describe("the shelf", () => {
  it("opens on her twelve, in her order, and nothing else", () => {
    expect(REPORT_TEMPLATE_PRESETS.map((preset) => preset.id)).toEqual(HERS);
  });

  it("promises no fixed/variable split it does not draw, and both source locales carry the sentence", () => {
    /* Her library card promised the split; the planner has none (owner, 13 September: reword,
       the split is post-launch). The key IS the text, so both source locales are read by the slug. */
    const pl = REPORT_TEMPLATE_PRESETS.find((entry) => entry.id === "income_statement")!;
    expect(pl.description).not.toMatch(/fixed|variable/i);
    const slug = presetTextKey(pl.description).replace("reports.builderUi.presetText.", "");
    const read = (locale: string) =>
      (
        JSON.parse(
          readFileSync(join(process.cwd(), `src/lib/i18n/messages/${locale}.json`), "utf8"),
        ) as { reports: { builderUi: { presetText: Record<string, string> } } }
      ).reports.builderUi.presetText[slug];
    expect(read("en"), "en.json carries the key the slug derives").toBe(pl.description);
    expect(read("nl"), "nl.json carries a hand-written sentence under the same key").toMatch(/\S/);
    expect(read("nl")).not.toMatch(/vaste|variabele/i);
  });

  it("reads nothing the planner cannot answer", () => {
    /* THE FAILURE THIS IS AGAINST: a template whose name says one thing and whose blocks read
       another. A block on an unknown key resolves to nothing, so the row would draw an empty
       report under a confident title. */
    for (const preset of REPORT_TEMPLATE_PRESETS) {
      for (const widget of preset.config.widgets) {
        const key = widget.datasource?.key ?? "";
        expect(DATASOURCES.has(key), `${preset.id} reads ${key || "(nothing)"}`).toBe(true);
      }
    }
  });

  it("gives every block a metric its own datasource carries", () => {
    /* A metric the source does not hand back is the other half of the same defect: the block
       resolves, and then draws a heading over a column that is not there. */
    const METRICS: Record<string, string[]> = {
      balance_statement: ["amount"],
      /* Both recurring sources return the same four: what a charge costs per month and per year,
         what was actually paid in a month, and how many payments established it. */
      fixed_costs: ["monthly_equivalent", "annual_cost", "amount", "occurrences"],
      subscriptions: ["monthly_equivalent", "annual_cost", "amount", "occurrences"],
      /* `utilization_pct` IS RETURNED AND IS NOT OFFERED, and the two lists disagreeing is how this
         line came to be written twice. `report_planner.py:942` computes it for this source; the
         inspector's own `DATASOURCE_OPTIONS` does not list it, so a reader who removes that metric
         from Begroting tegen werkelijkheid cannot put it back. The list here describes what the PLANNER returns,
         because that is what "a metric the block can draw" means; the panel's gap is logged. */
      budget_vs_actual_envelope: ["budget", "actual", "variance", "utilization_pct"],
      cashflow_by_account: ["income", "expense", "net", "amount", "transaction_count"],
      cashflow_by_category: ["amount", "income", "expense", "net"],
      cashflow_statement: ["amount", "previous", "delta_pct"],
      formula: ["value"],
      income_vs_expense_trend: [
        "income",
        "expense",
        "net",
        "amount",
        "volume",
        "transaction_count",
      ],
      investment_value_history: ["value_eur", "position_count"],
      money_flow: ["amount"],
      net_worth_history: ["net_worth", "snapshot_count"],
      profit_loss: ["amount", "previous", "delta_pct"],
      top_categories_by_spend: ["expense", "transaction_count", "income", "amount"],
      top_merchants_by_volume: ["amount", "transaction_count"],
      transaction_volume_trend: ["transaction_count", "volume", "income", "expense", "net"],
    };
    for (const preset of REPORT_TEMPLATE_PRESETS) {
      for (const widget of preset.config.widgets) {
        const key = widget.datasource?.key ?? "";
        for (const metric of widget.datasource?.metrics ?? []) {
          expect(METRICS[key]?.includes(metric), `${preset.id}: ${key} has no ${metric}`).toBe(
            true,
          );
        }
      }
    }
  });

  it("keeps her block counts where the layout could carry them", () => {
    /* Her table gives each template a block count. Where a template is hers, ours matches it — and
       where it does not, the difference is a substitution this file's header names rather than a
       drift nobody noticed. */
    const HER_COUNTS: Record<string, number> = {
      household_cashflow: 6,
      net_worth_year: 5,
      income_statement: 4,
      spending_pattern: 4,
      counterparties: 3,
      month_comparison: 5,
      budget_vs_actual: 6,
      quarterly_report: 7,
      investment_allocation: 4,
      wealth_by_year: 4,
    };
    for (const [id, count] of Object.entries(HER_COUNTS)) {
      const preset = REPORT_TEMPLATE_PRESETS.find((item) => item.id === id);
      expect(preset?.config.widgets.length, `${id} carries her block count`).toBe(count);
    }
  });

  it("opens every template on a block that takes the whole row", () => {
    /* HER TWO SENTENCES DISAGREE, and the more specific one wins.
     *
     * Her rules list says "een geldstroom, een overzicht en een tabel krijgen altijd de volle rij"
     * — but her own layout column pairs them: template 2 is "donut allocatie + tabel bewegingen",
     * two blocks on one row. The general sentence cites `ANTWOORD-geldstroomtekening.md` §3, which
     * is about the money flow; the layout column is written per template and is the later, denser
     * statement. So what holds everywhere is: a MONEY FLOW always takes the row, and every
     * template opens on a block that does — which is what every one of her fourteen layouts says
     * in its first clause.
     *
     * Asserted on the SHIPPED configs, not only on the function that makes new blocks — which is
     * how the one preset that was carried over unchanged was found sitting at eight twelfths. */
    for (const preset of REPORT_TEMPLATE_PRESETS.filter((item) => HERS.includes(item.id))) {
      const lead = preset.config.layout[0];
      expect(lead?.w, `${preset.id} opens on a full row`).toBe(12);
      for (const widget of preset.config.widgets) {
        if (widget.type !== "sankey") continue;
        const slot = preset.config.layout.find((item) => item.widgetId === widget.id);
        expect(slot?.w, `${preset.id}: a money flow takes the row`).toBe(12);
      }
    }
  });

  it("answers a scope chip, all three of them across the shelf", () => {
    const scopes = REPORT_TEMPLATE_PRESETS.map((preset) => scopeOfConfig(preset.config));
    expect(new Set(scopes).size).toBe(3);
  });

  /* HER OWN COLUMN, NOT OURS. `spec/sjablonen-14.md` files every template under one of three
     scopes, and until 2 September this was a majority vote of the datasources — which makes her
     flagship a SPENDING report, because three of `Huishoudelijke cashflow`'s six blocks read a
     spending source and only two read cashflow. The vote happened to land on cashflow while one
     block was grouped by month, so nothing said it was wrong until that block's dimension changed.
     Asserted against her table so the function cannot drift back into having its own opinion. */
  it("files every template where her own table files it", () => {
    const HER_SCOPES: Record<string, string> = {
      household_cashflow: "cashflow",
      net_worth_year: "wealth",
      income_statement: "cashflow",
      spending_pattern: "spending",
      counterparties: "spending",
      month_comparison: "cashflow",
      budget_vs_actual: "spending",
      fixed_costs: "spending",
      quarterly_report: "cashflow",
      investment_allocation: "wealth",
      subscriptions: "spending",
      wealth_by_year: "wealth",
    };
    for (const [id, scope] of Object.entries(HER_SCOPES)) {
      const preset = REPORT_TEMPLATE_PRESETS.find((item) => item.id === id);
      expect(preset, `${id} is on the shelf`).toBeDefined();
      expect(scopeOfConfig(preset!.config), `${id} is filed under ${scope}`).toBe(scope);
    }
  });
});
