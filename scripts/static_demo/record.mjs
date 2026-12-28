/* RECORDS THE STATIC DEMO: the app's pages as files, and what the backend answers about the three
 * invented households. `build.sh` starts the servers and calls this.
 *
 *     node scripts/static_demo/record.mjs --app http://127.0.0.1:13010 --us http://… --nl http://… --tight http://… --out landing/dist/demo
 *
 * The API is recorded by using the app: a browser opens every page, takes every period of the
 * picker, steps back through the months, and each answer is kept under its own address. What the
 * app asks changes with the app, and this follows without a list to keep.
 *
 * Then the stand-in is held against the backend itself: a sample of filters is asked of both, and
 * one answer that differs fails the build.
 */
import { readFileSync, mkdirSync, writeFileSync, cpSync } from "node:fs";
import { createRequire } from "node:module";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import vm from "node:vm";

const HERE = dirname(fileURLToPath(import.meta.url));
const ROOT = join(HERE, "..", "..");
const arg = (name) => process.argv[process.argv.indexOf(`--${name}`) + 1];
const OUT = arg("out");
const APP = `${arg("app")}/demo`;
const BACKENDS = { us: arg("us"), nl: arg("nl"), tight: arg("tight") };
const HOUSEHOLDS = Object.keys(BACKENDS);
const FRONTEND = process.env.BALANCE_FRONTEND_DIR ?? join(ROOT, "frontend");
const { chromium } = createRequire(join(FRONTEND, "package.json"))("playwright");
const API = "/api/v1";
const MONTHS_BACK = 12;
const fail = (why) => { console.error(`[static-demo] FAIL — ${why}`); process.exit(1); };

const SETTINGS = [...readFileSync(join(ROOT, "frontend", "src", "components", "settings", "registry.ts"), "utf8").matchAll(/^    id: "([a-z-]+)"/gm)].map((m) => `/settings/${m[1]}`);
if (SETTINGS.length < 10) fail("the settings topics were not found in registry.ts");
const write = (path, text) => { mkdirSync(dirname(join(OUT, path)), { recursive: true }); writeFileSync(join(OUT, path), text); };

async function signIn(base) {
  const r = await fetch(`${base}${API}/auth/demo-login`, { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify({ username: "demo", password: "balance" }) });
  if (!r.ok) fail(`the demo sign-in answered ${r.status}`);
  const cookie = r.headers.getSetCookie().map((c) => c.split(";")[0]).join("; ");
  const { csrf_token: csrf } = await r.json();
  return async (path, body) => {
    const a = await fetch(base + API + path, body ? { method: "POST", body, headers: { cookie, "content-type": "application/json", "x-csrf-token": csrf } } : { headers: { cookie } }); return { status: a.status, body: a.status === 200 ? await a.json() : null };
  };
}

/* ── The answers ───────────────────────────────────────────────────────────────────────────── */
async function record(browser, household) {
  const base = BACKENDS[household];
  const ask = await signIn(base);
  // The round of questions is under way, so there is one to answer.
  if (!(await ask("/questions/round", "{}")).body?.round?.ids?.length) fail(`${household}: the demo has no round of questions`);
  const now = {}, more = {};
  let into = now;
  const context = await browser.newContext({ viewport: { width: 1440, height: 1000 }, locale: "en-US", timezoneId: timezone });
  const phone = await browser.newContext({ viewport: { width: 390, height: 844 }, locale: "en-US", timezoneId: timezone, hasTouch: true, isMobile: true });
  for (const screen of [context, phone]) await screen.route((u) => u.pathname.startsWith("/api/"), async (route) => {
    const q = route.request();
    const u = new URL(q.url());
    const key = u.pathname.slice(API.length) + u.search;
    if (key === "/reports/preview") {
      const { status, body } = await ask(key, q.postData());
      if (status === 200) more[`${key} ${JSON.stringify({ ...JSON.parse(q.postData()), locale: undefined })}`] = body;
      return route.fulfill({ status, json: body ?? {} });
    }
    if (q.method() !== "GET") {
      const read = key === "/questions/round" ? await ask("/questions") : { status: 200, body: { items: {} } };
      return route.fulfill({ status: 200, json: read.body });
    }
    const { status, body } = await ask(key);
    if (status === 200 && !(key in now) && !/^\/(transactions(\/summary|\/suggest)?(\?|$)|preferences$|transactions\/[^/]+\/attachments)/.test(key)) into[key] = body;
    return status === 200 ? route.fulfill({ status, json: body }) : route.fulfill({ status, json: { detail: "Not found" } });
  });
  const pages = Array.from({ length: 6 }, () => context.newPage());
  const [board, reports, rest, ...others] = await Promise.all(pages);
  /* NOTHING UNDER WAY FOR A WHILE, counted here: Playwright's "networkidle" is met once per page and
     then for good, so after a click it waited for nothing, and a slow machine left answers out. */
  const traffic = new Map();
  for (const screen of [context, phone]) {
    const seen = (by) => (q) => {
      const page = q.serviceWorker?.() ? null : q.frame().page();
      if (page) traffic.set(page, { open: Math.max(0, (traffic.get(page)?.open ?? 0) + by), at: Date.now() });
    };
    screen.on("request", seen(1));
    for (const end of ["requestfinished", "requestfailed"]) screen.on(end, seen(-1));
  }
  const settle = async (p) => {
    const until = Date.now() + 20000;
    await p.waitForTimeout(150);
    for (let t; (t = traffic.get(p)) && (t.open > 0 || Date.now() - t.at < 700) && Date.now() < until; ) await p.waitForTimeout(100);
  };
  const open = async (p, path) => {
    traffic.delete(p);
    await p.goto(APP + path);
    await p.waitForFunction(() => (document.querySelector("main")?.innerText.trim().length ?? 0) > 25, null, { timeout: 20000 }).catch(() => fail(`${household}: ${path || "/"} stays empty`));
    await settle(p);
  };

  await open(board, "");
  await Promise.all([
    (async () => { await open(reports, "/budgets"); await open(reports, "/insights"); })(),
    (async () => { await open(rest, "/questions"); await open(rest, "/transactions"); await open(rest, "/help"); })(),
  ]);
  into = more;
  const hand = await phone.newPage();
  const picker = () => board.locator("header, main").getByRole("button", { name: /\d{4}|\d+ (days|months)|all time|this (week|year)/i }).first();
  await Promise.all([
    (async () => {
      for (const quick of ["This week", "Previous month", "This year", "3M", "12M", "3Y", "5Y", "All time", "Current month"]) {
        await picker().click();
        await board.getByRole("button", { name: quick, exact: true }).first().click();
        await settle(board);
      }
    })(),
    (async () => {
      await open(reports, "/budgets");
      for (let i = 0; i < MONTHS_BACK; i++) { await reports.getByRole("button", { name: /previous/i }).first().click(); await settle(reports); }
    })(),
    (async () => { await open(rest, "/insights/builder"); })(),
    (async () => {
      for (const path of ["", "/transactions", "/budgets", "/settings"]) await open(hand, path);
      await open(hand, "/insights");
      const tabs = hand.getByRole("tab");
      for (let i = 0; i < (await tabs.count()); i++) { await tabs.nth(i).click(); await settle(hand); }
    })(),
    ...others.map(async (p, i) => { for (const path of SETTINGS.filter((_, n) => n % others.length === i)) await open(p, path); }),
  ]);
  await Promise.all([context.close(), phone.close()]);

  /* The rows, and the sets the backend makes of them. */
  const LIST = "/transactions?exclude_internal=false&page_size=1000";
  const all = async (extra = "") => {
    const first = (await ask(`${LIST}${extra}&page=1`)).body;
    const others = await Promise.all(Array.from({ length: Math.max(0, first.pages - 1) }, (_, i) => ask(`${LIST}${extra}&page=${i + 2}`)));
    return [...first.items, ...others.flatMap((o) => o.body.items)];
  };
  const items = await all();
  const at = new Map(items.map((r, i) => [r.id, i]));
  const names = [...new Set(items.map((r) => r.counterparty_name).filter(Boolean))];
  const filters = [
    ...["exclude_excluded_categories", "kpi_scope", "budget_scope", "only_subscriptions", "only_fixed_costs"].map((f) => [`${f}=true`, `&${f}=true`]),
    ...["debit", "credit"].map((d) => [`direction=${d}`, `&direction=${d}`]),
    ...["income", "spending", "transfers"].map((k) => [`kind=${k}`, `&kind=${k}`]),
    ...(await ask("/categories")).body.map((c) => [`category_id=${c.id}`, `&category_id=${encodeURIComponent(c.id)}`]),
    ...(await ask("/accounts")).body.map((a) => [`account_id=${a.id}`, `&account_id=${encodeURIComponent(a.id)}`]),
    ...names.map((n) => [`counterparty=${n.toLowerCase()}`, `&counterparty=${encodeURIComponent(n)}`]),
  ];
  const sets = {};
  for (let i = 0; i < filters.length; i += 8)
    await Promise.all(filters.slice(i, i + 8).map(async ([key, query]) => { sets[key] = (await all(query)).map((r) => at.get(r.id)); }));
  const own = [];
  const inside = (await ask("/transactions?page_size=1000&page=1")).body;
  for (let p = 1; p <= inside.pages; p++) own.push(...(p === 1 ? inside : (await ask(`/transactions?page_size=1000&page=${p}`)).body).items.map((r) => at.get(r.id)));
  sets["exclude_internal=true"] = own;

  /* Each counterparty's own page. */
  for (let i = 0; i < names.length; i += 8)
    await Promise.all(names.slice(i, i + 8).map(async (n) => { const key = `/counterparties/${encodeURIComponent(n)}`; const { status, body } = await ask(key); if (status === 200) more[key] = body; }));

  const currency = (await ask("/transactions/summary?exclude_internal=false")).body.base_currency;
  /* A row is a list of values under one list of names: a third of the size. */
  const fields = Object.keys(items[0]);
  /* A search reads the names of the row's account and category too. */
  const called = async (path) => Object.fromEntries((await ask(path)).body.map((x) => [x.id, x.name]));
  const [accounts, categories] = await Promise.all([called("/accounts"), called("/categories")]);
  const rows = { currency, accounts, categories, fields, values: items.map((r) => fields.map((f) => r[f])), sets };
  for (const [name, body] of Object.entries({ now, more, rows })) write(`answers/${household}/${name}.json`, JSON.stringify(body));
  console.log(`[static-demo] ${household}: ${Object.keys(now).length} answers for the first look, ${Object.keys(more).length} more, ${items.length} rows, ${filters.length} sets`);
  return { ask, names, items };
}

/* ── The pages ─────────────────────────────────────────────────────────────────────────────── */
const PAGES = ["", "/budgets", "/insights", "/insights/builder", "/transactions", "/questions", "/help", "/settings"];
/* What the router asks of the server behind a link, and the file that keeps the answer: the shape of
   the route, its title, and the page itself. */
const ROUTER = {
  "tree.txt": { rsc: "1", "next-router-prefetch": "1", "next-router-segment-prefetch": "/_tree" },
  "head.txt": { rsc: "1", "next-router-prefetch": "1", "next-router-state-tree": encodeURIComponent(JSON.stringify(["", {}, null, "metadata-only"])) },
  "page.txt": { rsc: "1" },
};
async function pages(names) {
  const list = [...PAGES, ...SETTINGS, ...names.filter((n) => !/[/\\]/.test(n)).map((n) => `/counterparty/${encodeURIComponent(n)}`)];
  const ours = (s) => s.replace(/(["'(])\/(favicon|manifest|apple-touch|android-chrome)/g, "$1/demo/$2").replace(/(\\")\/(favicon|manifest|apple-touch|android-chrome)/g, "$1/demo/$2");
  for (let i = 0; i < list.length; i += 6)
    await Promise.all(list.slice(i, i + 6).map(async (path) => {
      const get = async (headers) => {
        const r = await fetch(APP + path, { headers });
        if (!r.ok) fail(`${path || "/"} answered ${r.status}`);
        // A page comes with a nonce for its scripts; a prefetch without. No nonce is kept.
        const nonce = r.headers.get("content-security-policy")?.match(/'nonce-([^']+)'/)?.[1];
        const text = await r.text();
        return ours(nonce ? text.replaceAll(` nonce="${nonce}"`, "").replaceAll(nonce, "") : text);
      };
      const [html, ...flights] = await Promise.all([{}, ...Object.values(ROUTER)].map(get));
      let page = html;
      if (!/<meta charSet="utf-8"\/>/i.test(page)) fail(`${path || "/"} has no charset to put the stand-in behind`);
      page = page.replace(/<meta charSet="utf-8"\/>/i, (m) => `${m}<script src="/demo/stand-in.js"></script>`);
      const dir = decodeURIComponent(path).slice(1);
      write(join(dir, "index.html"), page);
      Object.keys(ROUTER).forEach((name, i) => write(join(dir, name), flights[i]));
    }));
  console.log(`[static-demo] ${list.length} pages`);
}

/* ── The stand-in, held against the backend ────────────────────────────────────────────────── */
async function compare(household, day, { ask, names }) {
  const window = { fetch: async (u) => new Response(readFileSync(join(OUT, u.replace("/demo/", "")))) };
  const box = vm.createContext({ window, document: { readyState: "loading", documentElement: { dataset: {} } }, addEventListener() {}, setTimeout, clearTimeout, location: { search: `?household=${household}`, pathname: "/demo/", hash: "", href: "http://x/demo/", origin: "http://x" }, history: { replaceState() {} }, localStorage: { getItem: () => null, setItem() {} }, navigator: { language: "en" }, Navigator: class {}, MutationObserver: class {}, URL, URLSearchParams, Response, Request, Headers });
  vm.runInContext(readFileSync(join(OUT, "stand-in.js"), "utf8"), box);
  const month = day.slice(0, 7);
  const cat = (await ask("/categories")).body.slice(0, 40).filter((_, i) => i % 9 === 0).map((c) => c.id);
  const samples = ["exclude_internal=false", "", `from_date=${month}-01&to_date=${day}&exclude_internal=false`, "direction=debit&kind=spending", "kind=income&exclude_internal=false", "exclude_internal=false&min_size=250",
    `category_ids=${cat.join(",")}&exclude_internal=false`, ...cat.map((c) => `category_id=${c}`), ...names.filter((_, i) => i % 12 === 0).flatMap((n) => [`counterparty=${encodeURIComponent(n)}`, `exclude_internal=false&search=${encodeURIComponent(n.split(" ")[0])}`])];
  let differ = 0;
  for (const s of samples)
    for (const path of [`/transactions/summary?${s}&sides=true`, `/transactions?${s}&page=1&page_size=10`, `/transactions?${s}&page=2&page_size=10&sort_by=booking_date&sort_dir=asc`]) {
      const theirs = (await ask(path)).body;
      const mine = await (await window.fetch(`http://x${API}${path}`)).json();
      const seen = (b) => JSON.stringify(b.items ? [b.total, b.pages, b.items.map((r) => (path.includes("asc") ? r.booking_date : r.id))] : b);
      if (seen(theirs) !== seen(mine)) { differ++; if (differ < 6) console.error(`  ${household} ${path}\n    backend  ${seen(theirs).slice(0, 220)}\n    stand-in ${seen(mine).slice(0, 220)}`); }
    }
  if (differ) fail(`${household}: the stand-in answers ${differ} of ${samples.length * 3} questions otherwise than the backend`);
  console.log(`[static-demo] ${household}: ${samples.length * 3} answers the same as the backend's`);
}

// The day it is for the backend, on the clock it answers for.
const { timezone } = (await (await signIn(BACKENDS.nl))("/region")).body;
const day = new Date().toLocaleDateString("sv-SE", { timeZone: timezone });
mkdirSync(OUT, { recursive: true });
write("stand-in.js", readFileSync(join(HERE, "stand-in.js"), "utf8").replace("__RECORDED_DAY__", day));
cpSync(join(FRONTEND, process.env.NEXT_DIST_DIR ?? ".next", "static"), join(OUT, "_next", "static"), { recursive: true });
for (const f of ["favicon.svg", "favicon-16x16.png", "favicon-32x32.png", "apple-touch-icon.png"]) cpSync(join(FRONTEND, "public", f), join(OUT, f));
write("manifest.webmanifest", JSON.stringify({ name: "Balance demo", start_url: "/demo/", scope: "/demo/", display: "browser" }));
const browser = await chromium.launch();
const recorded = await Promise.all(HOUSEHOLDS.map((h) => record(browser, h)));
await browser.close();
await pages([...new Set(recorded.flatMap((r) => r.names))]);
await Promise.all(HOUSEHOLDS.map((h, i) => compare(h, day, recorded[i])));
