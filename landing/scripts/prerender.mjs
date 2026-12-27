/**
 * Build-time prerender: after `vite build`, load each built page in headless Chromium
 * and write the rendered HTML back into dist/, so all copy is in view-source and the
 * site is indexable. The client then re-renders the same tree with createRoot
 * (src/main.tsx, src/founding-main.tsx) — NOT hydrateRoot: a captured client-render
 * has no SSR text-delimiter markers to hydrate against.
 *
 * Observability: by default it fails safe (a missing Chromium or a page that will not
 * render leaves the client-rendered HTML and the build still succeeds). Set
 * PRERENDER_STRICT=1 (e.g. in CI) to exit non-zero instead, so a silent CSR-only ship
 * cannot pass unnoticed.
 *
 * Reuses the frontend package's Playwright by relative path (the same trick
 * gen-og-image.mjs uses) — NO dependency is added to `landing`.
 *
 * Fail-safe: if Chromium is unavailable (e.g. a host without the browser binary), or a
 * single page fails to render, it logs a loud warning and leaves that page as the
 * client-rendered SPA HTML rather than breaking the build. The deploy always survives;
 * verify prerender actually ran by grepping dist for a localized sentence.
 */
import { spawn } from "node:child_process";
import { existsSync } from "node:fs";
import { dirname, resolve } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";
import { writeFile } from "node:fs/promises";

const scriptDir = dirname(fileURLToPath(import.meta.url));
const landingRoot = resolve(scriptDir, "..");
// WHERE PLAYWRIGHT LIVES DEPENDS ON HOW THIS INSTALL WAS DEPLOYED. Built from source it is in the
// frontend package; deployed from a release artefact that package is never installed and the
// deployment bundle carries its own copy. Relative either way, so this keeps working in any
// checkout location (not just /opt/balance).
//
// Without the second candidate a prebuilt install dies HERE, nowhere near the frontend it is
// about: PRERENDER_STRICT=1 turns an unavailable Playwright into exit 1, the installers run under
// `set -e`, and the install aborts at the landing build before a single page is ever served.
const PLAYWRIGHT_CANDIDATES = [
  resolve(landingRoot, "../frontend/node_modules/playwright/index.mjs"),
  resolve(landingRoot, "../frontend/.next/standalone/node_modules/playwright/index.mjs"),
];
const playwrightEntry =
  PLAYWRIGHT_CANDIDATES.find((candidate) => existsSync(candidate)) ?? PLAYWRIGHT_CANDIDATES[0];
const viteBin = resolve(landingRoot, "node_modules/.bin/vite");
const distDir = resolve(landingRoot, "dist");

// A dedicated high port that it spawns fresh — deliberately NOT 3100, so on a host where
// the landing SERVICE is already serving the old build on :3100 the prerender still
// captures THIS freshly-built dist (via its own `vite preview`), never the running site.
const PORT = Number(process.env.PORT) || 41739;
const ORIGIN = `http://localhost:${PORT}`;
// Default: fail safe (never break the deploy). PRERENDER_STRICT=1 → exit non-zero on any
// skip/failure, so CI catches a build that silently shipped client-rendered-only pages.
const STRICT = process.env.PRERENDER_STRICT === "1";

// served path → built HTML file to overwrite with the rendered markup.
const ROUTES = [
  { path: "/", file: "index.html" },
  { path: "/nl/", file: "nl/index.html" },
  { path: "/de/", file: "de/index.html" },
  { path: "/founding/", file: "founding/index.html" },
  { path: "/founding/nl/", file: "founding/nl/index.html" },
  { path: "/founding/de/", file: "founding/de/index.html" },
  // THE LEGAL PAGES ARE RENDERED WHEN THE BUILD MADE THEM (#487): vite.config.ts adds a page's
  // three entries only while its switch (src/config.ts) is on, so an absent one is the switch, not a
  // failure. Whether they should be there is scripts/check_legal_pages.mjs.
  ...["privacy", "terms", "impressum"]
    .flatMap((page) => ["", "nl/", "de/"].map((loc) => ({ path: `/${loc}${page}/`, file: `${loc}${page}/index.html` })))
    .filter(({ file }) => existsSync(resolve(distDir, file))),
];

async function serverIsUp() {
  try {
    const r = await fetch(ORIGIN, { signal: AbortSignal.timeout(1000) });
    return r.ok;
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
async function ensureServer() {
  if (await serverIsUp()) {
    console.log(`[prerender] using the server already on ${ORIGIN}`);
    return;
  }
  console.log(`[prerender] starting vite preview on ${ORIGIN} …`);
  server = spawn(viteBin, ["preview", "--port", String(PORT), "--strictPort"], {
    cwd: landingRoot,
    stdio: "ignore",
    detached: true,
  });
  if (!(await waitUntilUp())) throw new Error(`vite preview did not come up on ${ORIGIN} within 30s`);
}
function stopServer() {
  if (!server) return;
  try {
    process.kill(-server.pid, "SIGTERM");
  } catch {
    try {
      server.kill("SIGTERM");
    } catch {
      /* already gone */
    }
  }
}

let chromium;
try {
  ({ chromium } = await import(pathToFileURL(playwrightEntry).href));
} catch (err) {
  console.warn(
    `[prerender] ⚠ Playwright/Chromium not available (${err.message}).\n` +
      "[prerender]   SKIPPING prerender — the site still works as a client-rendered SPA,\n" +
      "[prerender]   but view-source will not contain the copy on this build.",
  );
  process.exit(STRICT ? 1 : 0);
}

let browser = null;
let failures = 0;
try {
  await ensureServer();
  try {
    browser = await chromium.launch();
  } catch (err) {
    console.warn(
      `[prerender] ⚠ could not launch Chromium (${err.message}). SKIPPING prerender (SPA still works).`,
    );
    stopServer();
    process.exit(STRICT ? 1 : 0);
  }
  const page = await browser.newPage();
  // Tell the app it is being prerendered → skip animations/smooth-scroll so the captured
  // HTML is the final, fully-visible state (not a mid-animation / opacity:0 frame).
  await page.addInitScript(() => {
    window.__PRERENDER__ = true;
  });

  for (const { path, file } of ROUTES) {
    let done = false;
    for (let attempt = 1; attempt <= 2 && !done; attempt++) {
      try {
        const res = await page.goto(`${ORIGIN}${path}`, { waitUntil: "load", timeout: 20000 });
        if (!res || res.status() >= 400) throw new Error(`HTTP ${res && res.status()}`);
        // Wait for React to render into #root, then for webfonts to settle.
        await page.waitForFunction(
          () => {
            const root = document.getElementById("root");
            return !!root && root.childElementCount > 0;
          },
          { timeout: 15000 },
        );
        await page.evaluate(() => document.fonts && document.fonts.ready);
        const html = await page.evaluate(() => "<!doctype html>\n" + document.documentElement.outerHTML + "\n");
        await writeFile(resolve(distDir, file), html, "utf8");
        console.log(`[prerender] ✓ ${path} → dist/${file} (${(html.length / 1024).toFixed(0)} KB)`);
        done = true;
      } catch (err) {
        if (attempt === 2) {
          failures += 1;
          console.warn(`[prerender] ⚠ ${path} FAILED after ${attempt} attempts (${err.message}) — left as client-rendered HTML.`);
        } else {
          console.warn(`[prerender]   ${path} attempt ${attempt} failed (${err.message}); retrying…`);
        }
      }
    }
  }
} finally {
  if (browser) await browser.close();
  stopServer();
}

if (failures) {
  console.warn(
    `[prerender] ⚠⚠ ${failures} page(s) shipped CLIENT-RENDERED ONLY — their copy is NOT in view-source. See warnings above.`,
  );
  if (STRICT) process.exit(1);
} else {
  console.log("[prerender] done — all pages prerendered into dist/.");
}
