/* USES THE BUILT DEMO AS A VISITOR DOES, in three browsers, before it is published.
 *
 *     node scripts/static_demo/check.mjs landing/dist [chromium,firefox,webkit]
 *
 * `record.mjs` holds the demo's figures against the backend. This holds what a visitor meets: every
 * page shows itself, without an error of the app's or the browser's and without asking anything of
 * another address; the bar names the household; the tour finds its subjects; a refused save says why.
 * The folder is served as GitHub Pages serves it, so with the policy each page carries. The topics
 * of the settings are the same in every household and are opened in one; of the counterparties, whose
 * pages differ in their figures alone, one is.
 */
import { createReadStream, existsSync, readFileSync, readdirSync, statSync } from "node:fs";
import { createServer } from "node:http";
import { createRequire } from "node:module";
import { dirname, extname, join, normalize } from "node:path";
import { fileURLToPath } from "node:url";

const ROOT = join(dirname(fileURLToPath(import.meta.url)), "..", "..");
const DIST = process.argv[2] ?? join(ROOT, "landing", "dist");
const BROWSERS = (process.argv[3] ?? "chromium,firefox,webkit").split(",");
const FRONTEND = process.env.BALANCE_FRONTEND_DIR ?? join(ROOT, "frontend");
const playwright = createRequire(join(FRONTEND, "package.json"))("playwright");

const TYPES = { ".html": "text/html", ".js": "text/javascript", ".css": "text/css", ".json": "application/json", ".svg": "image/svg+xml", ".png": "image/png", ".woff2": "font/woff2", ".txt": "text/plain", ".webmanifest": "application/manifest+json" };
const server = createServer((q, a) => {
  const path = normalize(decodeURIComponent(new URL(q.url, "http://x").pathname));
  let file = join(DIST, path);
  if (existsSync(file) && statSync(file).isDirectory()) file = join(file, "index.html");
  if (!existsSync(file)) return a.writeHead(404).end();
  a.writeHead(200, { "content-type": TYPES[extname(file)] ?? "application/octet-stream" });
  createReadStream(file).pipe(a);
});
await new Promise((up) => server.listen(0, "127.0.0.1", up));
const ORIGIN = `http://127.0.0.1:${server.address().port}`;

const registry = readFileSync(join(ROOT, "frontend", "src", "components", "settings", "registry.ts"), "utf8");
const SETTINGS = [...registry.matchAll(/^    id: "([a-z-]+)"/gm)].map((m) => `/settings/${m[1]}`);
const PAGES = ["", "/budgets", "/insights", "/insights/builder", "/transactions", "/questions", "/help"];
const COUNTERPARTY = `/counterparty/${encodeURIComponent(readdirSync(join(DIST, "demo", "counterparty")).sort()[0])}`;
/* What the app says when a part of it broke: its error screens carry no role of their own. */
const { common } = JSON.parse(readFileSync(join(ROOT, "frontend", "src", "lib", "i18n", "messages", "en.json"), "utf8"));
const BROKEN = [common.loadError, common.loadErrorBody, common.actionFailed];
const HOUSEHOLDS = { us: "American", nl: "Dutch household", tight: "tight budget" };
const SCREENS = { desktop: { width: 1440, height: 900 }, phone: { width: 390, height: 844 } };
/* Three browsers share one small machine: a page may take its time there, and none takes this long. */
const SLOW = 40000;
const wrong = [];

async function inBrowser(name) {
  const browser = await playwright[name].launch();
  /** A visitor's own window, and what went wrong in it. */
  const visit = async (screen, path, { toured = true } = {}) => {
    const context = await browser.newContext({ viewport: SCREENS[screen], hasTouch: screen === "phone", locale: "en-US" });
    if (toured) await context.addInitScript(() => localStorage.setItem("balance.demo-tour", "1"));
    const page = await context.newPage();
    const found = [];
    page.on("pageerror", (e) => found.push(`an error in the page: ${e.message.slice(0, 200)}`));
    // An error the app catches in a boundary reaches the console alone, and so does a refused script.
    page.on("console", (m) => { if (m.type() === "error") found.push(`the console says: ${m.text().slice(0, 200)}`); });
    page.on("request", (r) => { if (/^http/.test(r.url()) && !r.url().startsWith(ORIGIN)) found.push(`asks ${r.url()}`); });
    await page.goto(`${ORIGIN}/demo${path}`, { waitUntil: "load" });
    await page.waitForSelector("#static-demo", { timeout: SLOW });
    return { page, found, close: () => context.close() };
  };
  const tried = async (what, run) => {
    // Once more before it counts: a slow machine is no fault of the demo's.
    let said = [];
    for (let i = 0; i < 2; i++) {
      said = await run().catch((e) => [e.message.split("\n")[0]]);
      if (!said.length) return;
      if (!i) console.log(`[static-demo] ${name}, ${what}, tried again after: ${said.join("; ")}`);
    }
    wrong.push(...said.map((s) => `${name}, ${what}: ${s}`));
  };

  const jobs = [];
  for (const screen of Object.keys(SCREENS)) {
    const pages = Object.keys(HOUSEHOLDS).flatMap((h) => PAGES.map((p) => [h, p]));
    for (const [household, path] of [...pages, ...["/settings", ...SETTINGS, COUNTERPARTY].map((p) => ["nl", p])])
      jobs.push([`${path || "/"} of ${household} on a ${screen}`, async () => {
        const { page, found, close } = await visit(screen, `${path}/?household=${household}&lang=en`);
        try {
          await page.waitForLoadState("networkidle", { timeout: 8000 }).catch(() => {});
          await page.waitForFunction(() => (document.querySelector("main")?.innerText.trim().length ?? 0) > 25, null, { timeout: SLOW }).catch(() => found.push("stays empty"));
          // The app asks a refused read once more after a second, and only then says so.
          await page.waitForTimeout(2500);
          const { bar, red } = await page.evaluate((broken) => ({
            bar: document.getElementById("static-demo").textContent,
            // What stands behind the demo's own lock is out of reach (`demo-locked.tsx`).
            red: [...document.querySelectorAll('[role="alert"], .state-error, p.text-danger, main *, body > *')].filter((e) => (e.matches('[role="alert"], .state-error, p.text-danger') || broken.some((b) => [...e.childNodes].some((n) => n.nodeType === 3 && n.data.includes(b)))) && !e.closest("[inert]") && e.getClientRects().length && e.textContent.trim()).map((e) => `shows “${e.textContent.trim().slice(0, 90)}”`),
          }), BROKEN);
          if (!bar.includes(HOUSEHOLDS[household])) found.push(`the bar does not name the household: “${bar}”`);
          // The phone's shell knows its screens by their address, and draws the computer's under any other.
          if (path && page.url().split(/[?#]/)[0].endsWith("/")) found.push("keeps GitHub's slash behind the address, so a phone gets the computer's screen");
          return [...new Set([...found, ...red])];
        } finally { await close(); }
      }]);

    for (const lang of ["en", "nl", "de"])
      jobs.push([`the tour in ${lang} on a ${screen}`, async () => {
        const { page, found, close } = await visit(screen, `/?lang=${lang}&household=nl`, { toured: false });
        try {
          const card = page.locator("#static-demo-guide");
          await card.waitFor({ timeout: SLOW });
          for (let step = 1; step <= 4; step++) {
            await page.waitForTimeout(300);
            if (!(await card.innerText()).includes(`${step} / 4`)) found.push(`step ${step} does not come`);
            if (!(await page.locator("#static-demo-ring").isVisible())) found.push(`step ${step} finds no subject`);
            await card.locator("button").last().click();
          }
          if (await card.count()) found.push("does not end");
          return found;
        } finally { await close(); }
      }]);

    jobs.push([`another household and a refused save on a ${screen}`, async () => {
      const { page, found, close } = await visit(screen, "/?household=nl&lang=nl");
      try {
        await page.click("#static-demo-household");
        await page.waitForFunction(() => /krap/.test(document.querySelector("#static-demo strong")?.textContent ?? ""), null, { timeout: 15000 });
        const status = await page.evaluate(async () => (await fetch("/api/v1/transactions/none", { method: "PATCH", body: '{"notes":"x"}' })).status);
        if (status !== 403) found.push(`a save it cannot keep answers ${status}`);
        if (!(await page.locator("#static-demo-says").isVisible())) found.push("a refused save says nothing");
        return found;
      } finally { await close(); }
    }]);
  }
  const count = jobs.length;
  await Promise.all(Array.from({ length: 6 }, async () => { for (let j; (j = jobs.shift()); ) await tried(...j); }));
  await browser.close();
  console.log(`[static-demo] ${name}: ${count} visits`);
}

await Promise.all(BROWSERS.map(inBrowser));
server.close();
if (wrong.length) {
  console.error(`[static-demo] FAIL — ${wrong.length} finding(s):\n${wrong.map((w) => `  - ${w}`).join("\n")}`);
  process.exit(1);
}
console.log("[static-demo] every page, the tour, the households and a refused save, on a desktop and a phone width");
