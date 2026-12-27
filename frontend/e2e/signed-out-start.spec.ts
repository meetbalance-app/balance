import { test, expect, request as apiRequest, type Page } from "@playwright/test";

import { RUN_TAG, createManualAccount, csrfHeaders, deleteAccount } from "./helpers/ledger";
import { STATE_FILE, readCreds } from "./helpers/session";
import { generateTotp } from "./helpers/totp";

/**
 * A SESSION THAT ENDED WHILE THE APP WAS CLOSED LEAVES NO FIGURES ON THE DEVICE (#1763).
 *
 * The app keeps two copies of what it fetched: the query cache, persisted to `localStorage` as
 * `balance-rq-cache`, and the service worker's `balance-api-*` Cache Storage. A sign-out and a 401
 * under an open app empty both. This is the start: a device signs in and loads the dashboard, its
 * session is signed out from elsewhere, and when the page is opened again both copies are gone by
 * the time the sign-in screen shows — and no figure is on it.
 *
 * ITS OWN SESSION, NOT THE SUITE'S. Every other spec runs on the session global setup signed in,
 * and this one ends the session it uses, so it signs in for itself: the password and a code,
 * through the API on this page's own cookie jar. A code works once per 30-second step and other
 * specs spend steps too, so a refusal waits for the next step rather than trying again at once —
 * every try counts towards the login brake's ten a minute.
 */

test.use({ storageState: { cookies: [], origins: [] } });

const NAME = `E2E start ${RUN_TAG}`;
const IBAN = `E2ESTART${RUN_TAG.toUpperCase()}`;
const BALANCE = 4321.09;
const FIGURE = String(BALANCE);
// The balance as a screen writes it, in either grouping.
const DRAWN = /4[.,\s]?321[.,]09/;

let accountId: string | null = null;

test.afterAll(async ({ baseURL }) => {
  if (!accountId) return;
  const suite = await apiRequest.newContext({ baseURL, storageState: STATE_FILE });
  await deleteAccount(suite, await csrfHeaders(suite), accountId);
  await suite.dispose();
});

async function signIn(page: Page): Promise<void> {
  const { username, password, secret } = readCreds();
  for (let attempt = 1; ; attempt++) {
    const login = await page.request.post("/api/v1/auth/login", { data: { username, password } });
    expect(login.ok(), `login: ${login.status()}`).toBeTruthy();
    const { challenge } = (await login.json()) as { challenge: string };
    const totp = await page.request.post("/api/v1/auth/login/totp", {
      data: { challenge, code: generateTotp(secret) },
    });
    if (totp.ok()) return;
    expect(attempt, "the code was refused on three successive steps").toBeLessThan(3);
    await page.waitForTimeout(30_000 - (Date.now() % 30_000) + 500);
  }
}

/** Both copies as the page can read them: the persisted cache, and the worker's API caches. */
async function storedCopies(
  page: Page,
): Promise<{ persisted: string | null; apiCaches: string[]; bodies: string }> {
  return page.evaluate(async () => {
    const persisted = window.localStorage.getItem("balance-rq-cache");
    const apiCaches = (await caches.keys()).filter((name) => name.startsWith("balance-api-"));
    let bodies = "";
    for (const name of apiCaches) {
      const cache = await caches.open(name);
      for (const entry of await cache.keys()) {
        bodies += (await (await cache.match(entry))?.text()) ?? "";
      }
    }
    return { persisted, apiCaches, bodies };
  });
}

test("a session signed out elsewhere leaves no stored figure for the next start", async ({
  page,
  baseURL,
}) => {
  // Two code steps of patience for the sign-in, the worker's install and a dashboard load.
  test.setTimeout(120_000);
  // THE WORKER FIRST, THEN THE SESSION. A dashboard load that raced the worker's install read past
  // its cache and put the answers in the persisted one; the reload then restored them as fresh,
  // asked nothing, and the worker's store never got the figure, however long this spec watched it.
  // Installed on the sign-in screen, where there is no figure to read, the one dashboard load below
  // reads everything through the worker, so both stores are filled by the app's own read.
  await page.goto("/");
  await expect
    .poll(() => page.evaluate(() => navigator.serviceWorker.controller !== null), {
      message: "the service worker controls the page",
      timeout: 30_000,
    })
    .toBe(true);
  await signIn(page);
  accountId = await createManualAccount(page.request, await csrfHeaders(page.request), {
    iban: IBAN,
    name: NAME,
    balance: BALANCE,
  });

  await page.goto("/");
  // The receipt that both stores are what this spec says they are: each holds the balance.
  await expect
    .poll(
      async () => {
        const stored = await storedCopies(page);
        return (stored.persisted ?? "").includes(FIGURE) && stored.bodies.includes(FIGURE);
      },
      { message: "both stores hold the balance", timeout: 30_000 },
    )
    .toBe(true);

  // Signed out from another device: the suite's own session ends this one on the server.
  const listed = await page.request.get("/api/v1/auth/sessions");
  expect(listed.ok(), `sessions: ${listed.status()}`).toBeTruthy();
  const own = ((await listed.json()) as { id: number; current: boolean }[]).find((s) => s.current);
  expect(own, "this device's session is listed").toBeTruthy();
  const suite = await apiRequest.newContext({ baseURL, storageState: STATE_FILE });
  const revoked = await suite.delete(`/api/v1/auth/sessions/${own?.id}`, {
    headers: await csrfHeaders(suite),
  });
  expect(revoked.status(), await revoked.text()).toBe(204);
  await suite.dispose();

  // The next start, with the cookie of a session that no longer exists.
  await page.goto("/");
  await expect(page.locator('input[type="password"]')).toBeVisible({ timeout: 15_000 });
  const stored = await storedCopies(page);
  expect(stored.persisted ?? "", "the persisted query cache").not.toContain(FIGURE);
  expect(stored.apiCaches, "the worker's API caches").toEqual([]);
  await expect(page.getByText(DRAWN)).toHaveCount(0);
});
