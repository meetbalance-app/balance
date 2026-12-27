#!/usr/bin/env node
/**
 * check-landing-currency — each landing page shows its amounts in the currency of its language, and
 * the switch on the English page moves its prices, and only its prices, for this visit only (#1857,
 * replacing the browser language and the remembered choice of #1797; #1877).
 *
 * WHAT THE OWNER DECIDED (30 September 2026, evening): the currency follows the page's language,
 * never the browser language and never a stored choice. The English page is in dollars everywhere —
 * the prices, the hero amount, the story cards, the board under the hero — and so is the HTML the
 * prerender writes. Dutch and German are in euros, as they were. AND ON 1 OCTOBER 2026 (#1877),
 * replacing the rule that the switch moves every amount: the switch € / $ / £ at the prices (the
 * designer's, #1797) changes the prices only — the Cloud price, the line under it and the box —
 * while the hero, the story cards and the board stay in dollars. It is not remembered: no
 * localStorage, no cookie, no parameter in the address, so a reload or a language chosen again opens
 * on the page's own currency. No IP address is consulted.
 *
 * WHAT THIS CHECKS, in Chromium against the BUILT pages (`vite preview` of landing/dist on a port of
 * its own), because every one of these is decided in a browser at run time:
 *  - `/` opened by en-US, en-GB, en-CA, en and fr-FR, and by a Dutch and a German browser that
 *    chose English (the only way they reach `/`: the language redirect in index.html sends them on
 *    otherwise), each opens on $: the Cloud price, the monthly line under it, the box's month price
 *    and its percentage, the payment line, the hero's STILL FREE TO SPEND amount — and no € or £
 *    anywhere on the page but in the switch; the board under the hero is the dollar board;
 *  - the payment line follows the reader's route, not the currency (#1888): no browser hands the
 *    page a country, so the English page's language decides, and it says "Payment by card." in
 *    every currency the switch shows, euros included;
 *  - a browser that kept a currency under the old `balance-currency` key still opens on $;
 *  - apart from those figures and the payment line, the English text is the same for all of them,
 *    and it names both bank routes;
 *  - the switch is a radiogroup named Currency; a click and the arrow keys move the choice; after a
 *    click on £ the Cloud column is in pounds with no $ or € in it, and everything outside it —
 *    the hero amount, the story cards — is still in dollars, with no £ or €, under the same dollar
 *    board; the click stores nothing, sets no cookie and leaves the address as it was; a reload, and
 *    a language chosen again in the switcher, open on $;
 *  - /nl/ and /de/, opened by an en-US browser, show € and no $ or £ anywhere, carry no switch, and
 *    keep their own prices and their own board;
 *  - no request leaves the page's own origin, and none is anything but a static file;
 *  - the price column and the hero amount do not move when the currency changes, at 1440, 1024,
 *    768 and 390 wide;
 *  - the bank line stands on two lines at 1440 (#1822);
 *  - /, /nl/ and /de/ are no wider than a 390px screen (#2129: the German stats label broke it);
 *  - the founding page's letter stands beside its head at 1440 and under it at 1024, at the
 *    section's full width, while the honesty pieces keep their columns (#2129).
 *
 * THE ENGLISH BOARD: `board-en-usd.webp` where it exists in the build, else the euro board — the
 * stand-in `landing/src/prices.ts` declares in `BOARD_STAND_IN`, which
 * `scripts/check_landing_render.mjs` holds to the image's absence — and the same in every currency.
 *
 * WHAT IT DOES NOT COVER: the checkout (#1802 routes by the customer's country, not the currency),
 * what the board image itself shows (a picture, not text: `landing/scripts/capture-board.mjs`
 * refuses to write a board whose amounts carry another sign), how the page looks (the design
 * harness), and what the box serves.
 *
 * Usage: node scripts/check_landing_currency.mjs   (after `cd landing && npm run build`)
 * Env: PORT (default 41749). Exit 1 on findings, 0 on pass.
 */
import { spawn } from "node:child_process";
import { existsSync, readFileSync } from "node:fs";
import { dirname, resolve } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const HERE = dirname(fileURLToPath(import.meta.url));
const ROOT = resolve(HERE, "..");
const LANDING = resolve(ROOT, "landing");
const PLAYWRIGHT = [
  resolve(ROOT, "frontend/node_modules/playwright/index.mjs"),
  resolve(ROOT, "frontend/.next/standalone/node_modules/playwright/index.mjs"),
].find((p) => existsSync(p));
const PORT = Number(process.env.PORT) || 41749;
const ORIGIN = `http://localhost:${PORT}`;

const findings = [];
const fail = (what) => findings.push(what);

if (!existsSync(resolve(LANDING, "dist/index.html"))) {
  console.error("[landing-currency] landing/dist does not exist — build first (cd landing && npm run build)");
  process.exit(1);
}
if (!PLAYWRIGHT) {
  console.error("[landing-currency] Playwright is not installed (frontend/node_modules) — it drives the browser this check needs");
  process.exit(1);
}

/** What each currency's prices must show, from the owner's prices (€7.99 / €69, $7.99 / $69,
    £6.99 / £59). The hero stays at HERO in every one of them (#1877). */
const EXPECT = {
  EUR: { symbol: "€", year: "€69", perMonth: "€5.75", month: "€7.99", saves: "28", payment: "Payment by card." },
  USD: { symbol: "$", year: "$69", perMonth: "$5.75", month: "$7.99", saves: "28", payment: "Payment by card." },
  GBP: { symbol: "£", year: "£59", perMonth: "£4.92", month: "£6.99", saves: "30", payment: "Payment by card." },
};
const HERO = "$1,842";
/** Who opens `/`: every one of them lands on dollars. A Dutch or German browser reaches `/` only
    after choosing English (`balance-lang`, index.html); without it the redirect sends it on. */
const READERS = [["en-US"], ["en-GB"], ["en-CA"], ["en"], ["fr-FR"], ["nl-NL", "en"], ["de-DE", "en"]];
const BANK_ROUTES = "Enable Banking in Europe and the UK, SimpleFIN in the US and Canada";

/** The English board, whatever the currency: the dollar board where the build has it, else the euro board. */
const ENGLISH_BOARD = existsSync(resolve(LANDING, "dist/screenshots/board-en-usd.webp"))
  ? "/screenshots/board-en-usd.webp"
  : "/screenshots/board-en-eur.webp";

/** The copy's own Dutch and German price strings: they must reach the page untouched, the terms
    with the euro savings percent in `{saves}` (#2938) and the EU route's payment line of their
    language in `{payment}` (a reader whose country is unknown, #1888). */
function lockedCopy(locale) {
  const copy = readFileSync(resolve(LANDING, "src/copy.ts"), "utf8");
  const start = copy.indexOf(`const ${locale}: Copy = {`);
  const block = copy.slice(start, copy.indexOf("\n};", start));
  const field = (name) => /'([^']*)'/.exec(block.slice(block.indexOf(`\n    ${name}: `)))[1];
  const eu = /\beu: '([^']*)'/.exec(block.slice(block.indexOf("\n    payment: ")))[1];
  return { price: field("cloudPrice"), note: field("cloudPriceNote"), terms: field("cloudTerms").replace("{saves}", EXPECT.EUR.saves).replace("{payment}", eu) };
}

/** Everything the English page shows that must be the same whatever the currency. */
const sameText = (text) =>
  text
    .replace(/[€$£]\s?[\d.,]+/g, "¤")
    .replace(/about \d+%/g, "about ¤%")
    .replace(/Payment by card, Apple Pay or Google Pay, through Stripe\.|Payment by card\./g, "¤pay")
    .replace(/[€$£]/g, "¤");

async function serverIsUp() {
  try {
    return (await fetch(ORIGIN, { signal: AbortSignal.timeout(1000) })).ok;
  } catch {
    return false;
  }
}

let server = null;
let browser = null;
try {
  if (await serverIsUp()) throw new Error(`something already answers on ${ORIGIN}; set PORT to a free port`);
  server = spawn(resolve(LANDING, "node_modules/.bin/vite"), ["preview", "--port", String(PORT), "--strictPort"], {
    cwd: LANDING,
    stdio: "ignore",
    detached: true,
  });
  for (let i = 0; i < 75 && !(await serverIsUp()); i++) await new Promise((r) => setTimeout(r, 400));
  if (!(await serverIsUp())) throw new Error(`vite preview did not come up on ${ORIGIN}`);

  const { chromium } = await import(pathToFileURL(PLAYWRIGHT).href);
  browser = await chromium.launch();

  /** A fresh reader: a browser language, a language chosen before (`lang`), optionally a currency
      kept under the key an earlier version of the page wrote. */
  async function reader(language, { lang, stored, width = 1440 } = {}) {
    const context = await browser.newContext({ locale: language, viewport: { width, height: 900 } });
    if (lang) await context.addInitScript((l) => localStorage.setItem("balance-lang", l), lang);
    if (stored) await context.addInitScript((c) => localStorage.setItem("balance-currency", c), stored);
    const page = await context.newPage();
    page.on("request", (req) => {
      const url = req.url();
      if (!url.startsWith(`${ORIGIN}/`) && !url.startsWith("data:"))
        fail(`${language}: a request left the page's origin — ${url}`);
      else if (url.startsWith(`${ORIGIN}/api`) || req.method() !== "GET")
        fail(`${language}: a request that is not a static file — ${req.method()} ${url}`);
    });
    return { context, page };
  }
  const settle = async (page) => {
    await page.waitForSelector("#pricing .ps-cloud");
    await page.evaluate(() => document.fonts.ready);
  };
  const open = async (page, path = "/") => {
    await page.goto(`${ORIGIN}${path}`, { waitUntil: "load" });
    await settle(page);
  };
  const shown = (page) =>
    page.evaluate(() => {
      /* The Cloud column: the Cloud half of the price split (the owner, 11 October 2026) — its cells,
         price, rows and box, one per row of the split. */
      const cells = [...document.querySelectorAll("#pricing .ps-cloud")];
      const cloud = cells.length ? { contains: (el) => cells.some((c) => c.contains(el)), innerText: cells.map((c) => c.innerText).join("\n") } : null;
      const group = document.querySelector('[role="radiogroup"]');
      /* Every word on the page but the switch's, hidden ones included — a folded paragraph is
         still the page — and the attributes a screen reader reads; and the same without the Cloud
         column, the prices the switch moves (#1877). */
      const words = [];
      const rest = [];
      const walk = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
      while (walk.nextNode()) {
        const el = walk.currentNode.parentElement;
        if (el && !el.closest('[role="radiogroup"], script, style, noscript')) {
          words.push(walk.currentNode.data);
          if (!(cloud && cloud.contains(el))) rest.push(walk.currentNode.data);
        }
      }
      for (const el of document.body.querySelectorAll("[alt], [aria-label], [title], [placeholder]"))
        if (!el.closest('[role="radiogroup"]'))
          for (const a of ["alt", "aria-label", "title", "placeholder"])
            if (el.getAttribute(a)) {
              words.push(el.getAttribute(a));
              if (!(cloud && cloud.contains(el))) rest.push(el.getAttribute(a));
            }
      return {
        cloud: cloud ? cloud.innerText : "",
        rest: rest.join("\n"),
        hero: document.querySelector(".hero-free")?.textContent ?? "",
        body: document.body.innerText,
        words: words.join("\n"),
        board: document.querySelector(".board-shot img")?.getAttribute("src") ?? null,
        lang: document.documentElement.lang,
        path: location.pathname,
        href: location.href,
        group: group ? group.getAttribute("aria-label") : null,
        checked: [...document.querySelectorAll('[role="radio"][aria-checked="true"]')].map((b) => b.textContent),
      };
    });
  /** What the page keeps between visits: a click on the switch must add nothing to it. */
  const kept = (page) =>
    page.evaluate(() => ({
      local: Object.keys(localStorage).sort(),
      session: Object.keys(sessionStorage).sort(),
      cookie: document.cookie,
      href: location.href,
    }));
  /** `text` shows `sign` and no other currency's sign (the switch is never in it). */
  const onlySign = (label, text, sign) => {
    if (!text.includes(sign)) fail(`${label}: no ${sign} anywhere`);
    for (const other of ["€", "$", "£"])
      if (other !== sign && text.includes(other)) {
        const at = text.indexOf(other);
        fail(`${label}: ${other} where only ${sign} belongs — “${text.slice(Math.max(0, at - 40), at + 30).replace(/\s+/g, " ")}”`);
      }
  };
  /** The prices in `currency`, everything else on the English page in dollars (#1877). */
  const holds = (label, s, currency) => {
    const e = EXPECT[currency];
    const want = [e.year, `${e.perMonth} / month when billed yearly`, `Cloud month to month is ${e.month}; paying yearly saves about ${e.saves}%.`, e.payment];
    for (const w of want) if (!s.cloud.includes(w)) fail(`${label}: the Cloud column should show “${w}” — it shows “${s.cloud.replace(/\s+/g, " ").slice(0, 300)}”`);
    if (s.hero.trim() !== HERO) fail(`${label}: the hero amount should be ${HERO} whatever the switch shows — it is “${s.hero.trim()}”`);
    onlySign(`${label}, the Cloud column`, s.cloud, e.symbol);
    onlySign(`${label}, outside the prices`, s.rest, "$");
    if (s.board !== ENGLISH_BOARD) fail(`${label}: the board is ${s.board}, not ${ENGLISH_BOARD}`);
    if (s.group !== "Currency") fail(`${label}: no radiogroup named Currency (found ${s.group})`);
    if (s.checked.join() !== e.symbol) fail(`${label}: the checked radio is “${s.checked.join()}”, not ${e.symbol}`);
    if (s.path !== "/" || s.lang !== "en") fail(`${label}: not the English page (${s.path}, lang=${s.lang})`);
  };

  /* Every reader of `/` opens on dollars, whatever the browser says. */
  const texts = new Map();
  for (const [language, lang] of READERS) {
    const { context, page } = await reader(language, { lang });
    await open(page);
    const s = await shown(page);
    holds(language, s, "USD");
    if (!s.body.includes(BANK_ROUTES)) fail(`${language}: the bank line does not name both routes`);
    texts.set(language, sameText(s.body));
    await context.close();
  }
  const reference = texts.get("en");
  for (const [language, text] of texts)
    if (text !== reference) {
      const a = reference.split("\n"), b = text.split("\n");
      const i = a.findIndex((line, k) => line !== b[k]);
      fail(`${language}: the English text differs from en's beyond the currency — first at “${b[i]}” against “${a[i]}”`);
    }

  /* A currency kept by an earlier version of the page is not read. */
  {
    const { context, page } = await reader("en-GB", { stored: "GBP" });
    await open(page);
    holds("en-GB with £ kept from an earlier visit", await shown(page), "USD");
    await context.close();
  }

  /* A click moves the prices alone and keeps nothing; a reload and a language chosen again start over. */
  {
    const { context, page } = await reader("en-US");
    await open(page);
    const before = await kept(page);
    await page.getByRole("radio", { name: "£" }).click();
    holds("after choosing £", await shown(page), "GBP");
    const after = await kept(page);
    if (JSON.stringify(after) !== JSON.stringify(before))
      fail(`choosing £ kept something: ${JSON.stringify(before)} became ${JSON.stringify(after)} — the choice lasts this visit only`);
    await page.getByRole("radio", { name: "€" }).click();
    holds("after choosing €", await shown(page), "EUR");
    await page.reload({ waitUntil: "load" });
    await settle(page);
    holds("€ chosen, after a reload", await shown(page), "USD");
    await page.getByRole("radio", { name: "£" }).click();
    await Promise.all([page.waitForURL(`${ORIGIN}/nl/`), page.locator('a[hreflang="nl"]:visible').first().click()]);
    await settle(page);
    await Promise.all([page.waitForURL(`${ORIGIN}/`), page.locator('a[hreflang="en"]:visible').first().click()]);
    await settle(page);
    holds("£ chosen, then Dutch and English again in the switcher", await shown(page), "USD");
    await page.getByRole("radio", { name: "$" }).focus();
    await page.keyboard.press("ArrowRight");
    holds("ArrowRight from $", await shown(page), "GBP");
    await page.keyboard.press("ArrowRight");
    holds("ArrowRight from £ (wraps to €)", await shown(page), "EUR");
    await page.keyboard.press("ArrowLeft");
    holds("ArrowLeft from €", await shown(page), "GBP");
    await page.keyboard.press("ArrowUp");
    holds("ArrowUp from £", await shown(page), "USD");
    const focused = await page.evaluate(() => document.activeElement?.getAttribute("aria-checked"));
    if (focused !== "true") fail("the arrow keys moved the choice but not the focus with it");
    await context.close();
  }

  /* Dutch and German are in euros, whoever opens them, with their own text and their own board. The
     German hero writes the figure, a no-break space, then € (#2129, the designer's B3), as its cards
     do (#2074); the Dutch keeps € in front. */
  for (const [locale, heroAmount] of [["nl", "€ 1.842"], ["de", "1.842\u00a0€"]]) {
    const { context, page } = await reader("en-US", { stored: "USD" });
    await open(page, `/${locale}/`);
    const s = await shown(page);
    const want = lockedCopy(locale);
    if (s.path !== `/${locale}/`) fail(`/${locale}/: opened ${s.path} instead`);
    if (s.group !== null) fail(`/${locale}/: carries a currency switch; the owner kept Dutch and German unchanged`);
    for (const w of [want.price, want.note, want.terms])
      if (!s.cloud.replace(/\s+/g, " ").includes(w)) fail(`/${locale}/: the Cloud column no longer shows its own “${w}”`);
    if (s.hero.trim() !== heroAmount) fail(`/${locale}/: the hero amount is “${s.hero.trim()}”, not “${heroAmount}”`);
    onlySign(`/${locale}/ opened by en-US`, s.words, "€");
    if (s.board !== `/screenshots/board-${locale}.webp`) fail(`/${locale}/: the board is ${s.board}, not /screenshots/board-${locale}.webp`);
    await context.close();
  }

  /* Nothing moves when the currency changes. */
  for (const width of [1440, 1024, 768, 390]) {
    const { context, page } = await reader("en", { width });
    await open(page);
    const boxes = {};
    for (const [currency, e] of Object.entries(EXPECT)) {
      await page.getByRole("radio", { name: e.symbol }).click();
      boxes[currency] = await page.evaluate(() => {
        const rect = (el) => {
          const r = el.getBoundingClientRect();
          return [r.top + scrollY, r.height].map((n) => Math.round(n * 10) / 10);
        };
        const cloud = [...document.querySelectorAll("#pricing .ps-cloud")];
        return {
          column: cloud.flatMap((cell) => [...cell.children].map(rect)),
          rows: [...document.querySelectorAll('#pricing .price-split [role="listitem"]')].map(rect),
          hero: rect(document.querySelector(".hero-free")),
          after: rect(document.querySelector(".bank-line")),
        };
      });
    }
    for (const currency of ["EUR", "GBP"])
      if (JSON.stringify(boxes[currency]) !== JSON.stringify(boxes.USD))
        fail(`${width}px: the price column or the hero amount moves between $ and ${EXPECT[currency].symbol} — ${JSON.stringify(boxes.USD)} against ${JSON.stringify(boxes[currency])}`);
    if (width === 1440) {
      const lines = await page.evaluate(() => {
        const el = document.querySelector(".bank-line");
        return Math.round(el.getBoundingClientRect().height / parseFloat(getComputedStyle(el).lineHeight));
      });
      if (lines !== 2) fail(`1440px: the bank line stands on ${lines} line(s), not 2`);
    }
    await context.close();
  }

  /* NOTHING RUNS PAST A PHONE'S EDGE (#2129, the designer's A8): the German stats label
     AUSZUGSFORMATE stood 119px wide at its letter spacing and pushed /de/ to 394px on a 390px
     screen, so the page moved sideways. It breaks at its soft hyphen now. */
  for (const path of ["/", "/nl/", "/de/"]) {
    const { context, page } = await reader("en-US", { width: 390 });
    await open(page, path);
    const wide = await page.evaluate(() => document.documentElement.scrollWidth);
    if (wide > 390) fail(`${path} at 390px: the page is ${wide}px wide and moves sideways`);
    await context.close();
  }

  /* A WIDE, SHORT SCREEN KEEPS THE HERO'S TWO COLUMNS. A foldable opened flat and held sideways is
     about 890-950 CSS px wide and 580-630 tall; the ≤1100 stack put the sign under the headline and
     off the first screen. From 820 both columns stand side by side there, inside the page, and the
     scroll hint anchored to the row's bottom stays clear of the buttons (German's stand lowest).
     And the body is the page's own colour: WebKit paints the area behind its toolbars and the
     overscroll with the body's background, and an inline dark one showed as a dark band at the
     bottom and right edge. */
  for (const path of ["/", "/nl/", "/de/"])
    for (const [width, height] of [[820, 600], [890, 626], [951, 620]]) {
      const { context, page } = await reader("en-US", { width });
      await page.setViewportSize({ width, height });
      await open(page, path);
      const m = await page.evaluate(() => {
        const box = (sel) => document.querySelector(sel).getBoundingClientRect();
        const bg = (el) => getComputedStyle(el).backgroundColor;
        return {
          words: box(".hero-words"), sign: box(".hero-sign"), cta: box(".hero-cta.cta-row"), hint: box(".hero-scroll"),
          wide: document.documentElement.scrollWidth,
          html: bg(document.documentElement), body: bg(document.body),
        };
      });
      const at = `${path} at ${width}×${height}`;
      if (m.sign.left < m.words.right - 0.5 || m.sign.top > m.words.bottom)
        fail(`${at}: the hero's sign does not stand beside its words (words ${Math.round(m.words.left)}-${Math.round(m.words.right)}, sign from ${Math.round(m.sign.left)})`);
      if (m.sign.right > width + 0.5) fail(`${at}: the hero's sign runs past the screen's edge (${Math.round(m.sign.right)}px)`);
      if (m.hint.top < m.cta.bottom) fail(`${at}: the scroll hint (from ${Math.round(m.hint.top)}px) covers the buttons (to ${Math.round(m.cta.bottom)}px)`);
      if (m.wide > width) fail(`${at}: the page is ${m.wide}px wide and moves sideways`);
      if (m.body !== m.html) fail(`${at}: the body's background (${m.body}) is not the page's (${m.html})`);
      await context.close();
    }

  /* THE FOUNDING LETTER GOES UNDER THE HEAD WHERE IT WOULD BE NARROWER THAN 280PX (#2129, the
     designer's A10): beside the 640px head column and its 72px padding it had 119px of text at 1024,
     which is not a column. Below 1185px it stands under the head at the section's full width, 34px
     under it, with no rule and no padding, while the head keeps its 640px; at 1440 it stands beside
     the head with 535px. The two honesty pieces keep their columns at 1024. */
  for (const path of ["/founding/", "/founding/nl/", "/founding/de/"])
    for (const width of [1024, 1440]) {
      // A context of its own: the founding page asks the API for its checkout state, which reader() refuses.
      const context = await browser.newContext({ locale: "en-US", viewport: { width, height: 900 } });
      const page = await context.newPage();
      await page.goto(`${ORIGIN}${path}`, { waitUntil: "load" });
      await page.evaluate(() => document.fonts.ready);
      const m = await page.evaluate(() => {
        const [first, honesty] = document.querySelectorAll("section.fnd");
        const [head, , letter] = first.children;
        const box = (el) => el.getBoundingClientRect();
        const px = (el, side) => parseFloat(getComputedStyle(el)[side]);
        const [a, , b] = honesty.children;
        return {
          head: box(head), letter: box(letter), sub: box(head.lastElementChild),
          content: first.clientWidth - px(first, "paddingLeft") - px(first, "paddingRight"),
          text: letter.clientWidth - px(letter, "paddingLeft") - px(letter, "paddingRight"),
          pieces: [box(a), box(b)],
        };
      });
      const at = `${path} at ${width}px`;
      if (width === 1024) {
        if (m.letter.top < m.sub.bottom) fail(`${at}: the letter stands beside the head (${Math.round(m.text)}px of text), not under it`);
        if (Math.abs(m.letter.width - m.content) > 0.5) fail(`${at}: the letter is ${m.letter.width}px wide, not the section's ${m.content}px`);
        if (Math.abs(m.letter.top - m.head.bottom - 34) > 0.5) fail(`${at}: the letter stands ${m.letter.top - m.head.bottom}px under the head, not 34px`);
        if (Math.abs(m.head.width - 640) > 0.5) fail(`${at}: the head column is ${m.head.width}px wide, not its 640px`);
        if (m.pieces[1].left < m.pieces[0].right) fail(`${at}: the two honesty pieces no longer stand side by side`);
      } else if (m.letter.left < m.head.right || m.text < 280) {
        fail(`${at}: the letter does not stand beside the head with at least 280px of text (${Math.round(m.text)}px)`);
      }
      await context.close();
    }
} catch (err) {
  fail(`the check could not run: ${err.message}`);
} finally {
  if (browser) await browser.close();
  if (server) {
    try {
      process.kill(-server.pid, "SIGTERM");
    } catch {
      /* already gone */
    }
  }
}

if (findings.length) {
  console.error(`[landing-currency] ${findings.length} finding(s):\n`);
  for (const f of findings) console.error(`  - ${f}`);
  process.exit(1);
}
console.log("[landing-currency] / opens on $ for every browser language (en-US, en-GB, en-CA, en, fr-FR, and nl and de that chose English) and whatever an earlier visit kept; the switch moves the prices and nothing else — the hero, the cards and the board stay in $ (#1877) — keeps nothing, and a reload or a language chosen again opens on $; /nl/ and /de/ are in € for an en-US browser; no request left the origin; the price column and the hero amount hold still at 1440, 1024, 768 and 390; no page runs past a 390px screen; at 820×600, 890×626 and 951×620 the hero keeps its two columns inside the page, clear of its scroll hint, and the body has the page's colour; the founding letter stands beside its head at 1440 and under it at 1024.");
console.log("  NOT COVERED: the checkout's route (#1802), what the board image itself shows, how the page looks (the design harness), and what the box serves.");
