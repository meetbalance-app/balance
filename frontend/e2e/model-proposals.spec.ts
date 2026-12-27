import { test, expect, type APIRequestContext } from "@playwright/test";

import { csrfHeaders } from "./helpers/ledger";

/**
 * THE OPT-IN FOR PROPOSALS FROM AN EXTERNAL MODEL, END TO END (#1381, #1303). The switch under
 * Settings, Filing is the reader's consent, and what it has to do is hold: on after a reload when
 * it was turned on, off after a reload when it was turned off. Switching it on also asks for a run
 * at once rather than leaving the reader to wait a night.
 *
 * NOTHING LEAVES THIS RUN. The switch opens only when a provider key is configured, and this stack
 * holds none (the local harness blanks the keys and CI never had one). So the preview that says
 * whether a key is configured is answered here with yes, and the run that switching on asks for is
 * answered here too: no request for a model is made, and the backend would refuse one without a
 * key anyway. The setting itself is real, written by the backend and read back from it, and it is
 * put back to off before and after, so a failed run cannot leave the shared stack opted in.
 */
const SWITCH = "Proposals from an external model";

async function setProposals(request: APIRequestContext, enabled: boolean): Promise<void> {
  const res = await request.put("/api/v1/system/config", {
    headers: await csrfHeaders(request),
    data: { category_proposals_enabled: enabled },
  });
  expect(res.ok(), `system config: ${res.status()} ${await res.text()}`).toBeTruthy();
}

test.beforeAll(async ({ request }) => {
  await setProposals(request, false);
});

test.afterAll(async ({ request }) => {
  await setProposals(request, false);
});

test("the proposals switch holds across a reload, and switching on asks for a run", async ({
  page,
}) => {
  test.setTimeout(90_000);
  let runs = 0;
  await page.route("**/api/v1/questions/proposals/preview", (route) =>
    route.fulfill({
      json: {
        counterparties: 0,
        examples: [],
        key_configured: true,
        enabled: false,
        failure: null,
      },
    }),
  );
  await page.route("**/api/v1/questions/proposals/run", (route) => {
    runs += 1;
    return route.fulfill({ status: 202, json: { started: false } });
  });

  await page.goto("/settings/categorization");
  const toggle = page.getByRole("switch", { name: SWITCH });
  await expect(toggle).toHaveAttribute("aria-checked", "false", { timeout: 15_000 });
  await expect(toggle).toBeEnabled();

  await toggle.click();
  await expect(toggle).toHaveAttribute("aria-checked", "true", { timeout: 10_000 });
  await expect.poll(() => runs, { timeout: 10_000 }).toBe(1);
  await page.reload();
  await expect(toggle).toHaveAttribute("aria-checked", "true", { timeout: 15_000 });

  await toggle.click();
  await expect(toggle).toHaveAttribute("aria-checked", "false", { timeout: 10_000 });
  await page.reload();
  await expect(toggle).toHaveAttribute("aria-checked", "false", { timeout: 15_000 });
  // Switching off asks for nothing.
  expect(runs).toBe(1);

  // And the backend says what the switch says.
  const config = await page.request.get("/api/v1/system/config");
  expect(config.ok(), `system config: ${config.status()}`).toBeTruthy();
  const saved = (await config.json()) as { category_proposals_enabled: boolean };
  expect(saved.category_proposals_enabled).toBe(false);
});
