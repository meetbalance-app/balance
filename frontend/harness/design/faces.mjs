#!/usr/bin/env node
/**
 * What type the running app ACTUALLY draws, and whether it delivered the faces itself.
 *
 * THE HALF `check_font_stacks.py` CANNOT REACH. That gate reads the source and answers one
 * question — does every stack ask FIRST for a face this app ships. It cannot answer the two that
 * only a browser knows: what size and family a given line came out at once the cascade had its
 * say, and whether the `@font-face` actually arrived. Both of those were wrong here on 11
 * September 2026 and neither was visible in a diff:
 *
 *   * `tailwind.config.js` named JetBrains Mono, nothing loaded it, and every `font-mono` site
 *     rendered in whatever monospace the machine happened to hold. On the box that wrote it, that
 *     was JetBrains Mono — so it looked right to everyone who could see it.
 *   * A caller passed `text-[19px]` to a component whose own class list says `text-xs`. `cn` in
 *     this tree is plain concatenation rather than tailwind-merge, so BOTH landed in the
 *     attribute and the stylesheet's order decided. The link came out at 11.5px. The source says
 *     19 and the browser says 11.5, and only one of them is what a reader sees.
 *
 * WHY THIS IS MANUAL AND NOT IN THE PREFLIGHT. It needs a running instance and a session, and the
 * session lives in `harness/design/local.config.json`, which is gitignored because it holds a
 * cookie. That is the same reason the design harness is manual, stated in its README: a visual gate
 * that cannot run everywhere is a gate that cries wolf. So this reports; it does not fail a build.
 *
 * WHAT IT PRINTS
 *   1. Every distinct (family · size · weight) on each page, marked against R23's ladder.
 *   2. Which faces the page DELIVERED (`document.fonts`) against which it ASKED for.
 *      A family that is asked for and absent from the delivered list is the JetBrains Mono shape:
 *      it may still render, on your machine, from a system install.
 *
 * READ THE SECOND TABLE FIRST. `document.fonts.check` answering "yes" is not evidence — it
 * answers about the system. Only the delivered list is about the app.
 *
 *   node harness/design/faces.mjs                     # the three surfaces below
 *   node harness/design/faces.mjs /budgets /reports   # or any paths you name
 */
import { chromium } from "playwright";
import { readFileSync } from "node:fs";

const LADDER = [9, 10.5, 11.5, 13, 17, 19, 23, 30, 34, 40];
const DEFAULT_PATHS = ["/help", "/help?p=budgets-and-envelopes", "/budgets"];
const BASE = process.env.REVIEW_URL ?? "http://127.0.0.1:3010";

const cfg = JSON.parse(readFileSync(new URL("./local.config.json", import.meta.url), "utf8"));
if (!cfg.sessionToken) {
  console.error("no sessionToken in harness/design/local.config.json — see README, trap 4");
  process.exit(1);
}

const paths = process.argv.slice(2).length ? process.argv.slice(2) : DEFAULT_PATHS;
const browser = await chromium.launch();
const ctx = await browser.newContext({ viewport: { width: 1440, height: 1400 } });
// Over https the backend reads only `__Host-balance_session` (host-only, Secure, Path=/).
const SESSION_COOKIE =
  new URL(BASE).protocol === "https:" ? "__Host-balance_session" : "balance_session";
await ctx.addCookies([{ name: SESSION_COOKIE, value: cfg.sessionToken, url: BASE }]);

let undelivered = 0;
let offLadder = 0;

for (const path of paths) {
  const page = await ctx.newPage();
  await page.goto(`${BASE}${path}`, { waitUntil: "networkidle" });
  // The faces load on first USE, not on first paint, so a page whose monospace sits below the
  // fold has not fetched it yet when `networkidle` fires.
  await page.evaluate(() => window.scrollTo(0, document.body.scrollHeight));
  await page.waitForTimeout(1200);
  await page.evaluate(() => window.scrollTo(0, 0));

  const seen = await page.evaluate(async () => {
    await document.fonts.ready;
    const delivered = [...new Set([...document.fonts].map((f) => f.family))].sort();
    const combos = new Map();
    const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
    let node;
    while ((node = walker.nextNode())) {
      const text = (node.textContent || "").trim();
      if (!text) continue;
      const el = node.parentElement;
      if (!el || !el.offsetParent) continue;
      const cs = getComputedStyle(el);
      const family = cs.fontFamily.split(",")[0].replace(/["']/g, "").trim();
      const key = `${family}|${cs.fontSize}|${cs.fontWeight}`;
      if (!combos.has(key))
        combos.set(key, { sample: text.slice(0, 38), tag: el.tagName.toLowerCase() });
    }
    return { delivered, combos: [...combos].map(([key, v]) => ({ key, ...v })) };
  });

  const asked = [...new Set(seen.combos.map((c) => c.key.split("|")[0]))].sort();
  const missing = asked.filter(
    (f) =>
      !seen.delivered.includes(f) && !/^(ui-|system-|-apple|serif|sans-serif|monospace)/.test(f),
  );

  console.log(`\n=== ${path}`);
  console.log(`  DELIVERED by the app : ${seen.delivered.join(" · ") || "(none)"}`);
  console.log(`  ASKED FOR by the page: ${asked.join(" · ")}`);
  if (missing.length) {
    undelivered += missing.length;
    for (const f of missing) {
      console.log(`  !! ${f} is asked for and the app never delivered it — it is rendering from`);
      console.log(`     THIS machine's fonts, and a reader without it falls down the stack.`);
    }
  } else {
    console.log("  ok  every named face was delivered by the app itself");
  }

  console.log("  --- type in use ---");
  for (const c of seen.combos.sort(
    (a, b) => parseFloat(b.key.split("|")[1]) - parseFloat(a.key.split("|")[1]),
  )) {
    const [family, size, weight] = c.key.split("|");
    const px = parseFloat(size);
    const on = LADDER.includes(px);
    if (!on) offLadder += 1;
    console.log(
      `  ${on ? "  " : "!!"} ${size.padStart(8)} ${weight.padStart(4)} ${family.padEnd(17)} <${c.tag}> ${JSON.stringify(c.sample)}`,
    );
  }
  await page.close();
}

await browser.close();

console.log(
  `\n[faces] ${paths.length} page(s) · ${undelivered} undelivered face(s) · ` +
    `${offLadder} size(s) off R23's ladder (${LADDER.join(" · ")})`,
);
console.log("[faces] An off-ladder size is a QUESTION, not a verdict: the Lora wordmark is a logo");
console.log(
  "[faces] and sits outside the ladder by handoff, and an em-sized `code` span tracks its",
);
console.log("[faces] context. An UNDELIVERED face is never a question.");
console.log("[faces] NOT MEASURED: whether the type is the right type. This says what it IS.");
