/**
 * A SCHEDULED WORKBOOK IS WRITTEN IN THE SCHEDULE'S LANGUAGE (#1790). An xlsx schedule sent no
 * words, so its workbook stayed English on a Dutch schedule; the dispatcher asks this route for the
 * words the export would have sent, and for the block titles a preset writes in English.
 */
import { describe, expect, it } from "vitest";

import type { NextRequest } from "next/server";

import { POST } from "./route";

function request(body: unknown): NextRequest {
  return { json: async () => body } as unknown as NextRequest;
}

const BLOCKS = [
  {
    widget_id: "w1",
    widget_type: "table",
    total_rows: 4,
    dataset: [{ category: "Groceries", category_id: "cat_groceries", expense: null }],
  },
];

describe("the workbook-labels route", () => {
  it("writes the workbook's words and titles in the schedule's language", async () => {
    const res = await POST(
      request({
        locale: "nl",
        titles: { w1: "Allocation by kind", w2: "My own title" },
        widgets: BLOCKS,
      }),
    );
    expect(res.status).toBe(200);
    const { labels, titles } = (await res.json()) as {
      labels: Record<string, string>;
      titles: Record<string, string>;
    };
    expect(labels.overview).toBe("Rapport");
    expect(labels["column.category"]).toBe("Categorie");
    expect(labels["type.table"]).toBe("Tabel");
    expect(labels["rest.w1"]).toBe("de overige 3");
    expect(titles, "a preset's title is translated, the reader's own stands").toEqual({
      w1: "Allocatie per soort",
      w2: "My own title",
    });
  });

  it("falls back to English for a language it does not carry", async () => {
    const res = await POST(request({ locale: "xx", titles: {}, widgets: BLOCKS }));
    const { labels } = (await res.json()) as { labels: Record<string, string> };
    expect(labels.overview).toBe("Report");
  });

  it("refuses a body that holds no list of blocks", async () => {
    expect((await POST(request({ locale: "nl", widgets: "w1" }))).status).toBe(400);
    expect((await POST(request({ locale: "nl", widgets: [{ widget_id: 1 }] }))).status).toBe(400);
  });
});
