/**
 * The theme control, measured in a real browser instead of reasoned about.
 *
 * The owner's report was that the app "sometimes jumps to dark" while set to light, and that a
 * login screen came up dark in the middle of the day. Nothing in the app writes a theme except the
 * control in this file's scope, so the only way to answer that is to measure the whole contract:
 * every stored value crossed with both machine preferences, at FIRST PAINT as well as settled,
 * across a reload, and under a machine preference that changes while the page is open.
 *
 * All of it runs on the LOGIN screen deliberately. It is the surface the report named, it is the
 * one screen that has no header to correct itself from, and it needs no session — so these
 * assertions hold on a machine where the dashboard's data does not.
 *
 * `balance-theme` is next-themes' storage key (`components/providers.tsx`); `.dark` on <html> is
 * what every token in globals.css keys off.
 */
import { test, expect, type Page } from "@playwright/test";

test.use({ storageState: { cookies: [], origins: [] } });

const KEY = "balance-theme";

/** The class next-themes applied, reduced to the only question the palette asks. */
async function painted(page: Page): Promise<"dark" | "light"> {
  return page.evaluate(() =>
    document.documentElement.classList.contains("dark") ? "dark" : "light",
  );
}

/**
 * Loads the login screen with `stored` already in localStorage, and reports both what the document
 * painted FIRST and what it settled on.
 *
 * The first-paint reading is the point of the whole helper: next-themes writes the class from an
 * inline script while the document parses, and a page that arrives light and turns dark a moment
 * later is exactly what "it jumps to dark" describes. Any difference between the two readings is
 * that jump, and it is asserted away below.
 */
async function open(page: Page, stored: string | null) {
  await page.addInitScript(
    ([key, value]) => {
      try {
        if (value === null) window.localStorage.removeItem(key);
        else window.localStorage.setItem(key, value);
      } catch {
        // Storage disabled. The page still has to render; the assertions say what it renders.
      }
      const read = () => {
        const w = window as unknown as { __firstPaint?: string };
        if (w.__firstPaint === undefined && document.documentElement) {
          w.__firstPaint = document.documentElement.className;
        }
      };
      document.addEventListener("readystatechange", read, true);
      window.addEventListener("DOMContentLoaded", read, true);
    },
    [KEY, stored] as [string, string | null],
  );
  await page.goto("/", { waitUntil: "domcontentloaded" });
  const first = await page.evaluate(
    () => (window as unknown as { __firstPaint?: string }).__firstPaint ?? "",
  );
  await expect(page.locator('input[type="password"]')).toBeVisible();
  return {
    firstPaint: /(^|\s)dark(\s|$)/.test(first) ? "dark" : "light",
    settled: await painted(page),
  };
}

/**
 * The matrix. Three stored values against two machine preferences, and the one row that carries
 * the report: a reader who chose light on a machine set to dark must get light.
 */
const MATRIX = [
  { stored: null, machine: "light", expect: "light", why: "no choice made yet, machine light" },
  { stored: null, machine: "dark", expect: "dark", why: "no choice made yet, machine dark" },
  { stored: "light", machine: "dark", expect: "light", why: "LIGHT CHOSEN, machine dark" },
  { stored: "light", machine: "light", expect: "light", why: "light chosen, machine light" },
  { stored: "dark", machine: "light", expect: "dark", why: "dark chosen, machine light" },
  { stored: "dark", machine: "dark", expect: "dark", why: "dark chosen, machine dark" },
  { stored: "system", machine: "dark", expect: "dark", why: "auto, machine dark" },
  { stored: "system", machine: "light", expect: "light", why: "auto, machine light" },
] as const;

for (const row of MATRIX) {
  test(`${row.why} → ${row.expect}, and it paints that way from the first frame`, async ({
    page,
  }) => {
    await page.emulateMedia({ colorScheme: row.machine });
    const { firstPaint, settled } = await open(page, row.stored);
    expect(settled).toBe(row.expect);
    // Not a second way of saying the same thing: this is the one that would catch a jump.
    expect(firstPaint).toBe(row.expect);
  });
}

test("a choice survives a reload", async ({ page }) => {
  await page.emulateMedia({ colorScheme: "dark" });
  await open(page, "light");
  await page.reload({ waitUntil: "domcontentloaded" });
  await expect(page.locator('input[type="password"]')).toBeVisible();
  expect(await painted(page)).toBe("light");
  expect(await page.evaluate((k) => window.localStorage.getItem(k), KEY)).toBe("light");
});

test("auto follows a machine that changes while the page is open", async ({ page }) => {
  await page.emulateMedia({ colorScheme: "light" });
  await open(page, "system");
  expect(await painted(page)).toBe("light");
  await page.emulateMedia({ colorScheme: "dark" });
  await expect.poll(() => painted(page)).toBe("dark");
});

/**
 * The other half of that rule, and the half the report was about. Its own test rather than a second
 * act of the one above, because `open()` seeds the stored value through an init script and an init
 * script runs again on every navigation — a second act that re-seeded and reloaded would measure
 * the FIRST test's value and call the result a defect. It did, once, before this was split.
 */
test("an explicit choice does not move when the machine changes", async ({ page }) => {
  await page.emulateMedia({ colorScheme: "light" });
  await open(page, "light");
  await page.emulateMedia({ colorScheme: "dark" });
  // A "stays" claim cannot be polled — polling passes the moment it is true, which it is at once.
  // Give the media listener a real chance to fire, then read.
  await page.waitForTimeout(1000);
  expect(await painted(page)).toBe("light");
  expect(await page.evaluate((k) => window.localStorage.getItem(k), KEY)).toBe("light");
});

/**
 * The control itself, on the screen that had none. `aria-label` opens with `settings.theme.aria`,
 * which is "Theme" in the English these specs run in.
 */
test("the login screen carries the control, and pressing it walks light → dark → auto", async ({
  page,
}) => {
  await page.emulateMedia({ colorScheme: "dark" });
  await open(page, "light");
  const control = page.locator('button[aria-label^="Theme"]');
  await expect(control).toHaveCount(1);

  const walk = [
    { press: 1, stored: "dark", paints: "dark" },
    { press: 2, stored: "system", paints: "dark" }, // auto on a dark machine
    { press: 3, stored: "light", paints: "light" },
  ];
  for (const step of walk) {
    await control.click();
    await expect
      .poll(() => page.evaluate((k) => window.localStorage.getItem(k), KEY), {
        message: `press ${step.press} should store ${step.stored}`,
      })
      .toBe(step.stored);
    expect(await painted(page), `press ${step.press} should paint ${step.paints}`).toBe(
      step.paints,
    );
    // The button states which state it is IN — that is the whole trade of a control that cycles.
    await expect(control).toHaveAttribute("aria-label", new RegExp(`^Theme: `));
  }
});

/**
 * A value the app never writes must not be able to pin the palette.
 *
 * next-themes puts whatever it finds in storage straight onto <html> as a class, so `auto` — an
 * older vocabulary, a hand-edit, an extension — used to paint the LIGHT palette on a machine set to
 * dark while the control showed Auto. It heals on mount now; this holds it to that.
 */
test("a value we never wrote heals to auto instead of pinning the palette", async ({ page }) => {
  await page.emulateMedia({ colorScheme: "dark" });
  await open(page, "auto");
  await expect.poll(() => page.evaluate((k) => window.localStorage.getItem(k), KEY)).toBe("system");
  expect(await painted(page)).toBe("dark");
});
