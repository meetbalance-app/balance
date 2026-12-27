/**
 * No control on /budgets is clipped out of reach (#439).
 *
 * IT MEASURED /settings UNTIL THE BOARD LEFT IT. The envelope board is its own route now; the
 * defect this spec exists for travelled with it, because what makes it possible is the board's
 * five-across control row and the table under it, not the screen they used to sit on.
 *
 * The shared page wrapper clips horizontal overflow — `overflow-x: clip` in `auth-gate.tsx`, which
 * is load-bearing and stays. A clipped control is therefore unreachable, and nothing on screen says
 * so: the reader does not learn that a button exists. That is a class of defect with no symptom,
 * which is why it needs a mechanical check rather than an eye.
 *
 * THE SEED IS THE WORST REALISTIC CASE, NOT THE FRIENDLIEST.
 *
 * The envelope table's width is driven by its widest category name, so a measurement against the
 * default seed measures the best case and goes green while a reader with long category names still
 * has a clipped button. Before each measurement one category is renamed to the longest name the
 * product accepts — 100 characters, which is `String(100)` on `Category.name`
 * (`backend/app/models/category.py`) and `max_length=100` on the schema
 * (`backend/app/schemas/category.py`). The frontend sets no `maxLength`, so the backend is the
 * binding constraint.
 *
 * Widths: 1024 and 900 are narrowed desktop windows, 768 is the smallest width at which this
 * layout is drawn at all — below it `use-is-mobile.ts` hands over to the phone shell.
 */
import { randomInt } from "node:crypto";

import { test, expect } from "@playwright/test";

const WIDTHS = [1024, 900, 768];

/**
 * A CLASSIC SCROLLBAR'S GUTTER, both edges (#517).
 *
 * This spec sets a viewport width and measures against the clipping wrapper — and on the machines
 * it runs on, headless Chromium here and in CI, scrollbars are OVERLAY and cost nothing, so the
 * wrapper gets the full width. On Windows, Linux, and macOS with "always show scrollbars", a
 * classic one takes 15-17px out of the scroll container; `auth-gate.tsx` reserves that gutter on
 * BOTH edges so the page column and the brand bar stay on one line, so the content there is 34px
 * narrower than what this measures.
 *
 * Nothing is clipped in either condition today. What the second condition protects is the margin:
 * measured 2026-08-23, at 768 the tightest control has 29px of room as the viewport gives it and
 * 10px on a machine with a scrollbar. Ten pixels is the amount by which the next change to that
 * nav becomes a defect without this gate noticing, because it measures the friendlier of the two
 * worlds.
 *
 * Reproduced as padding rather than by asking for a real widget: no Chromium flag on this box
 * brings the classic scrollbar back — `--disable-features=OverlayScrollbar` and
 * `--disable-blink-features=OverlayScrollbars` were both measured at gutter 0 — and what matters
 * for clipping is only that the scroller's content box is narrower.
 */
const SCROLLBAR_GUTTER_PX = 17;

const CONDITIONS = [
  { label: "as the viewport gives it", gutter: 0 },
  { label: "with a classic scrollbar's gutter", gutter: SCROLLBAR_GUTTER_PX },
];

// UNIQUE PER RUN. `Category.name` is `unique=True`, so a fixed string makes a Playwright retry
// collide with the row the first attempt already renamed — a 409 that leaves the seed friendly.
const RUN_TAG = Array.from({ length: 6 }, () => String.fromCharCode(97 + randomInt(26))).join("");
const LONGEST_NAME = `${"K".repeat(100 - RUN_TAG.length - 1)}-${RUN_TAG}`; // exactly 100 chars

/** What the seed produced, asserted before every measurement rather than assumed. */
let seededCategoryCount = 0;

type Clipped = {
  overflowPx: number;
  tag: string;
  text: string;
  nearestLabel: string;
};

test.describe("/budgets keeps every control inside the wrapper", () => {
  /* Both tests here wait 15s for the shell and up to 20s for the layout to settle — 35s inside
     the 30s test timeout `playwright.config.ts` sets, so the second wait could never have its
     stated length. The waits are the ones this file already chose against a cold production
     build; this only makes them reachable. See frontend/scripts/check-e2e-timeout-budget.mjs. */
  test.describe.configure({ timeout: 60_000 });
  test.beforeAll(async ({ request }) => {
    // Rename one seeded category to the longest name the product accepts, so the table is
    // measured at its widest rather than at the seed's convenience.
    // Mutations need the session's CSRF token, which the app reads from GET /auth/me
    // (`MeResponse.csrf_token`) and sends back as X-CSRF-Token — `deps.py` rejects any unsafe
    // method without it. A raw request.patch() gets a 403 and the seed silently stays friendly.
    const me = await request.get("/api/v1/auth/me");
    expect(me.ok(), "the authenticated storageState must reach /auth/me").toBeTruthy();
    const csrf = ((await me.json()) as { csrf_token: string }).csrf_token;
    expect(csrf, "/auth/me must carry a csrf_token").toBeTruthy();

    const list = await request.get("/api/v1/categories");
    expect(list.ok()).toBeTruthy();
    const cats = (await list.json()) as {
      id: string;
      name: string;
      parent_id: string | null;
    }[];
    seededCategoryCount = cats.length;
    expect(LONGEST_NAME.length, "the seed name must sit exactly on the schema ceiling").toBe(100);

    // IDEMPOTENT. `Category.name` is `unique=True`, and a retry re-runs this hook: creating a
    // SECOND category with the same string then 409s and the seed silently stays friendly. If the
    // long name is already there, the seed is already what we want.
    if (cats.some((c) => c.name === LONGEST_NAME)) return;

    // A NEW CATEGORY, NOT A RENAMED ONE (#912). This used to PATCH a seeded top-level category to
    // the long name, and that stopped reaching the screen the moment the board began resolving
    // names by id: `useCategoryName` reads `categoryNames.<id>` first and only falls back to the
    // stored name, so renaming a CURATED category leaves every screen showing the curated word.
    // That is the shipped behaviour on some thirty call sites, not a defect — but it means a
    // rename can no longer widen the table, and this spec was waiting for a name that would never
    // appear.
    //
    // A category the reader MAKES is the realistic worst case anyway: `CategoryCreate` generates
    // `cat_<uuid>`, which no locale file has a name for, so the 100 characters reach the column
    // exactly as a reader's own long name would.
    //
    // A BUDGET, NOT ONLY A NAME. `budget_envelopes.py:703` selects board rows with
    // `Category.monthly_budget > 0`, so on the empty E2E database the envelope table never renders
    // at all — `components/budgets/envelope-budgets.tsx` shows "No budget envelopes yet." An
    // earlier version of this seed renamed a category and measured a page the table was absent
    // from, then read that absence as its own filter working. One POST does both.
    const created = await request.post("/api/v1/categories", {
      headers: { "X-CSRF-Token": csrf },
      data: { name: LONGEST_NAME, monthly_budget: 400 },
    });
    expect(
      created.ok(),
      `creating a category with a 100-char name must succeed (${created.status()}: ${await created.text()})`,
    ).toBeTruthy();
  });

  for (const width of WIDTHS) {
    for (const condition of CONDITIONS) {
      test(`no interactive element is clipped at ${width}px, ${condition.label}`, async ({
        page,
      }) => {
        await page.setViewportSize({ width, height: 1000 });
        await page.goto("/budgets");
        // NOT `networkidle`: the chrome keeps polling (sync status, health), so the network never
        // goes idle and the wait burns the whole test timeout. Wait for the thing being measured.
        await page.waitForSelector("main > div", { timeout: 15_000 });
        // Wait for the SEED to be on screen, not for a fixed number of milliseconds. The envelope
        // table's header renders immediately while its body still says "Loading envelopes…", so a
        // timed wait measured a table with no rows in it — the widest column had not arrived yet.
        await page.waitForFunction((name) => document.body.innerText.includes(name), LONGEST_NAME, {
          timeout: 20_000,
        });
        await page.waitForTimeout(400);

        // THE SEED IS ASSERTED, NOT ASSUMED. Five earlier runs of this measurement would have gone
        // green with nothing measured: a missing CSRF token (403), the unique-name constraint on a
        // retry (409), a rename with no budget so the board never listed it, a subcategory the
        // backend refuses a budget on (422), and a table whose header had rendered while its body
        // still said "Loading envelopes…". None was a fault in the assertion; each time the INPUT
        // silently became the wrong one. A test that does not check its own input reassures you on
        // the day it measured nothing.
        expect(seededCategoryCount, "the seed must have produced categories").toBeGreaterThan(4);
        // THE LIST'S ROWS must be on screen, not merely the section around them: their width is
        // what this measures, and a row only exists for a category with a budget. Rows rather than
        // a container, because a container renders while its body still says "Loading envelopes".
        await expect(
          page.locator("#envelopes [data-envelope-row]").first(),
          "the envelope list must have rendered rows before their width is measured",
        ).toBeVisible();
        // The name is on screen by now — the wait above blocks until it is — so this is the
        // standing guard rather than the diagnostic it started as. The throwaway branch that
        // printed the section's text on failure has done its work and is gone.
        expect(
          await page.content(),
          "the 100-character category name must be rendered before its column is measured",
        ).toContain(LONGEST_NAME);

        if (condition.gutter > 0) {
          await page.addStyleTag({
            content: `main { padding-left: ${condition.gutter}px !important; padding-right: ${condition.gutter}px !important; }`,
          });
          await page.waitForTimeout(200);
        }

        const clipped = (await page.evaluate(() => {
          const wrapper = document.querySelector("main > div");
          if (!wrapper) return [];
          const wr = wrapper.getBoundingClientRect();
          const INTERACTIVE = new Set(["BUTTON", "A", "INPUT", "SELECT", "TEXTAREA"]);
          const out: Clipped[] = [];

          for (const el of Array.from(wrapper.querySelectorAll("*"))) {
            if (!INTERACTIVE.has(el.tagName)) continue;
            const r = el.getBoundingClientRect();
            if (r.width === 0 || r.height === 0) continue;
            const over = Math.round(r.right - wr.right);
            if (over <= 0) continue;

            // An element inside its own horizontal scroll container is reachable by scrolling and
            // is not the defect: only what the CLIPPING wrapper hides is out of reach. It excluded
            // the old flat table's Target inputs, which sat in one. The list that replaced it has
            // no scroll container at all — its name cell truncates — so the branch now guards the
            // assign row and whatever else grows one, rather than the case it was written for.
            let scrollable = false;
            let node: Element | null = el.parentElement;
            while (node && node !== wrapper) {
              const ox = getComputedStyle(node).overflowX;
              if (ox === "auto" || ox === "scroll") {
                scrollable = true;
                break;
              }
              node = node.parentElement;
            }
            if (scrollable) continue;

            let label = "";
            let hook: Element | null = el;
            while (hook && hook !== wrapper) {
              const a = hook.getAttribute("aria-label") ?? hook.getAttribute("id");
              if (a) {
                label = a;
                break;
              }
              hook = hook.parentElement;
            }
            out.push({
              overflowPx: over,
              tag: el.tagName,
              text: (el.textContent ?? "").trim().replace(/\s+/g, " ").slice(0, 40),
              nearestLabel: label,
            });
          }
          return out;
        })) as Clipped[];

        expect(
          clipped,
          `clipped out of reach at ${width}px ${condition.label}: ${JSON.stringify(clipped, null, 1)}`,
        ).toEqual([]);
      });
    }
  }

  /**
   * MOVE MODE PUTS A SIXTH TRACK IN THE ROW, and 1280 is where six are drawn at all.
   *
   * The five-across row is `xl:` — below 1280 it stacks, which is why the widths above cannot
   * reach this. The move control adds a second category picker to it, so the row this spec was
   * written for is one track wider than the row it has been measuring since #439, on the exact
   * screen where it is tightest: the first width at which the `xl` layout applies.
   */
  test("no interactive element is clipped at 1280px with the move row drawn", async ({ page }) => {
    await page.setViewportSize({ width: 1280, height: 1000 });
    await page.goto("/budgets");
    await page.waitForSelector("main > div", { timeout: 15_000 });
    await page.waitForFunction((name) => document.body.innerText.includes(name), LONGEST_NAME, {
      timeout: 20_000,
    });
    await expect(page.locator("#envelopes [data-envelope-row]").first()).toBeVisible();

    // INSIDE THE ASSIGN BAR, NOT ON THE PAGE. This used to take `page.getByRole("combobox")` —
    // the last one as the mode picker, three of them as proof of move mode — which held only
    // while /budgets had no other picker. The envelope inbox draws one per uncategorised row of
    // the month, so the moment another spec left three such rows in the shared database (#1126,
    // report-chain.spec.ts) `.last()` was an inbox picker, the click chose an envelope for a
    // transaction instead of a mode, and the count read 5 for a row that had never changed.
    const bar = page.locator("[data-assign-bar]");
    // THE ENVELOPE PICKERS ARE THE CATEGORY PICKER (her answer A1 of 24 September 2026): a button
    // that opens a dialog, not a combobox. So the mode picker is the bar's ONLY combobox, and the
    // envelope pickers are counted by what they open. Move is the LAST option in the mode menu,
    // which reaches it without depending on the UI language the stack happens to run in.
    const envelopePickers = bar.locator('button[aria-haspopup="dialog"]');
    await expect(bar.getByRole("combobox")).toHaveCount(1);
    await expect(envelopePickers).toHaveCount(1);
    const modeTrigger = bar.getByRole("combobox");
    await modeTrigger.click();
    const moveOption = page.getByRole("option").last();
    const moveLabel = (await moveOption.textContent())?.trim() ?? "";
    expect(moveLabel, "the mode menu must offer a last option to pick").not.toBe("");
    await moveOption.click();
    // MOVE MODE, SHOWN RATHER THAN COUNTED: the trigger now reads the option that was picked, and
    // the second envelope picker stands after it in the bar. A count alone passed for months on a
    // page where the click had landed somewhere else entirely.
    await expect(modeTrigger).toHaveText(moveLabel);
    await expect(envelopePickers).toHaveCount(2);
    await expect(envelopePickers.nth(1)).toBeVisible();
    await page.waitForTimeout(300);

    const clipped = (await page.evaluate(() => {
      const wrapper = document.querySelector("main > div");
      if (!wrapper) return [];
      const wr = wrapper.getBoundingClientRect();
      const INTERACTIVE = new Set(["BUTTON", "A", "INPUT", "SELECT", "TEXTAREA"]);
      const out: { overflowPx: number; tag: string; text: string }[] = [];
      for (const el of Array.from(wrapper.querySelectorAll("*"))) {
        if (!INTERACTIVE.has(el.tagName)) continue;
        const r = el.getBoundingClientRect();
        if (r.width === 0 || r.height === 0) continue;
        const over = Math.round(r.right - wr.right);
        if (over <= 0) continue;
        let scrollable = false;
        let node: Element | null = el.parentElement;
        while (node && node !== wrapper) {
          const ox = getComputedStyle(node).overflowX;
          if (ox === "auto" || ox === "scroll") {
            scrollable = true;
            break;
          }
          node = node.parentElement;
        }
        if (scrollable) continue;
        out.push({
          overflowPx: over,
          tag: el.tagName,
          text: (el.textContent ?? "").trim().replace(/\s+/g, " ").slice(0, 40),
        });
      }
      return out;
    })) as { overflowPx: number; tag: string; text: string }[];

    expect(
      clipped,
      `clipped out of reach at 1280px in move mode: ${JSON.stringify(clipped, null, 1)}`,
    ).toEqual([]);
  });
});
