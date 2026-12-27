import { test, expect, type Locator, type Page } from "@playwright/test";

import { RUN_TAG, createManualAccount, csrfHeaders, deleteAccount } from "./helpers/ledger";
import { AVATAR_NAME } from "./helpers/session";

/**
 * AN ACCOUNT CARD OPENS WHERE IT IS CLICKED (the owner, 27 September 2026). The button that opens
 * the card lies under its head, and the head's two columns stood on it edge to edge: the name
 * renames, the balance edits, the tile is the grip, and only a sliver beside the tile was left to
 * open the card, while the whole card lit up on hover. A click is a point on the screen, so these
 * are clicks at points (`page.mouse`), not clicks on elements: what matters is what lies there.
 */
const NAME = `E2E open ${RUN_TAG}`;
const IBAN = `E2EOPEN${RUN_TAG.toUpperCase()}`;

let accountId: string | null = null;

test.afterAll(async ({ request }) => {
  if (!accountId) return;
  await deleteAccount(request, await csrfHeaders(request), accountId);
});

async function clickAt(
  page: Page,
  target: Locator,
  where: (box: { x: number; y: number; width: number; height: number }) => { x: number; y: number },
) {
  /* WHERE IT STANDS ONCE IT STOPS MOVING (#2138). The panel slides in for 560 ms and the card is
     visible from its first frame, so a box read during the slide is a point the card has left by
     the click: the retry trace of run 39847453452 read the account number at x 1025 and, 300 ms
     later, at x 1004. Four first attempts on CI clicked beside the number and the card stayed
     shut. Two reads 100 ms apart that agree mean the slide is over. */
  let last = "";
  await expect
    .poll(
      async () => {
        const now = JSON.stringify(await target.boundingBox());
        const still = now !== "null" && now === last;
        last = now;
        return still;
      },
      { intervals: [100], timeout: 5_000 },
    )
    .toBe(true);
  const box = await target.boundingBox();
  expect(box, "the target is drawn").not.toBeNull();
  if (!box) return;
  const { x, y } = where(box);
  await page.mouse.click(x, y);
}

test("the account number and the card's edge open the card; the name renames", async ({ page }) => {
  test.setTimeout(60_000);
  accountId = await createManualAccount(page.request, await csrfHeaders(page.request), {
    iban: IBAN,
    name: NAME,
    balance: 120,
  });

  // The accounts panel, reached the way `debt-account.spec.ts` reaches it: the user menu.
  await page.goto("/");
  await page.getByRole("button", { name: AVATAR_NAME }).first().click();
  await page
    .getByRole("menu", { name: /^account$/i })
    .getByRole("menuitem", { name: /^accounts$/i })
    .click();
  const panel = page.getByRole("dialog", { name: /^accounts$/i });
  // Found by its account number, grouped in fours as the card draws it: while the name is being
  // renamed it is a field's value, which is not text on the card.
  const card = panel.locator("div.group.rounded-card", {
    hasText: IBAN.replace(/(.{4})(?=.)/g, "$1 "),
  });
  await expect(card).toBeVisible({ timeout: 15_000 });
  const toggle = card.getByRole("button", { name: "Account settings" });
  await expect(toggle).toHaveAttribute("aria-expanded", "false");

  // The account number: the middle of the line it is drawn on.
  const iban = card.locator("span.font-mono").first();
  await clickAt(page, iban, (b) => ({ x: b.x + b.width / 2, y: b.y + b.height / 2 }));
  await expect(toggle).toHaveAttribute("aria-expanded", "true");
  await clickAt(page, iban, (b) => ({ x: b.x + b.width / 2, y: b.y + b.height / 2 }));
  await expect(toggle).toHaveAttribute("aria-expanded", "false");

  // The card's own padding above the head, in the middle of the card.
  await clickAt(page, card, (b) => ({ x: b.x + b.width / 2, y: b.y + 6 }));
  await expect(toggle).toHaveAttribute("aria-expanded", "true");
  await clickAt(page, card, (b) => ({ x: b.x + b.width / 2, y: b.y + 6 }));
  await expect(toggle).toHaveAttribute("aria-expanded", "false");

  // The name is a control of its own: it renames, and the card stays as it was.
  const name = card.getByText(NAME, { exact: true });
  await clickAt(page, name, (b) => ({ x: b.x + b.width / 2, y: b.y + b.height / 2 }));
  await expect(card.getByRole("textbox", { name: "Edit name" })).toHaveValue(NAME);
  await expect(toggle).toHaveAttribute("aria-expanded", "false");
});
