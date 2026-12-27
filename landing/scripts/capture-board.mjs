/**
 * Capture the board under the landing's hero from a live demo (#1857): one image per page. The
 * English page shows the dollar board, `board-en-usd.webp`, whatever its switch at the prices shows
 * (the switch changes the prices only, #1877); the Dutch and German pages one each, in euros.
 *
 *     npm run board:capture -- --demo https://demo.meetbalance.app --household us --currency USD
 *     npm run board:capture -- --demo https://demo.meetbalance.app --household nl --currency EUR --locale nl
 *
 * WHAT IT WRITES, in landing/public/screenshots/ (or `--out`): `board-en-<currency>.webp` for the
 * English page, of which the page shows the USD one (`boardImage` in src/prices.ts), and
 * `board-nl.webp` / `board-de.webp`, which are always in euros (`boardFile`).
 *
 * WHAT IT SHOOTS: the demo's dashboard in Zen, 1440 CSS px wide at a device scale of 2, of one
 * whole month (`--month`, by default the last whole one: `?month=` on the address), in the page's
 * language. The crop is the five cards the board opens with — net worth beside safe to spend, the
 * stat row, money flow beside spending pulse — found as the first row of two cards side by side and
 * the two rows under it (`boardClip`); the notices above them are about the demo's own box, not
 * about anyone's money. The crop must come to 1248 CSS px wide, the board's width in the app at
 * 1440 and the column's width on the landing (the comment above the board <img> in src/App.tsx);
 * anything else stops the capture. Every background around the cards is taken out, so the image
 * holds the cards alone on a transparent ground and the landing's linen shows through.
 *
 * THE BOARD MUST BE IN THE CURRENCY ASKED FOR. A household holds its accounts in its own currency,
 * but the board's totals are in the installation's base currency — EUR until #1851 — so the
 * American household's board still reads in euros. The capture refuses a board whose amounts carry
 * another sign (`foreignSigns`) rather than writing a dollar image that shows euros; until then the
 * page borrows the euro board (`BOARD_STAND_IN` in src/prices.ts).
 *
 * Tooling: the frontend's Playwright, by relative path, as gen-og-image.mjs and the prerender use
 * it; Chromium itself encodes the WebP (a canvas), so no image library is needed.
 * `backend/tests/test_landing_board_capture.py` holds the crop, the file names and the sign check.
 */
import { existsSync, writeFileSync } from "node:fs";
import { dirname, resolve } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";
import { parseArgs } from "node:util";

const scriptDir = dirname(fileURLToPath(import.meta.url));
const landingRoot = resolve(scriptDir, "..");
const PLAYWRIGHT_CANDIDATES = [
  resolve(landingRoot, "../frontend/node_modules/playwright/index.mjs"),
  resolve(landingRoot, "../frontend/.next/standalone/node_modules/playwright/index.mjs"),
];

/** The board's width in the app at 1440, and the column's on the landing: CSS px. */
export const BOARD_WIDTH = 1248;
/** The window the app lays the board out in, and the scale the image is taken at. */
const VIEWPORT = { width: 1440, height: 1600 };
const SCALE = 2;
const SIGNS = { EUR: "€", USD: "$", GBP: "£" };
/** The browser language each page's board is captured in; the app reads `balance.locale` first. */
const LANGUAGE = { en: "en-US", nl: "nl-NL", de: "de-DE" };

/** The file a board is written to, as the landing asks for it (src/prices.ts, `boardImage`). */
export function boardFile(locale, currency) {
  if (!(currency in SIGNS)) throw new Error(`no currency ${currency}; the landing shows ${Object.keys(SIGNS).join(", ")}`);
  if (locale === "en") return `board-en-${currency.toLowerCase()}.webp`;
  if (locale !== "nl" && locale !== "de") throw new Error(`no landing page in ${locale}; the pages are en, nl and de`);
  if (currency !== "EUR") throw new Error(`the ${locale} page's board is in euros; there is no ${currency} board for it`);
  return `board-${locale}.webp`;
}

/** The whole month before `today`'s, as the dashboard's `?month=` reads it. */
export function lastWholeMonth(today) {
  const d = new Date(today.getFullYear(), today.getMonth() - 1, 1);
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}`;
}

/** The demo's dashboard for one household and month. */
export function boardUrl(demo, household, month) {
  if (!/^\d{4}-\d{2}$/.test(month)) throw new Error(`--month ${month} is not YYYY-MM`);
  const url = new URL(demo);
  url.searchParams.set("household", household);
  url.searchParams.set("month", month);
  return url.href;
}

/**
 * The rectangle to shoot, in CSS px of the page, from the page's top-level cards in document order.
 * The board opens with the first row of two cards side by side, and holds that row and the two
 * under it: two cards, one, two. Cards whose tops lie within a pixel of each other are one row.
 * Returns the clip and the indexes of the cards in it; throws when the board is not there or is
 * not `width` wide.
 */
export function boardClip(cards, width = BOARD_WIDTH) {
  const rows = [];
  cards.forEach((card, index) => {
    const row = rows.find((r) => Math.abs(r.top - card.y) <= 1);
    if (row) row.cards.push(index);
    else rows.push({ top: card.y, cards: [index] });
  });
  rows.sort((a, b) => a.top - b.top);
  const first = rows.findIndex((r) => r.cards.length === 2);
  const board = first < 0 ? [] : rows.slice(first, first + 3);
  const shape = board.map((r) => r.cards.length).join("-");
  if (shape !== "2-1-2")
    throw new Error(`no board of two cards, one, two on the page (rows of ${rows.map((r) => r.cards.length).join("-") || "none"})`);
  const picked = board.flatMap((r) => r.cards);
  const left = Math.min(...picked.map((i) => cards[i].x));
  const top = Math.min(...picked.map((i) => cards[i].y));
  const right = Math.max(...picked.map((i) => cards[i].x + cards[i].width));
  const bottom = Math.max(...picked.map((i) => cards[i].y + cards[i].height));
  if (Math.abs(right - left - width) > 1)
    throw new Error(`the board is ${Math.round((right - left) * 10) / 10} CSS px wide, not ${width}: the landing shows it at ${width}`);
  const x = Math.round(left);
  const y = Math.floor(top);
  return { clip: { x, y, width, height: Math.ceil(bottom) - y }, cards: picked };
}

/** How an amount in each currency may be written on the board, sign or code. */
const WRITTEN = { EUR: ["€", "EUR"], USD: ["$", "US$", "USD"], GBP: ["£", "GBP"] };

/** The currency signs and codes in `text` that are not `currency`'s: a board that shows them is not
    that currency's board. */
export function foreignSigns(text, currency) {
  const found = new Set(text.match(/US\$|[€$£]|\b(?:EUR|USD|GBP)\b/g) ?? []);
  return [...found].filter((s) => !WRITTEN[currency].includes(s));
}

/** True for the bytes of a WebP file: a canvas that cannot encode one hands back a PNG instead. */
export function isWebp(bytes) {
  return bytes.length > 12 && bytes.toString("ascii", 0, 4) === "RIFF" && bytes.toString("ascii", 8, 12) === "WEBP";
}

async function main() {
  const { values } = parseArgs({
    options: {
      demo: { type: "string" },
      household: { type: "string" },
      currency: { type: "string" },
      locale: { type: "string", default: "en" },
      month: { type: "string" },
      out: { type: "string" },
    },
  });
  if (!values.demo || !values.household || !values.currency) {
    console.error("usage: node scripts/capture-board.mjs --demo <url> --household <nl|us> --currency <EUR|USD|GBP> [--locale en|nl|de] [--month YYYY-MM] [--out <file>]");
    process.exit(2);
  }
  const { demo, household, currency, locale } = values;
  const out = values.out ?? resolve(landingRoot, "public/screenshots", boardFile(locale, currency));
  const url = boardUrl(demo, household, values.month ?? lastWholeMonth(new Date()));

  const playwright = PLAYWRIGHT_CANDIDATES.find((p) => existsSync(p));
  if (!playwright) throw new Error("Playwright is not installed (frontend/node_modules)");
  const { chromium } = await import(pathToFileURL(playwright).href);
  const browser = await chromium.launch();
  try {
    const context = await browser.newContext({
      viewport: VIEWPORT, deviceScaleFactor: SCALE, locale: LANGUAGE[locale], reducedMotion: "reduce",
    });
    // The page's language, and Zen (the app's default; set so an earlier choice cannot undo it).
    await context.addInitScript((lang) => {
      try {
        localStorage.setItem("balance.locale", lang);
        localStorage.setItem("balance.dashboard.rest", "1");
      } catch { /* storage blocked: the browser language and the default decide */ }
    }, locale);
    const page = await context.newPage();
    console.log(`Opening ${url} …`);
    await page.goto(url, { waitUntil: "load", timeout: 60000 });
    // The demo asks for a sign-in first; its account is the one the sign-in card prints for every
    // visitor (demo / balance), so it is no secret. Without it the capture found the sign-in card
    // as the only card and stopped (1 October 2026).
    // The sign-in form is drawn by the client after load, so wait for it or for the board.
    await page.waitForFunction(() => document.querySelector('input[type="password"]') || document.querySelectorAll(".card").length > 1, null, { timeout: 60000 });
    if (await page.locator('input[type="password"]').count()) {
      await page.locator('input:not([type="password"])').first().fill("demo");
      await page.locator('input[type="password"]').first().fill("balance");
      await page.locator('button[type="submit"]').first().click();
      await page.waitForFunction(() => !document.querySelector('input[type="password"]'), null, { timeout: 60000 });
      await page.goto(url, { waitUntil: "load", timeout: 60000 });
    }
    await page.waitForLoadState("networkidle", { timeout: 20000 }).catch(() => { /* a board that polls: the cards below decide */ });
    await page.waitForSelector(".card", { timeout: 30000 });
    await page.evaluate(() => document.fonts.ready);
    await page.evaluate(() => document.getAnimations().forEach((a) => a.finish()));

    /* The top-level cards, where the page lays them out, and the board among them. */
    const cards = await page.evaluate(() =>
      [...document.querySelectorAll(".card")]
        .filter((el) => !el.parentElement?.closest(".card"))
        .map((el) => {
          const r = el.getBoundingClientRect();
          return { x: r.left + scrollX, y: r.top + scrollY, width: r.width, height: r.height };
        }),
    );
    const { clip, cards: picked } = boardClip(cards);
    const text = await page.evaluate((picked) => {
      const all = [...document.querySelectorAll(".card")].filter((el) => !el.parentElement?.closest(".card"));
      return picked.map((i) => all[i].innerText).join("\n");
    }, picked);
    const foreign = foreignSigns(text, currency);
    if (foreign.length)
      throw new Error(`the board shows ${foreign.join(", ")}, not only ${SIGNS[currency]}: household ${household} does not give a ${currency} board (its totals are in the base currency, #1851)`);

    /* The cards alone: every ancestor loses its ground, everything else on the page goes. */
    await page.evaluate((picked) => {
      const all = [...document.querySelectorAll(".card")].filter((el) => !el.parentElement?.closest(".card"));
      const keep = picked.map((i) => all[i]);
      for (const card of keep) for (let el = card.parentElement; el; el = el.parentElement) el.setAttribute("data-board-path", "");
      for (const el of document.body.querySelectorAll("*"))
        if (!el.hasAttribute("data-board-path") && !keep.some((card) => card === el || card.contains(el))) el.setAttribute("data-board-hide", "");
      const style = document.createElement("style");
      style.textContent = `
        [data-board-path] { background: transparent !important; box-shadow: none !important; backdrop-filter: none !important; }
        [data-board-path]::before, [data-board-path]::after { display: none !important; }
        [data-board-hide] { opacity: 0 !important; }`;
      document.head.appendChild(style);
    }, picked);

    const png = await page.screenshot({ clip, omitBackground: true, animations: "disabled" });
    const encoded = await page.evaluate(async (b64) => {
      const img = new Image();
      img.src = `data:image/png;base64,${b64}`;
      await img.decode();
      const canvas = document.createElement("canvas");
      canvas.width = img.naturalWidth;
      canvas.height = img.naturalHeight;
      canvas.getContext("2d").drawImage(img, 0, 0);
      return { width: canvas.width, height: canvas.height, data: canvas.toDataURL("image/webp", 0.9).split(",")[1] };
    }, png.toString("base64"));
    const webp = Buffer.from(encoded.data, "base64");
    if (!isWebp(webp)) throw new Error("this Chromium did not encode a WebP");
    if (encoded.width !== BOARD_WIDTH * SCALE)
      throw new Error(`the image is ${encoded.width} px wide, not ${BOARD_WIDTH * SCALE}`);
    writeFileSync(out, webp);
    console.log(`Saved ${out} (${encoded.width}x${encoded.height}, ${BOARD_WIDTH}x${encoded.height / SCALE} CSS px at ${SCALE}x)`);
  } finally {
    await browser.close();
  }
}

if (process.argv[1] && import.meta.url === pathToFileURL(resolve(process.argv[1])).href) await main();
