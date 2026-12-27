import { test, expect, type Page, type Request } from "@playwright/test";

/**
 * NO WIZARD WITHOUT THE ACTIVATION LINK (#2623). A hosted Balance opens setup only to the token in
 * its welcome link, `/#setup=<token>`. Where the status says the token is required, the setup
 * wizard shows only once `/auth/setup/check` has accepted this tab's token; without a token, or
 * with one that does not work, the reader gets a message and the way to a new link. Once setup is
 * done the same address opens the sign-in form, never the wizard.
 *
 * NO ACCOUNT IS MADE. The suite's stack already has its account, so the auth answers are this
 * page's own, as in `phone-setup-scroll.spec.ts`.
 */

test.use({ storageState: { cookies: [], origins: [] } });

const TOKEN = "e2e".repeat(12) + "0123456789abcdef"; // a fixture, not a real token
const NEW_LINK = "https://example.test/new-activation-link";
const SECRET = "JBSWY3DPEHPK3PXP";

function json(body: unknown, status = 200) {
  return { status, contentType: "application/json", body: JSON.stringify(body) };
}

type Check = { status: number; code?: string };

/** A hosted first run; `check` is what the activation link's check answers. */
async function answerAuth(page: Page, check: Check): Promise<void> {
  let setupComplete = false;
  await page.route("**/api/v1/auth/status", (route) =>
    route.fulfill(
      json({
        setup_complete: setupComplete,
        authenticated: false,
        username: null,
        totp_enabled: setupComplete,
        demo_instance: false,
        forgot_password_url: NEW_LINK,
        setup_token_required: !setupComplete,
      }),
    ),
  );
  await page.route("**/api/v1/auth/me", (route) =>
    route.fulfill(json({ detail: "Not authenticated" }, 401)),
  );
  await page.route("**/api/v1/auth/setup/check", (route) =>
    check.status === 204
      ? route.fulfill({ status: 204 })
      : route.fulfill(json({ detail: { code: check.code, message: "Refused." } }, check.status)),
  );
  await page.route("**/api/v1/auth/setup", (route) =>
    route.fulfill(
      json({
        secret: SECRET,
        provisioning_uri: `otpauth://totp/Balance:owner?secret=${SECRET}&issuer=Balance`,
      }),
    ),
  );
  await page.route("**/api/v1/auth/setup/confirm", (route) => {
    setupComplete = true;
    return route.fulfill(
      json({
        recovery_codes: Array.from(
          { length: 10 },
          (_, i) => `abcd-ef${String(i).padStart(2, "0")}`,
        ),
        recovery_key: "BALANCE-RK-E2E-TEST-0000-0000-0000-0000",
      }),
    );
  });
}

/** Every request the page makes, to show the token never rides in an address or a Referer. */
function recordRequests(page: Page): Request[] {
  const seen: Request[] = [];
  page.on("request", (request) => seen.push(request));
  return seen;
}

/** The wizard's first step: the sign-in form has a name field too, and it shows before the status
 *  answers (#2822). */
function wizardStep(page: Page) {
  return page.locator("form").filter({ has: page.locator('input[autocomplete="new-password"]') });
}

function wizardName(page: Page) {
  return wizardStep(page).locator('input[autocomplete="username"]');
}

test("no activation link: a message and the way to a new link, no wizard", async ({ page }) => {
  await answerAuth(page, { status: 204 });
  await page.goto("/");
  await expect(page.getByRole("heading", { name: "Open your activation link" })).toBeVisible({
    timeout: 15_000,
  });
  await expect(page.getByRole("link", { name: "Request a new activation link" })).toHaveAttribute(
    "href",
    NEW_LINK,
  );
  await expect(wizardName(page)).toHaveCount(0);
});

for (const [name, check, heading] of [
  [
    "a token the backend does not know",
    { status: 403, code: "setup.token_required" },
    "This activation link does not work",
  ],
  [
    "an expired link",
    { status: 403, code: "setup.token_expired" },
    "This activation link has expired",
  ],
] as const) {
  test(`${name}: a message, no wizard`, async ({ page }) => {
    await answerAuth(page, check);
    const requests = recordRequests(page);
    await page.goto(`/#setup=${TOKEN}`);
    await expect(page.getByRole("heading", { name: heading })).toBeVisible({ timeout: 15_000 });
    await expect(page.getByRole("link", { name: "Request a new activation link" })).toBeVisible();
    await expect(wizardName(page)).toHaveCount(0);
    expect(new URL(page.url()).hash).toBe("");
    for (const request of requests) {
      expect(request.url()).not.toContain(TOKEN);
      expect((await request.allHeaders())["referer"] ?? "").not.toContain(TOKEN);
    }
  });
}

test("a cut-short link: a message without asking the backend", async ({ page }) => {
  await answerAuth(page, { status: 204 });
  const requests = recordRequests(page);
  await page.goto("/#setup=short");
  await expect(
    page.getByRole("heading", { name: "This activation link does not work" }),
  ).toBeVisible({
    timeout: 15_000,
  });
  expect(new URL(page.url()).hash).toBe("");
  expect(requests.some((request) => request.url().includes("/auth/setup/check"))).toBe(false);
});

test("a working link: the wizard, and after setup the sign-in form, never the wizard again", async ({
  page,
}) => {
  await answerAuth(page, { status: 204 });
  const requests = recordRequests(page);
  await page.goto(`/#setup=${TOKEN}`);

  await expect(wizardName(page)).toBeVisible({ timeout: 15_000 });
  expect(new URL(page.url()).hash).toBe("");
  const check = requests.find((request) => request.url().endsWith("/auth/setup/check"));
  expect(check, "the wizard showed only after the check").toBeTruthy();
  expect((await check!.allHeaders())["x-setup-token"]).toBe(TOKEN);
  for (const request of requests) expect(request.url()).not.toContain(TOKEN);

  // Step 1: the name and the password twice.
  const credentials = wizardStep(page);
  await wizardName(page).fill("owner");
  await credentials
    .locator('input[autocomplete="new-password"]')
    .nth(0)
    .fill("a long e2e password 1");
  await credentials
    .locator('input[autocomplete="new-password"]')
    .nth(1)
    .fill("a long e2e password 1");
  await credentials.locator('button[type="submit"]').click();

  // Step 2: the first code.
  const code = page.locator('input[autocomplete="one-time-code"]');
  await expect(code).toBeVisible();
  await code.fill("123456");
  await page.locator("form").filter({ has: code }).locator('button[type="submit"]').click();

  // Step 3 and 4: the recovery codes, then the recovery key and the button that finishes.
  await expect(page.getByText("abcd-ef09")).toBeVisible();
  await page.locator(".card button.btn-primary").click();
  await expect(page.getByText("Step 4 of 4")).toBeVisible();
  await page.locator(".card button.btn-primary").click();

  // The status now says setup is complete and nobody is signed in: the sign-in form, here and on
  // the next visit, with or without the old link.
  await expect(page.locator('input[autocomplete="current-password"]')).toBeVisible();
  for (const address of ["/", `/#setup=${TOKEN}`]) {
    await page.goto(address);
    await expect(page.locator('input[autocomplete="current-password"]')).toBeVisible({
      timeout: 15_000,
    });
    // The form shows before the status answers (#2822); its reset link only once it has.
    await expect(page.getByRole("link", { name: "Forgot your password?" })).toBeVisible();
    await expect(page.locator('input[autocomplete="new-password"]')).toHaveCount(0);
  }
});
