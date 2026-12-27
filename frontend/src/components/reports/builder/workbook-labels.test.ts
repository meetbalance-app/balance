/**
 * THE WORKBOOK'S WORDS, ONE LIST FOR THE EXPORT AND THE SCHEDULE (#1790).
 *
 * The column head is a local copy of `formatDisplayLabel`, because the route that writes a
 * scheduled workbook's words runs on the server and the original lives in a client module. The
 * copy answers as the original does for every key either knows, with the dictionary and without
 * it, or the workbook's heading and the printed heading drift apart.
 */
import { readFileSync } from "node:fs";
import { resolve } from "node:path";

import { beforeAll, describe, expect, it } from "vitest";

import en from "@/lib/i18n/messages/en.json";
import { loadLocaleMessages } from "@/lib/i18n/messages";
import { translate } from "@/lib/i18n/translate";

import { formatDisplayLabel } from "./report-print-document";
import { columnHead, workbookLabels } from "./workbook-labels";

const english = (key: string, vars?: Record<string, string | number>) => translate("en", key, vars);
const dutch = (key: string, vars?: Record<string, string | number>) => translate("nl", key, vars);
const noDictionary = (key: string) => key;

beforeAll(async () => {
  await loadLocaleMessages("nl");
});

describe("the column head is the paper's", () => {
  it("answers as formatDisplayLabel for every key either knows", () => {
    const source = readFileSync(
      resolve(process.cwd(), "src/components/reports/builder/report-print-document.tsx"),
      "utf8",
    );
    const block = /const DISPLAY_LABELS: Record<string, string> = \{([^}]*)\}/.exec(source);
    expect(block, "DISPLAY_LABELS is no longer where this test reads it").not.toBeNull();
    const printed = [...(block?.[1] ?? "").matchAll(/^\s*(\w+):/gm)].map((m) => m[1] ?? "");
    expect(printed.length).toBeGreaterThan(10);
    const keys = [
      ...printed,
      ...Object.keys(en.reports.builderUi.fieldLabel),
      "monthly_equivalent",
      "a_column_nobody_named",
      "  padded_key  ",
      "",
    ];
    for (const t of [english, dutch, noDictionary]) {
      for (const key of keys) {
        expect(columnHead(key, t), key).toBe(formatDisplayLabel(key, t));
      }
    }
  });
});

describe("the words a workbook prints", () => {
  const blocks = [
    {
      widget_id: "w1",
      widget_type: "table",
      total_rows: 5,
      dataset: [
        { category: "Groceries", category_id: "cat_groceries", expense: null },
        { category: "Uncategorized", category_id: null, expense: null },
      ],
    },
    {
      widget_id: "w2",
      widget_type: "sankey",
      total_rows: 1,
      dataset: [{ source: "Income", target: "Savings", amount: null }],
    },
  ];

  it("are the reader's, in the reader's language", () => {
    const words = workbookLabels(blocks, dutch);
    expect(words.overview).toBe("Rapport");
    expect(words.sheet).toBe("Tabblad");
    expect(words["column.category"]).toBe("Categorie");
    expect(words["column.expense"]).toBe("Uitgaven");
    expect(words["type.table"]).toBe("Tabel");
    expect(words["rest.w1"], "the block was cut: three rows left out").toBe("de overige 3");
    expect(words["rest.w2"], "a block that was not cut has no rest line").toBeUndefined();
    expect(words["cell.source.Income"]).toBe("Inkomsten");
  });

  it("are the English source for an English reader", () => {
    const words = workbookLabels(blocks, english);
    expect(words.overview).toBe("Report");
    expect(words["rest.w1"]).toBe("the other 3");
  });
});
