#!/usr/bin/env node
/**
 * check-landing-currency — each landing page shows its amounts in the currency of its language, and
 * the switch on the English page moves the Cloud's prices, and only those, for this visit only
 * (#1857, #1877); and no page is wider than its window.
 *
 * WHAT THE OWNER DECIDED (30 September and 1 October 2026): the currency follows the page's
 * language, never the browser language and never a stored choice. The English page is in dollars, and
 * so is the HTML the prerender writes; Dutch and German are in euros. The switch € / $ / £ beside the
 * prices changes the prices and nothing else. It is not remembered: no localStorage, no cookie, no
 * parameter in the address, so a reload or a language chosen again opens on the page's own currency.
 * No IP address is consulted.
 *
 * WHAT THIS CHECKS, in Chromium against the BUILT pages (`vite preview` of landing/dist on a port of
 * its own), because every one of these is decided in a browser at run time:
 *  - `/` opened by en-US, en-GB, en-CA, en and fr-FR, and by a Dutch and a German browser that chose
 *    English (the only way they reach `/`: the language redirect in index.html sends them on
 *    otherwise), each opens on $, with the same text for all of them, whatever currency an earlier
 *    version of the page kept;
 *  - the switch is a group named Currency with one pressed button; a click moves the prices, leaves
 *    every other word on the page as it was, stores nothing, sets no cookie and leaves the address;
 *    a reload, and a language chosen again in the switcher, open on $; the keyboard reaches it;
 *  - /nl/ and /de/, opened by an en-US browser, show € and no $ or £, carry no switch, and write
 *    their prices their own way;
 *  - no request leaves the page's own origin, and none is anything but a static file;
 *  - nothing moves when the currency changes, at 1440, 1024, 768 and 390 wide;
 *  - no page is wider than its window and no text is cut off at its edge, from a phone to a wide screen, a foldable held sideways
 *    included, and the body is the page's own colour (WebKit paints it behind its toolbars);
 *  - on a low phone and a foldable, closed and open, no disc hangs over the words, the install
 *    command stays inside its box, and every word is on the screen; a phone on its side reads
 *    plain text.
 *
 * WHAT IT DOES NOT COVER: the checkout (#1802 routes by the customer's country, not the currency),
 * what the pictures of the app show and the canvas draws beside its discs, how the page looks, and what a server
 * serves.
 *
 * Usage: node scripts/check_landing_currency.mjs   (after `cd landing && npm run build`)
 * Env: PORT (default 41749). Exit 1 on findings, 0 on pass.
 */
import { spawn } from "node:child_process";
import { existsSync } from "node:fs";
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

/** What each currency's prices must show, from the owner's prices, and what Dutch and German write. */
const EXPECT = {
  EUR: { symbol: "€", year: "€69 a year", month: "or €7.99 month to month" },
  USD: { symbol: "$", year: "$69 a year", month: "or $7.99 month to month" },
  GBP: { symbol: "£", year: "£59 a year", month: "or £6.99 month to month" },
};
const OWN = {
  nl: ["€69 per jaar", "of €7,99 per maand"],
  de: ["69\u00a0€ im Jahr", "oder 7,99\u00a0€ im Monat"],
};
/** Who opens `/`: every one of them lands on dollars. A Dutch or German browser reaches `/` only
    after choosing English (`balance-lang`, index.html); without it the redirect sends it on. */
const READERS = [["en-US"], ["en-GB"], ["en-CA"], ["en"], ["fr-FR"], ["nl-NL", "en"], ["de-DE", "en"]];
const PAGES = ["/", "/nl/", "/de/"];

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
  async function reader(language, { lang, stored, width = 1440, height = 900, motion } = {}) {
    const context = await browser.newContext({ locale: language, viewport: { width, height }, reducedMotion: motion });
    if (lang) await context.addInitScript((l) => localStorage.setItem("balance-lang", l), lang);
    if (stored) await context.addInitScript((c) => localStorage.setItem("balance-currency", c), stored);
    const page = await context.newPage();
    page.setDefaultTimeout(10_000);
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
    await page.waitForSelector(".act-choice");
    await page.evaluate(() => document.fonts.ready);
  };
  const open = async (page, path = "/") => {
    await page.goto(`${ORIGIN}${path}`, { waitUntil: "load" });
    await settle(page);
  };
  /** The page's words, hidden ones and the attributes a screen reader reads included; the switch and
      the shell's prompt before the install command are no amounts. `rest` leaves the prices out. */
  const shown = (page) =>
    page.evaluate(() => {
      const words = [];
      const rest = [];
      const add = (el, text) => {
        if (!el || el.closest(".currency, script, style, noscript") || (el.matches(".install > [aria-hidden]"))) return;
        words.push(text);
        if (!el.closest(".act-choice")) rest.push(text);
      };
      const walk = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
      while (walk.nextNode()) add(walk.currentNode.parentElement, walk.currentNode.data);
      for (const el of document.body.querySelectorAll("[alt], [aria-label], [title], [placeholder]"))
        for (const a of ["alt", "aria-label", "title", "placeholder"]) if (el.getAttribute(a)) add(el, el.getAttribute(a));
      const group = document.querySelector('.currency[role="group"]');
      return {
        prices: document.querySelector(".act-choice").textContent,
        rest: rest.join("\n"),
        words: words.join("\n"),
        lang: document.documentElement.lang,
        path: location.pathname,
        group: group ? group.getAttribute("aria-label") : null,
        pressed: [...document.querySelectorAll('.currency [aria-pressed="true"]')].map((b) => b.textContent).join(),
      };
    });
  /** What the page keeps between visits: a click on the switch must add nothing to it. */
  const kept = (page) =>
    page.evaluate(() => JSON.stringify({ local: Object.entries(localStorage).sort(), session: Object.entries(sessionStorage).sort(), cookie: document.cookie, href: location.href }));
  /** `text` shows `sign` and no other currency's sign. */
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
    for (const w of [e.year, e.month]) if (!s.prices.includes(w)) fail(`${label}: the prices should show “${w}” — they show “${s.prices.replace(/\s+/g, " ").slice(0, 400)}”`);
    onlySign(`${label}, the prices`, s.prices.replaceAll("€$£", ""), e.symbol);
    onlySign(`${label}, outside the prices`, s.rest, "$");
    if (s.group !== "Currency") fail(`${label}: no group named Currency (found ${s.group})`);
    if (s.pressed !== e.symbol) fail(`${label}: the pressed button is “${s.pressed}”, not ${e.symbol}`);
    if (s.path !== "/" || s.lang !== "en") fail(`${label}: not the English page (${s.path}, lang=${s.lang})`);
  };
  /** The parts of the page lie on top of each other until the reader scrolls to one, so a click goes
      there first, as a reader would. */
  const choose = async (page, symbol) => {
    await page.evaluate(() => {
      const top = () => document.querySelector(".act-choice").getBoundingClientRect().top;
      window.scrollTo({ top: scrollY + top(), behavior: "instant" });
    });
    await page.locator(".currency").getByRole("button", { name: symbol, exact: true }).click();
  };

  /* Every case is a reader of its own, in a context of its own, so four run side by side. */
  const jobs = [];

  /* Every reader of `/` opens on dollars, whatever the browser says, and reads the same words. */
  const read = new Map();
  for (const [language, lang] of READERS) jobs.push(async () => {
    const { context, page } = await reader(language, { lang });
    await open(page);
    const s = await shown(page);
    holds(language, s, "USD");
    read.set(language, s.words);
    await context.close();
  });

  /* A currency kept by an earlier version of the page is not read. */
  jobs.push(async () => {
    const { context, page } = await reader("en-GB", { stored: "GBP" });
    await open(page);
    holds("en-GB with £ kept from an earlier visit", await shown(page), "USD");
    await context.close();
  });

  /* A click moves the prices alone and keeps nothing; a reload and a language chosen again start over. */
  jobs.push(async () => {
    const { context, page } = await reader("en-US");
    await open(page);
    const before = await kept(page);
    // The page counts while it scrolls: read it where the switch is, before and after the click.
    await choose(page, "$");
    const words = (await shown(page)).rest;
    await choose(page, "£");
    const pounds = await shown(page);
    holds("after choosing £", pounds, "GBP");
    if (pounds.rest !== words) fail("choosing £ changed a word outside the prices");
    const after = await kept(page);
    if (after !== before) fail(`choosing £ kept something: ${before} became ${after} — the choice lasts this visit only`);
    await choose(page, "€");
    holds("after choosing €", await shown(page), "EUR");
    await page.reload({ waitUntil: "load" });
    await settle(page);
    holds("€ chosen, after a reload", await shown(page), "USD");
    await choose(page, "£");
    for (const [to, lang] of [["/nl/", "nl"], ["/", "en"]]) {
      await Promise.all([page.waitForURL(`${ORIGIN}${to}`), page.locator(`a[hreflang="${lang}"]:visible`).first().click()]);
      await settle(page);
    }
    holds("£ chosen, then Dutch and English again in the switcher", await shown(page), "USD");
    await page.locator(".currency").getByRole("button", { name: "$", exact: true }).focus();
    await page.keyboard.press("Tab");
    await page.keyboard.press("Enter");
    holds("Tab and Enter from $", await shown(page), "GBP");
    await context.close();
  });

  /* Dutch and German are in euros, whoever opens them, written their own way (#2074), with no switch. */
  for (const [locale, own] of Object.entries(OWN)) jobs.push(async () => {
    const { context, page } = await reader("en-US", { stored: "USD" });
    await open(page, `/${locale}/`);
    const s = await shown(page);
    if (s.path !== `/${locale}/`) fail(`/${locale}/: opened ${s.path} instead`);
    if (s.group !== null) fail(`/${locale}/: carries a currency switch; the owner kept Dutch and German unchanged`);
    for (const w of own) if (!s.prices.includes(w)) fail(`/${locale}/: the prices do not show “${w}” — “${s.prices.replace(/\s+/g, " ").slice(0, 400)}”`);
    onlySign(`/${locale}/ opened by en-US`, s.words, "€");
    await context.close();
  });

  /* Nothing moves when the currency changes. */
  for (const width of [1440, 1024, 768, 390]) jobs.push(async () => {
    const { context, page } = await reader("en", { width });
    await open(page);
    const boxes = {};
    for (const [currency, e] of Object.entries(EXPECT)) {
      await choose(page, e.symbol);
      boxes[currency] = await page.evaluate(() => JSON.stringify([...document.querySelectorAll(".act-choice, .choice-foot > *, .currency, .act-choice ~ section")]
        .map((el) => [el.offsetTop, el.offsetHeight])));
    }
    for (const currency of ["EUR", "GBP"])
      if (boxes[currency] !== boxes.USD) fail(`${width}px: something moves between $ and ${EXPECT[currency].symbol} — ${boxes.USD} against ${boxes[currency]}`);
    await context.close();
  });

  /* NOTHING RUNS PAST THE EDGE (#2129, the designer's A8), from a phone to a wide screen; a foldable
     opened flat and held sideways is about 890 to 950 wide and 580 to 630 tall. And the body is the
     page's own colour: WebKit paints the area behind its toolbars and the overscroll with it. */
  for (const path of PAGES)
    for (const [width, height] of [[360, 740], [390, 844], [768, 1024], [820, 600], [890, 626], [951, 620], [1024, 768], [1440, 900], [1920, 1080]]) jobs.push(async () => {
      const { context, page } = await reader("en-US", { width, height });
      await open(page, path);
      const m = await page.evaluate(() => {
        const bg = (el) => getComputedStyle(el).backgroundColor;
        /* The page clips what runs past its edge instead of moving sideways, so its width alone proves
           nothing: every piece of text outside the mobile's own labels stands inside the window. */
        const cut = [...document.querySelectorAll("header *, main *, footer *")].filter((el) => {
          if (el.closest(".hung, svg, canvas") || ![...el.childNodes].some((n) => n.nodeType === 3 && n.data.trim())) return false;
          const r = el.getBoundingClientRect();
          return r.width > 1 && (r.left < -1 || r.right > innerWidth + 1);
        }).map((el) => `“${el.textContent.trim().slice(0, 50)}”`);
        return { cut, wide: document.documentElement.scrollWidth, html: bg(document.documentElement), body: bg(document.body) };
      });
      const at = `${path} at ${width}×${height}`;
      if (m.wide > width) fail(`${at}: the page is ${m.wide}px wide and moves sideways`);
      if (m.cut.length) fail(`${at}: cut off at the edge — ${m.cut.slice(0, 3).join(", ")}`);
      if (m.body !== m.html && m.html !== "rgba(0, 0, 0, 0)") fail(`${at}: the body's background (${m.body}) is not the page's (${m.html})`);
      await context.close();
    });

  /* THE DISCS KEEP CLEAR OF THE WORDS. The window is low for its width on a phone whose browser shows
     its bars and on a foldable, closed (387 by 587) and open (669 by 819). Without motion every scene
     stands still at once, so the discs are read from what the canvas draws. */
  for (const path of PAGES)
    for (const [width, height] of [[387, 587], [669, 819], [375, 553], [390, 664], [390, 844]]) jobs.push(async () => {
      const { context, page } = await reader("en-US", { width, height, motion: "reduce" });
      await context.addInitScript(() => {
        window.discs = [];
        const { clearRect, ellipse } = CanvasRenderingContext2D.prototype;
        CanvasRenderingContext2D.prototype.clearRect = function (...a) { if (this.canvas.matches(".stage-mobile")) window.discs = []; return clearRect.apply(this, a); };
        CanvasRenderingContext2D.prototype.ellipse = function (...a) { if (this.canvas.matches(".stage-mobile")) window.discs.push([a[0], a[1], Math.max(a[2], a[3])]); return ellipse.apply(this, a); };
      });
      await open(page, path);
      const scenes = await page.evaluate(() => [...document.querySelectorAll("[data-scene]")].filter((el) => el.querySelector("[data-pin]")).map((el) => el.dataset.scene));
      if (scenes.length < 10) fail(`${path} at ${width}×${height}: found ${scenes.length} parts`);
      let drawn = 0;
      for (const scene of scenes) {
        const wrong = await page.evaluate(async (name) => {
          const part = document.querySelector(`[data-scene="${name}"]`);
          window.scrollTo({ top: scrollY + part.getBoundingClientRect().top + Math.max(0, part.offsetHeight - innerHeight) * 0.5, behavior: "instant" });
          await new Promise((done) => setTimeout(done, 250));
          const out = [];
          const bar = document.querySelector(".bar").getBoundingClientRect().bottom;
          const words = document.createTreeWalker(part.querySelector("[data-pin]"), NodeFilter.SHOW_TEXT);
          while (words.nextNode()) {
            const { data, parentElement: el } = words.currentNode;
            if (!data.trim() || el.closest(".hung, .hidden-words, .number-plain, [popover]") || getComputedStyle(el).opacity === "0") continue;
            const range = document.createRange();
            range.selectNodeContents(words.currentNode);
            const box = el.closest(".install")?.getBoundingClientRect();
            const button = el.closest(".install")?.querySelector("svg").getBoundingClientRect();
            for (const r of range.getClientRects()) {
              if (r.width < 2) continue;
              const [top, bottom] = [r.top + r.height * 0.14, r.bottom - r.height * 0.14];
              const said = `“${data.trim().slice(0, 40)}”`;
              if (top < bar || bottom > innerHeight) out.push(`${said} is off the screen`);
              if (box && (r.right > box.right || r.right > button.left + 1)) out.push(`${said} runs out of its box`);
              for (const [x, y, size] of window.discs)
                if (size > 5 && Math.hypot(Math.max(r.left - x, 0, x - r.right), Math.max(top - y, 0, y - bottom)) < size - 1) out.push(`a disc hangs over ${said}`);
            }
          }
          return { out: [...new Set(out)], discs: window.discs.length };
        }, scene);
        drawn += wrong.discs;
        for (const w of wrong.out) fail(`${path} at ${width}×${height}, ${scene}: ${w}`);
      }
      if (drawn < 10) fail(`${path} at ${width}×${height}: the canvas drew ${drawn} discs, so this measured nothing`);
      await context.close();
    });

  /* A phone on its side has no room for the mobile, and turning it upright brings it back. */
  jobs.push(async () => {
    const { context, page } = await reader("en-US", { width: 844, height: 340 });
    await open(page);
    const staged = (on) => page.waitForFunction((want) => document.documentElement.classList.contains("staged") === want, on, { timeout: 5000 }).then(() => true, () => false);
    if (!(await staged(false))) fail("844×340: the mobile hangs where there is no room for it");
    await page.setViewportSize({ width: 390, height: 844 });
    if (!(await staged(true))) fail("390×844 after 844×340: the mobile did not come back");
    await context.close();
  });

  const queue = jobs.values();
  await Promise.all(Array.from({ length: 4 }, async () => { for (const job of queue) await job(); }));

  const reference = read.get("en");
  for (const [language, words] of read)
    if (words !== reference) {
      const a = reference.split("\n"), b = words.split("\n");
      const i = a.findIndex((line, k) => line !== b[k]);
      fail(`${language}: the English text differs from en's — first at “${b[i]}” against “${a[i]}”`);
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
console.log("[landing-currency] / opens on $ for every browser language and whatever an earlier visit kept; the switch moves the prices and nothing else, keeps nothing, and nothing on the page moves with it; /nl/ and /de/ are in € for an en-US browser; no request leaves the origin; no page is wider than its window from 360 to 1920; on low phones and a foldable no disc hangs over the words.");
console.log("  NOT COVERED: the checkout's route (#1802), what the pictures show, how the page looks, and what a server serves.");
