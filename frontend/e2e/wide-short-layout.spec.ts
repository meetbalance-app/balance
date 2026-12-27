import { expect, test, type Page } from "@playwright/test";
import {
  addManualRow,
  createManualAccount,
  csrfHeaders,
  deleteAccount,
  RUN_TAG,
} from "./helpers/ledger";

/**
 * A WIDE, SHORT SCREEN GETS THE BOARD'S ROWS SIDE BY SIDE, AND NOTHING SPILLS SIDEWAYS.
 *
 * A foldable opened flat and held sideways is about 890-950 CSS px wide and only 580-630 tall
 * (WebKit's own table for one such phone: 951 × 585-620). Under lg's 1024 the board stacked Net
 * worth over Safe to spend and spent the whole first screen on two numbers. From 860 the pair and
 * the four-cell stat bar stand in a row; below it (a portrait tablet at 768 or 820) they stay as
 * they were. Sizes are CSS viewports, not devices — the rule is a width, never a model.
 *
 * The rest of the board splits at the same 860: Money flow beside Spending pulse, and the masonry
 * in two columns (three from 1280). Before, those two waited for 1280 and 1024, so a wide, short
 * screen showed a pair on top and then one 460px column with an empty half beside it. Every row
 * now starts at the header's left edge and ends at the same right edge as the others.
 *
 * The balance is seven figures on purpose: the widest number a card has to hold is the case that
 * would overlap first.
 */

test.describe.configure({ mode: "serial" });

let acct = "";
test.beforeAll(async ({ request }) => {
  const h = await csrfHeaders(request);
  acct = await createManualAccount(request, h, {
    iban: `E2EWIDE${RUN_TAG.toUpperCase()}`,
    name: `Wide ${RUN_TAG}`,
    balance: 1234567.89,
  });
  for (const [amount, name] of [
    [3200, "Employer"],
    [-1150, "Landlord"],
    [-84.5, "Grocer"],
    // Five figures: the amount column's widest everyday case (#2588).
    [-12345.67, "Contractor"],
  ] as const) {
    await addManualRow(request, h, {
      account_id: acct,
      amount,
      counterparty_name: `${name} ${RUN_TAG}`,
    });
  }
});
test.afterAll(async ({ request }) => {
  if (acct) await deleteAccount(request, await csrfHeaders(request), acct);
});

type Box = { left: number; right: number; top: number; bottom: number; sw: number; cw: number };

async function rowBoxes(page: Page, row: "kpi" | "stats" | "flow" | "masonry"): Promise<Box[]> {
  const el = page
    .locator(row === "masonry" ? "[data-masonry]" : `[data-board-row="${row}"]`)
    .first();
  await expect(el).toBeVisible();
  // A child laid out of the flow is an overlay, not a cell: the stat bar's empty-band line sits
  // absolutely over its cells on a month with no bookings yet (the 1st), and would count as a fifth.
  return el.evaluate((node) =>
    [...node.children]
      .filter((c) => !["absolute", "fixed"].includes(getComputedStyle(c).position))
      .map((c) => {
        const r = c.getBoundingClientRect();
        return {
          left: r.left,
          right: r.right,
          top: r.top,
          bottom: r.bottom,
          sw: c.scrollWidth,
          cw: c.clientWidth,
        };
      }),
  );
}

async function noSidewaysSpill(page: Page) {
  const { sw, iw } = await page.evaluate(() => ({
    sw: document.documentElement.scrollWidth,
    iw: window.innerWidth,
  }));
  expect(sw, "the page scrolls sideways").toBeLessThanOrEqual(iw);
}

function sideBySide(boxes: Box[]) {
  let prev: Box | undefined;
  for (const [i, b] of boxes.entries()) {
    if (prev) {
      expect(
        Math.abs(b.top - prev.top),
        `cell ${i} is not on the row of the one before it`,
      ).toBeLessThan(1);
      expect(b.left, `cell ${i} overlaps the one before it`).toBeGreaterThanOrEqual(
        prev.right - 0.5,
      );
    }
    expect(b.sw, `cell ${i}'s content is wider than the cell`).toBeLessThanOrEqual(b.cw + 1);
    prev = b;
  }
}

for (const [w, h] of [
  [890, 626],
  [951, 620],
  [1024, 768],
  [1440, 900],
] as const) {
  test(`${w}×${h}: the KPI pair and the stat bar stand side by side`, async ({ page }) => {
    await page.setViewportSize({ width: w, height: h });
    await page.goto("/");
    const kpi = await rowBoxes(page, "kpi");
    expect(kpi).toHaveLength(2);
    sideBySide(kpi);
    const stats = await rowBoxes(page, "stats");
    expect(stats).toHaveLength(4);
    sideBySide(stats);
    await noSidewaysSpill(page);
  });
}

for (const [w, h] of [
  [768, 1024],
  [820, 1180],
] as const) {
  test(`${w}×${h}: a portrait tablet keeps the KPI pair stacked`, async ({ page }) => {
    await page.setViewportSize({ width: w, height: h });
    await page.goto("/");
    const [first, second, ...rest] = await rowBoxes(page, "kpi");
    expect(first && second && rest.length === 0, "the KPI row should hold two cards").toBe(true);
    expect(second!.top, "the second card should sit under the first").toBeGreaterThanOrEqual(
      first!.bottom - 0.5,
    );
    await noSidewaysSpill(page);
  });
}

for (const [w, h] of [
  [890, 626],
  [951, 620],
] as const) {
  for (const path of ["/transactions", "/insights", "/settings"]) {
    test(`${w}×${h}: ${path} does not scroll sideways`, async ({ page }) => {
      await page.setViewportSize({ width: w, height: h });
      await page.goto(path);
      await page.waitForLoadState("networkidle").catch(() => {});
      await noSidewaysSpill(page);
    });
  }
}

/** Left and right edge of a whole board row, and the header's content edge it should start at. */
async function rowEdges(page: Page) {
  return page.evaluate(() => {
    const edge = (sel: string) => {
      const r = document.querySelector(sel)!.getBoundingClientRect();
      return { left: r.left, right: r.right };
    };
    const bar = document.querySelector("header div.mx-auto")!;
    const cs = getComputedStyle(bar);
    const r = bar.getBoundingClientRect();
    return {
      header: r.left + parseFloat(cs.paddingLeft),
      kpi: edge('[data-board-row="kpi"]'),
      flow: edge('[data-board-row="flow"]'),
      masonry: edge("[data-masonry]"),
    };
  });
}

async function boardAligned(page: Page) {
  const e = await rowEdges(page);
  for (const row of ["kpi", "flow", "masonry"] as const) {
    expect(
      Math.abs(e[row].left - e.header),
      `${row} does not start at the header's edge`,
    ).toBeLessThan(1);
    expect(
      Math.abs(e[row].right - e.kpi.right),
      `${row} does not end where the KPI row ends`,
    ).toBeLessThan(1);
  }
}

/** The masonry's columns all hold a card and none is narrower than its 280px floor. */
async function masonryColumns(page: Page, count: number) {
  // A column is only as tall as its cards, so its WIDTH is the measure; its first card proves it holds one.
  const cols = await rowBoxes(page, "masonry");
  expect(cols, `the board should have ${count} column(s)`).toHaveLength(count);
  sideBySide(cols);
  const filled = await page
    .locator("[data-masonry] > div")
    .evaluateAll((els) => els.map((c) => c.querySelectorAll('[id^="widget-"]').length));
  for (const [i, n] of filled.entries()) expect(n, `column ${i} is empty`).toBeGreaterThan(0);
  for (const [i, c] of cols.entries())
    expect(c.right - c.left, `column ${i} is under 280px`).toBeGreaterThanOrEqual(279.5);
}

for (const theme of ["light", "dark"] as const) {
  for (const [w, h, cols] of [
    [890, 626, 2],
    [951, 620, 2],
    [1024, 768, 2],
    [1180, 820, 2],
    [1280, 800, 3],
    [1920, 1080, 3],
  ] as const) {
    test(`${w}×${h} ${theme}: Money flow beside Spending pulse, ${cols} board columns, one edge`, async ({
      page,
    }) => {
      await page.addInitScript((t) => localStorage.setItem("balance-theme", t), theme);
      await page.setViewportSize({ width: w, height: h });
      await page.goto("/");
      await page.waitForLoadState("networkidle").catch(() => {});
      const flow = await rowBoxes(page, "flow");
      expect(flow).toHaveLength(2);
      sideBySide(flow);
      await masonryColumns(page, cols);
      await boardAligned(page);
      await noSidewaysSpill(page);
    });
  }
}

for (const [w, h] of [
  [768, 1024],
  [820, 1180],
] as const) {
  test(`${w}×${h}: a portrait tablet stacks the flow pair over one full-width column`, async ({
    page,
  }) => {
    await page.setViewportSize({ width: w, height: h });
    await page.goto("/");
    await page.waitForLoadState("networkidle").catch(() => {});
    const [first, second] = await rowBoxes(page, "flow");
    expect(second!.top, "Spending pulse should sit under Money flow").toBeGreaterThanOrEqual(
      first!.bottom - 0.5,
    );
    await masonryColumns(page, 1);
    await boardAligned(page);
    await noSidewaysSpill(page);
  });
}

/** Where a cell's TEXT starts and ends, not its box: the box is the whole column. */
async function textEdges(page: Page, testId: string) {
  return page.getByTestId(testId).evaluate((node) => {
    const range = document.createRange();
    range.selectNodeContents(node);
    const r = range.getBoundingClientRect();
    const cell = node.closest("td")!.getBoundingClientRect();
    return { left: r.left, right: r.right, cellLeft: cell.left, cellRight: cell.right };
  });
}

test("890×626: a five-figure amount keeps clear of the date", async ({ page }) => {
  await page.setViewportSize({ width: 890, height: 626 });
  await page.goto(`/transactions?txn_accs=${acct}`);
  const row = page.locator("tr", { hasText: `Contractor ${RUN_TAG}` });
  await expect(row).toBeVisible();
  // The row's own cells, tagged here so the measure reads the text inside them.
  await row.evaluate((tr) => {
    const amount = [...tr.querySelectorAll("td div.font-amount")];
    tr.querySelectorAll("td")[2]!.querySelector("div")!.setAttribute("data-testid", "m-date");
    amount[0]!.setAttribute("data-testid", "m-amount");
  });
  await expect(page.getByTestId("m-amount")).toContainText("12,345.67");
  const date = await textEdges(page, "m-date");
  const amount = await textEdges(page, "m-amount");
  expect(amount.left - date.right, "the amount runs up to the date").toBeGreaterThanOrEqual(12);
  expect(amount.left, "the amount spills out of its cell").toBeGreaterThanOrEqual(amount.cellLeft);
  await noSidewaysSpill(page);
});

test("890×626: with the band empty its sentence crosses no cell divider", async ({ page }) => {
  test.setTimeout(60_000);
  // The first load's one read (#2696) answered 404, as an older backend does: the summary goes
  // out on its own and meets the answer below.
  await page.route("**/api/v1/first-screen?**", (route) =>
    route.fulfill({ status: 404, json: { detail: "Not Found" } }),
  );
  // The band is empty when the period holds no booking; the real answer, every count nought.
  await page.route(/\/api\/v1\/dashboard\/summary/, async (route) => {
    const real = (await (await route.fetch()).json()) as {
      cashflow_trace?: { steps?: { count?: number }[] };
    };
    for (const step of real.cashflow_trace?.steps ?? []) step.count = 0;
    await route.fulfill({ json: real });
  });
  await page.setViewportSize({ width: 890, height: 626 });
  await page.goto("/");
  const line = page.locator('[data-board-row="stats"] > p').first();
  // The summary answers in about six seconds on a cold stack, past the default wait.
  await expect(line).toBeVisible({ timeout: 20_000 });
  const crossed = await page
    .locator('[data-board-row="stats"]')
    .first()
    .evaluate((bar) => {
      const words = bar.querySelector(":scope > p")!.getBoundingClientRect();
      return [...bar.querySelectorAll(":scope > *, :scope > * > button")]
        .map((cell) => {
          const before = getComputedStyle(cell, "::before");
          if (before.content === "none" || before.display === "none") return null;
          const r = cell.getBoundingClientRect();
          const top = r.top + parseFloat(before.top);
          const bottom = r.bottom - parseFloat(before.bottom);
          return top < words.bottom && bottom > words.top && r.left > words.left ? r.left : null;
        })
        .filter((x) => x !== null);
    });
  expect(crossed, "a divider runs through the band's sentence").toEqual([]);
  await page.unrouteAll({ behavior: "ignoreErrors" });
});
