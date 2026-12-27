/**
 * Regenerate the Open Graph share image: landing/public/og-image.png (1200x630).
 *
 * The card is a screenshot of the landing hero. Run it from the landing package:
 *
 *     npm run og:gen
 *
 * It boots a throwaway Vite dev server on a free port the OS hands out, shoots the hero at
 * the exact declared OG size, then tears the server down again.
 *
 * Env overrides: PORT (reuse the server already serving that port, for example PORT=3100 for
 *                your `npm run dev`), OG_OUT (default landing/public/og-image.png).
 *
 * Paths are resolved relative to this file, so the output always lands in
 * landing/public/ regardless of the working directory the script is run from.
 */
import { spawn } from "node:child_process";
import { mkdtempSync, readFileSync, existsSync } from "node:fs";
import { createServer } from "node:net";
import { tmpdir } from "node:os";
import { basename, dirname, resolve, join } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

/* `--check` renders every card into a throwaway directory and compares it with the committed one
   instead of overwriting it. It exists because a card can go stale silently: the NL founding card
   read "Privacy-first budgetteren" for a day after #828 retired that word, and the word-list gate
   only reads text files — nothing compared a generated image with the copy it came from.
   The render was measured as byte-deterministic across consecutive runs before this was written;
   if that ever stops holding, this gate turns into noise and must be reconsidered rather than
   loosened. */
const CHECK = process.argv.includes("--check");

const scriptDir = dirname(fileURLToPath(import.meta.url));
const landingRoot = resolve(scriptDir, "..");
// Playwright comes from the frontend package when this install was built from source, and from
// the deployment bundle when it was not — the same two candidates the prerender resolves, for the
// same reason. Relative either way, so this keeps working in any checkout location.
const PLAYWRIGHT_CANDIDATES = [
  resolve(landingRoot, "../frontend/node_modules/playwright/index.mjs"),
  resolve(landingRoot, "../frontend/.next/standalone/node_modules/playwright/index.mjs"),
];
const playwrightEntry =
  PLAYWRIGHT_CANDIDATES.find((candidate) => existsSync(candidate)) ?? PLAYWRIGHT_CANDIDATES[0];
const viteBin = resolve(landingRoot, "node_modules/.bin/vite");

// Never a fixed port. On 3100 a check shot the landing SERVICE's cards (the DEV box serves the
// running site there), and on a fixed port of its own a second clone's check reused the first
// clone's server and shot ITS tree (#2111). A server already running is reused only when PORT
// names it.
export async function choosePort(env = process.env) {
  if (env.PORT) return { port: Number(env.PORT), reuse: true };
  const probe = createServer();
  await new Promise((done, fail) => probe.once("error", fail).listen(0, done));
  const { port } = probe.address();
  await new Promise((done) => probe.close(done));
  return { port, reuse: false };
}

let ORIGIN = "";
const OUT = process.env.OG_OUT || resolve(landingRoot, "public/og-image.png");
// Open Graph card size — must match the og:image:width/height meta tags in
// landing/index.html and frontend/src/app/layout.tsx, and the served copies.
// Do not change one without the others.
const WIDTH = 1200;
const HEIGHT = 630;

async function serverIsUp() {
  try {
    const res = await fetch(ORIGIN, { signal: AbortSignal.timeout(1000) });
    return res.ok;
  } catch {
    return false;
  }
}

async function waitUntilUp(timeoutMs = 30000) {
  const deadline = Date.now() + timeoutMs;
  while (Date.now() < deadline) {
    if (await serverIsUp()) return true;
    await new Promise((r) => setTimeout(r, 400));
  }
  return false;
}

let server = null;
async function ensureServer(port, reuse) {
  if (reuse && (await serverIsUp())) {
    console.log(`Using the Vite server already serving ${ORIGIN}`);
    return;
  }
  console.log(`Starting a throwaway Vite dev server on ${ORIGIN} ...`);
  server = spawn(viteBin, ["--port", String(port), "--strictPort"], {
    cwd: landingRoot,
    stdio: "ignore",
    detached: true,
  });
  if (!(await waitUntilUp())) {
    throw new Error(`Vite did not come up on ${ORIGIN} within 30s`);
  }
}

function stopServer() {
  if (!server) return;
  try {
    process.kill(-server.pid, "SIGTERM"); // kill the whole process group
  } catch {
    try {
      server.kill("SIGTERM");
    } catch {
      /* already gone */
    }
  }
}

async function main() {
  const { chromium } = await import(pathToFileURL(playwrightEntry).href);

  // Each card renders at its route under `?og` and is shot at the exact OG size.
  // The founding NL/DE routes only exist once their copy lands — skipped if absent.
  const CHECK_DIR = CHECK ? mkdtempSync(join(tmpdir(), "og-check-")) : null;
  /* In check mode every card is written beside its committed twin, never over it. */
  const target = (out) => (CHECK_DIR ? join(CHECK_DIR, basename(out)) : out);

  const CARDS = [
    { route: "/?og", out: OUT },
    { route: "/nl/?og", out: resolve(landingRoot, "public/og-image-nl.png") },
    { route: "/de/?og", out: resolve(landingRoot, "public/og-image-de.png") },
    { route: "/founding/?og", out: resolve(landingRoot, "public/og-founding-en.png") },
    { route: "/founding/nl/?og", out: resolve(landingRoot, "public/og-founding-nl.png") },
    { route: "/founding/de/?og", out: resolve(landingRoot, "public/og-founding-de.png") },
  ];

  /* Which cards actually produced a file. A card that was skipped is NOT a pass in check mode: the
     gate would then report green over the one card nobody could render. */
  const rendered = [];

  let browser = null;
  try {
    const { port, reuse } = await choosePort();
    ORIGIN = `http://localhost:${port}`;
    await ensureServer(port, reuse);
    browser = await chromium.launch();
    const page = await browser.newPage();
    await page.setViewportSize({ width: WIDTH, height: HEIGHT });
    for (const { route, out } of CARDS) {
      try {
        const res = await page.goto(`${ORIGIN}${route}`, { waitUntil: "load", timeout: 15000 });
        if (res && res.status() >= 400) {
          console.warn(`Skipping ${route} (HTTP ${res.status()} — not built yet)`);
          continue;
        }
        await page.waitForSelector(".og-card", { timeout: 10000 });
        await page.evaluate(() => document.fonts.ready);
        await page.waitForTimeout(400); // let webfonts settle before the shot
        await page.screenshot({ path: target(out) });
        rendered.push({ route, out });
        if (!CHECK) console.log(`Saved ${out} (${WIDTH}x${HEIGHT})`);
      } catch (err) {
        console.warn(`Skipping ${route}: ${err.message}`);
      }
    }
  } finally {
    if (browser) await browser.close();
    stopServer();
  }

  if (CHECK) {
    const problems = [];

    for (const { route } of CARDS) {
      if (!rendered.some((r) => r.route === route)) {
        problems.push(
          `${route}: not rendered at all. A card nobody could shoot cannot be compared, so this ` +
            `check refuses to report green over it — see the warning above for why it was skipped.`,
        );
      }
    }

    for (const { out } of rendered) {
      const fresh = join(CHECK_DIR, basename(out));
      if (!existsSync(out)) {
        problems.push(`${basename(out)}: rendered, but no committed copy exists to compare with.`);
        continue;
      }
      if (!readFileSync(fresh).equals(readFileSync(out))) {
        problems.push(
          `${basename(out)}: the committed card differs from what the code renders today. ` +
            `Its copy moved and the image did not. Fix: npm run og:gen, then commit the result.`,
        );
      }
    }

    if (problems.length) {
      console.error(`[og-drift] ${problems.length} problem(s):`);
      for (const problem of problems) console.error(`  - ${problem}`);
      process.exit(1);
    }
    console.log(
      `[og-drift] OK — ${rendered.length} card(s) render byte-identical to their committed copies.`,
    );
  }
}

if (process.argv[1] && import.meta.url === pathToFileURL(resolve(process.argv[1])).href) await main();
