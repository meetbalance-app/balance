import { test, expect, type Locator, type Page } from "@playwright/test";

/**
 * THE FIRST-RUN SETUP SCROLLS ON A PHONE (owner, 28 October 2026). Below 768 px `globals.css`
 * pins `html` and `body` to the viewport for the phone shell, and the sign-in shell renders outside
 * that shell: on an iPhone the setup form ran past the bottom of the screen and the page did not
 * scroll, so a new customer could not finish step 1. This walks all four steps at three heights a
 * phone really has: portrait with its browser bars, landscape, and portrait with the keyboard open.
 *
 * THE SCROLL IS A FINGER'S. Playwright's own clicks and `scrollIntoView` scroll even a box whose
 * overflow is hidden, so they would pass on the broken page. Before each step's button is pressed
 * every scroll is put back to the top, and only a touch drag may bring the button
 * into view; the click comes after the assertion that it is there.
 *
 * NO ACCOUNT IS MADE. The suite's stack already has its account, so the auth answers are this
 * page's own: a first run for setup, a signed-out finished install for the sign-in form.
 */

test.use({ storageState: { cookies: [], origins: [] } });

const SECRET = "JBSWY3DPEHPK3PXP";

const HEIGHTS = [
  { name: "portrait under the browser bars", width: 360, height: 560 },
  { name: "landscape", width: 740, height: 360 },
  { name: "portrait with the keyboard open", width: 390, height: 300 },
];

function json(body: unknown, status = 200) {
  return { status, contentType: "application/json", body: JSON.stringify(body) };
}

async function answerAuth(page: Page, setupComplete: boolean): Promise<void> {
  await page.route("**/api/v1/auth/status", (route) =>
    route.fulfill(
      json({
        setup_complete: setupComplete,
        authenticated: false,
        username: null,
        totp_enabled: setupComplete,
        demo_instance: false,
      }),
    ),
  );
  await page.route("**/api/v1/auth/me", (route) =>
    route.fulfill(json({ detail: "Not authenticated" }, 401)),
  );
  await page.route("**/api/v1/auth/setup", (route) =>
    route.fulfill(
      json({
        secret: SECRET,
        provisioning_uri: `otpauth://totp/Balance:phone?secret=${SECRET}&issuer=Balance`,
      }),
    ),
  );
  await page.route("**/api/v1/auth/setup/confirm", (route) =>
    route.fulfill(
      json({
        recovery_codes: Array.from(
          { length: 10 },
          (_, i) => `abcd-ef${String(i).padStart(2, "0")}`,
        ),
        recovery_key: "BALANCE-RK-PHONE-TEST-0000-0000-0000-0000",
      }),
    ),
  );
}

/** Every scroll back to the top: the document's and each scrolled box's. */
async function scrollAllToTop(page: Page): Promise<void> {
  await page.evaluate(() => {
    window.scrollTo(0, 0);
    for (const el of Array.from(document.querySelectorAll<HTMLElement>("*"))) {
      if (el.scrollTop) el.scrollTop = 0;
    }
  });
}

/**
 * A finger dragging up the screen, three times: raw touch points, because Chromium's synthesized
 * touch scroll gesture moves nothing in a headless run (measured: the wheel form scrolled the shell,
 * the touch form left it at 0, the raw drag scrolled it).
 */
async function swipeUp(page: Page): Promise<void> {
  const size = page.viewportSize();
  if (!size) throw new Error("no viewport");
  const x = Math.round(size.width / 2);
  const from = Math.round(size.height * 0.85);
  const to = Math.round(size.height * 0.15);
  const cdp = await page.context().newCDPSession(page);
  for (let drag = 0; drag < 3; drag++) {
    await cdp.send("Input.dispatchTouchEvent", {
      type: "touchStart",
      touchPoints: [{ x, y: from }],
    });
    for (let y = from - 20; y >= to; y -= 20) {
      await cdp.send("Input.dispatchTouchEvent", { type: "touchMove", touchPoints: [{ x, y }] });
    }
    await cdp.send("Input.dispatchTouchEvent", { type: "touchEnd", touchPoints: [] });
  }
  await cdp.detach();
}

/** A new step opens at its top, not where the finger left the step before. */
async function expectStepAtTop(page: Page): Promise<void> {
  await expect.poll(() => page.locator("[data-auth-shell]").evaluate((el) => el.scrollTop)).toBe(0);
}

/** The step's button: out of view at the top on a short screen, in view after a swipe. */
async function reachByFinger(page: Page, button: Locator): Promise<void> {
  await expect(button).toBeVisible();
  await scrollAllToTop(page);
  await swipeUp(page);
  await expect(button).toBeInViewport({ ratio: 1 });
  await expect(button).toBeEnabled();
}

for (const screen of HEIGHTS) {
  test(`setup steps 1 to 4 can be finished by touch, ${screen.name}`, async ({ page }) => {
    await page.setViewportSize({ width: screen.width, height: screen.height });
    await answerAuth(page, false);
    await page.goto("/");

    // Step 1: the name, the password twice, the country and the time zone. The sign-in form has a
    // name field too, and it shows before the status answers (#2822).
    const credentials = page
      .locator("form")
      .filter({ has: page.locator('input[autocomplete="new-password"]') });
    await expect(credentials).toBeVisible({ timeout: 15_000 });
    await credentials.locator('input[autocomplete="username"]').fill("phone-owner");
    await credentials
      .locator('input[autocomplete="new-password"]')
      .nth(0)
      .fill("a long phone password 1");
    await credentials
      .locator('input[autocomplete="new-password"]')
      .nth(1)
      .fill("a long phone password 1");
    const next = credentials.locator('button[type="submit"]');
    await reachByFinger(page, next);
    await next.click();
    await expectStepAtTop(page);

    // Step 2: the QR code, the secret and the first code.
    const enroll = page
      .locator("form")
      .filter({ has: page.locator('input[autocomplete="one-time-code"]') });
    await expect(enroll).toBeVisible();
    await enroll.locator('input[autocomplete="one-time-code"]').fill("123456");
    const verify = enroll.locator('button[type="submit"]');
    await reachByFinger(page, verify);
    await verify.click();
    await expectStepAtTop(page);

    // Step 3: the recovery codes.
    await expect(page.getByText("abcd-ef09")).toBeAttached();
    const saved = page.locator(".card button.btn-primary");
    await reachByFinger(page, saved);
    await saved.click();
    await expectStepAtTop(page);

    // Step 4: the recovery key, and the button that finishes setup.
    await expect(page.getByText("Step 4 of 4")).toBeAttached();
    await reachByFinger(page, page.locator(".card button.btn-primary"));
  });
}

test("the sign-in form's button can be reached by touch with the keyboard open", async ({
  page,
}) => {
  await page.setViewportSize({ width: 390, height: 300 });
  await answerAuth(page, true);
  await page.goto("/");
  const signIn = page.locator("form").filter({ has: page.locator('input[type="password"]') });
  await expect(signIn).toBeVisible({ timeout: 15_000 });
  await reachByFinger(page, signIn.locator('button[type="submit"]').last());
});

test("a desktop keeps the centred sign-in shell and the document's scroll", async ({ page }) => {
  await page.setViewportSize({ width: 1280, height: 800 });
  await answerAuth(page, false);
  await page.goto("/");
  const body = page.locator(".card").locator("xpath=../..");
  await expect(body).toBeVisible({ timeout: 15_000 });
  const style = await body.evaluate((el) => {
    const s = getComputedStyle(el);
    return { overflowY: s.overflowY, justifyContent: s.justifyContent, position: s.position };
  });
  expect(style).toEqual({ overflowY: "visible", justifyContent: "center", position: "static" });
});
