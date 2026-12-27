import { test, expect, type Locator, type Page } from "@playwright/test";

/**
 * THE HELP, WALKED THE WAY A READER WALKS IT (#516).
 *
 * A search result opened nothing and ten help gates stayed green, because every one of them asks
 * whether a page EXISTS and none asks whether anyone can arrive. `help-navigation.test.tsx` now
 * covers the entrances in jsdom; this is the one journey that render tests cannot do, and it is
 * here rather than there for a concrete reason: the last step lands on a `##` fragment, and a
 * fragment landing is a fact about LAYOUT. jsdom has none, so `scroll-mt`, a sticky column and
 * `scrollIntoView` are all no-ops in it — a render test would assert the anchor's href and call
 * that arrival, which is the exact mistake this issue is about.
 *
 * It is also the first spec in `e2e/` to open `/help` at all. The suite had seven.
 *
 * THREE INSTRUMENTS WERE WRONG BEFORE THIS ONE, all three green-looking and all three failing
 * against an app that worked. They are written down because each is a way of asserting the shadow
 * of the thing instead of the thing:
 *
 *   · `page.waitForURL` waits for a LOAD event, and moving between two app routes is a history
 *     change with no load to wait for.
 *   · THE URL ITSELF IS A LAGGING INDICATOR HERE. The App Router holds the address until the new
 *     route's payload has arrived, so under a loaded box `toHaveURL` was still reporting the
 *     dashboard twenty seconds after a click that was working. Every step below therefore waits
 *     for the DESTINATION'S OWN CONTENT and checks the address afterwards — which is also the
 *     stronger claim, since #516 was precisely a URL that changed while the screen did not.
 *   · `window.scrollY` stays 0 here however far the reader has read. This app scrolls inside
 *     `main`, not the window — the note beside the sticky column in `help-screen.tsx` says so and
 *     computes a height from it. So the landing is measured on the SECTION's own position in the
 *     viewport, which is true whichever box does the scrolling.
 *
 * Empty database on purpose (#502 tracks that): the help corpus is static content, so this
 * journey is the same on a fresh install as on a full one.
 */
/**
 * Signed in, or the walk fails. It returned early on a redirect to the sign-in screen, green,
 * having walked nothing (#1745). A redirect the browser makes after this check fails the first
 * step instead, which no longer has a way out.
 */
async function expectSignedIn(page: Page): Promise<void> {
  expect(page.url(), "signed out: global-setup's session did not reach this page").not.toContain(
    "/login",
  );
  // THE ADDRESS ALONE CANNOT FAIL (#1793): the gate draws the sign-in screen in place, and there is
  // no `/login` address. The sign-in screen has no `main`; the signed-in shell does (#1790).
  await expect(
    page.locator("main"),
    "signed out: the sign-in screen stands where the page should",
  ).toBeVisible({ timeout: 10_000 });
}

/**
 * Follow a way in, and wait until what it leads to is on the screen.
 *
 * IT KEEPS OFFERING THE CLICK, which needs saying because it looks like the sloppiness this spec
 * exists to catch. The first click after a page load races hydration: React has attached its
 * handler and calls `preventDefault`, its router is not mounted yet, and the native navigation it
 * just cancelled never happens either — measured, the opening step failed two runs in three
 * without this. An entrance that is never honoured still fails: the poll runs out and says which
 * one it was.
 */
async function follow(entrance: Locator, arrival: Locator, what: string): Promise<void> {
  await expect
    .poll(
      async () => {
        if (await arrival.isVisible()) return true;
        await entrance.click({ timeout: 5_000 }).catch(() => {});
        return arrival.isVisible();
      },
      { timeout: 45_000, intervals: [500, 1_000, 2_000, 3_000, 5_000], message: what },
    )
    .toBe(true);
}

test.describe("Help — one reader, from the header to a section", () => {
  /* The whole walk is five navigations on a box that is also running the rest of the suite — and
     the budget has to hold what the walk can ASK for, not what it usually spends. `follow()` is
     allowed 45s of polling with a 5s click inside it, and the test calls it three times: 150s,
     plus the 10s wait at the end. 120s was under its own arithmetic, so the retries past the
     two-minute mark were a promise the runner could not keep. See
     frontend/scripts/check-e2e-timeout-budget.mjs, which now counts what a helper costs. */
  test.setTimeout(180_000);

  test("header icon → start page → article → the section an anchor names", async ({ page }) => {
    // The "On this page" column is `xl:` only — below that width it is not drawn at all, and the
    // last step of this walk would have nothing to click.
    await page.setViewportSize({ width: 1440, height: 900 });

    await page.goto("/");
    await expectSignedIn(page);

    // 1 · THE HEADER ICON. Its accessible name is `HELP_UI.title` — the one place that name is
    // written — and it is a label rather than visible text, so this is the only handle it has.
    // 2 · THE START PAGE, which is what arriving means: the questions are the first thing on it.
    const startPage = page.getByRole("heading", { name: "What do you want to know?" });
    await follow(
      page.getByRole("link", { name: "Help", exact: true }).first(),
      startPage,
      "the header's Help icon never opened the help",
    );
    await expect(page).toHaveURL(/\/help(\?|$)/);
    expect(
      await page.getByRole("heading", { level: 1 }).count(),
      "the index is not an article — nothing on it claims to be one",
    ).toBe(0);

    // 3 · A QUESTION OPENS ITS ANSWER. This is the click that did nothing when the surface was a
    // result list that never got out of the way.
    const title = page.getByRole("heading", { level: 1 });
    await follow(
      page.getByRole("button", { name: /This figure is not what I expected/i }),
      title,
      "the start page's first question opened no article",
    );
    await expect(page).toHaveURL(/\/help\?p=/);
    expect(
      ((await title.textContent()) ?? "").trim().length,
      "the article must have its own heading on screen",
    ).toBeGreaterThan(0);

    // 4 · A SECTION — one from the middle of "On this page", and the choice is measured rather
    // than convenient. The LAST entry cannot be tested this way: there is nothing below it to
    // scroll, so the document runs out and it stops partway up the window (359px of 900, in the
    // run that found this) however correctly the landing worked. A section with text after it is
    // the only one whose position answers the question.
    const onThisPage = page.getByRole("navigation", { name: "On this page" });
    await expect(onThisPage).toBeVisible();
    const links = onThisPage.getByRole("link");
    const anchor = links.nth(Math.floor((await links.count()) / 2));
    const fragment = (await anchor.getAttribute("href"))!.slice(1);

    const heading = page.locator(`[id="${fragment}"]`);
    const before = (await heading.boundingBox())!.y;
    expect(
      before,
      "the section must start below the fold, or this step proves nothing",
    ).toBeGreaterThan(900);

    await anchor.click();
    await expect(page).toHaveURL(new RegExp(`#${fragment}$`));

    // THE ASSERTION THAT NEEDS A BROWSER: the section is now at the top of what the reader is
    // scrolling, and it got there by moving. `HelpForError` shipped for months landing every
    // reader at the top of `errors` with its href perfectly correct — this is that bug's shape.
    //
    // The window, and it is the window again: the page scrolls the DOCUMENT since her ground
    // change of 11 September 2026, so a fragment lands the section at the top of the window
    // rather than at the top of an inner box that started 28px down.
    await expect
      .poll(async () => Math.round((await heading.boundingBox())?.y ?? Number.MAX_SAFE_INTEGER), {
        timeout: 10_000,
        message: "the section the fragment names never reached the top of the window",
      })
      .toBeLessThan(200);

    // 5 · AND THE WAY BACK, which had no test of any kind.
    await follow(
      page.getByRole("link", { name: "All topics" }).first(),
      startPage,
      "All topics did not return to the index",
    );
  });
});
