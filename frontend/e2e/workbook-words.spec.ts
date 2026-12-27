import { test, expect } from "@playwright/test";

/**
 * A SCHEDULED WORKBOOK'S WORDS COME FROM THE BUILT SERVER (#1790).
 *
 * An xlsx schedule has no reader to send the workbook's words, so the dispatcher asks
 * `/render/workbook-labels` for them in the schedule's language. The unit tests call the route's
 * handler directly, where a `"use client"` module is just a module; in the built server a function
 * from one is a reference that cannot be called, and the route would answer 500 while every unit
 * test stayed green. So the built route is asked once here, with the machine token the backend
 * sends (the harness and CI export it; without one, outside production, the route lets it by).
 */
test("the workbook-labels route answers in the schedule's language", async ({ request }) => {
  const token = process.env.API_TOKEN ?? "";
  const res = await request.post("/render/workbook-labels", {
    headers: token ? { authorization: `Bearer ${token}` } : {},
    data: {
      locale: "nl",
      titles: { w1: "Allocation by kind" },
      widgets: [
        {
          widget_id: "w1",
          widget_type: "table",
          total_rows: 3,
          dataset: [{ category: "Groceries", expense: null }],
        },
      ],
    },
  });
  expect(res.status()).toBe(200);
  const { labels, titles } = (await res.json()) as {
    labels: Record<string, string>;
    titles: Record<string, string>;
  };
  expect(labels.overview).toBe("Rapport");
  expect(labels["column.category"]).toBe("Categorie");
  expect(labels["rest.w1"]).toBe("de overige 2");
  expect(titles.w1).toBe("Allocatie per soort");
});
