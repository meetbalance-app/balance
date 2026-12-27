#!/usr/bin/env node
/**
 * Finish the standalone bundle: put back the two directories Next deliberately leaves out.
 *
 * `output: "standalone"` traces the server's own dependencies and copies those. It does NOT copy
 * `<dist>/static` or `public/` — the Next docs say to copy them yourself, because a deployment
 * that serves its assets from a CDN would not want them. This one has no CDN: the systemd unit is
 * the only thing in front of the browser, so a bundle without them answers `/` with a fully
 * rendered page and then 404s every script tag on it. That is the same signature as an asset that
 * never existed, and it is the state this repository shipped in (see next.config.js).
 *
 * Idempotent, and it fails loudly rather than producing a half-bundle: a missing `static` is the
 * build not having run, which is worth an error and not a warning.
 */
import { cp, readFile, rm, stat, writeFile } from "node:fs/promises";
import path from "node:path";
import process from "node:process";

const FRONTEND = path.resolve(import.meta.dirname, "..");
const DIST = process.env.NEXT_DIST_DIR || ".next";
const BUNDLE = path.join(FRONTEND, DIST, "standalone");

async function isDir(p) {
  try {
    return (await stat(p)).isDirectory();
  } catch {
    return false;
  }
}

async function copyInto(source, target, { required, hint = "did the build run?" }) {
  if (!(await isDir(source))) {
    if (required) {
      console.error(`[pack-standalone] missing ${path.relative(FRONTEND, source)} — ${hint}`);
      process.exit(1);
    }
    return false;
  }
  await rm(target, { recursive: true, force: true });
  await cp(source, target, { recursive: true });
  return true;
}

if (!(await isDir(BUNDLE))) {
  console.error(
    `[pack-standalone] no bundle at ${path.relative(FRONTEND, BUNDLE)} — ` +
      `next.config.js must keep output: "standalone" and the build must have finished.`,
  );
  process.exit(1);
}

// The bundle carries its own copy of the dist under the SAME directory name, because that is where
// required-server-files.json tells the server to look.
await copyInto(path.join(FRONTEND, DIST, "static"), path.join(BUNDLE, DIST, "static"), {
  required: true,
});
const hadPublic = await copyInto(path.join(FRONTEND, "public"), path.join(BUNDLE, "public"), {
  required: false,
});

/* THE SERVER THIS APPLICATION ACTUALLY RUNS, and the reason the bundle needs it.
 *
 * Next's generated `server.js` is a plain Next server. This app's front door is `server.mjs`: it
 * proxies `/api/*` to the backend AT RUNTIME, reads TRUSTED_PROXY_IPS per request, and spawns the
 * demo instance. The proxy cannot come from the build — a `next.config.js` rewrite is resolved when
 * the build runs, so the bundle would otherwise carry the URL of whichever machine built it —
 * measured: an artefact built on the development box has that box's own LAN address sitting in its
 * route manifest.
 * A bundle without `server.mjs` is therefore not this product, only a Next server that happens to
 * hold its pages.
 */
await cp(path.join(FRONTEND, "server.mjs"), path.join(BUNDLE, "server.mjs"));
await copyInto(path.join(FRONTEND, "lib"), path.join(BUNDLE, "lib"), { required: true });

/* THE RENDERER'S DEPENDENCY, and the one thing tracing cannot follow.
 *
 * `next build` copies what it can prove the server imports, and for Playwright that is not enough:
 * the traced `playwright` package loses its CLI, and `playwright-core` loses `browsers.json` — 1137
 * bytes it requires through a path expression tracing cannot resolve. Measured 16 September 2026
 * against the traced copy: `chromium.launch()` dies with MODULE_NOT_FOUND on that file, and there
 * is no CLI left to install a browser with; with both restored, launching and installing work.
 *
 * A bundle without them is the quiet kind of broken. It serves every page, and fails at exactly the
 * two moments a browser is wanted: the landing SEO prerender during the install (fatal — the
 * installers run `PRERENDER_STRICT=1` under `set -e`) and PDF report export, later, for a user.
 */
await copyInto(
  path.join(FRONTEND, "node_modules/playwright"),
  path.join(BUNDLE, "node_modules/playwright"),
  { required: true, hint: "did `npm ci` run?" },
);
await cp(
  path.join(FRONTEND, "node_modules/playwright-core/browsers.json"),
  path.join(BUNDLE, "node_modules/playwright-core/browsers.json"),
);

// The marker says "you are running from a bundle" and names the dist directory inside it, which is
// how `server.mjs` finds the config the build resolved instead of loading one from disk.
await writeFile(
  path.join(BUNDLE, "balance-bundle.json"),
  JSON.stringify(
    {
      distDir: DIST,
      buildId: (
        await readFile(path.join(FRONTEND, DIST, "BUILD_ID"), "utf8").catch(() => "")
      ).trim(),
      packedAt: new Date().toISOString(),
    },
    null,
    2,
  ) + "\n",
);

console.log(
  `[pack-standalone] ${DIST}/standalone completed: static${hadPublic ? " + public" : ""}, ` +
    `server.mjs and lib/ copied in; balance-bundle.json written.`,
);
