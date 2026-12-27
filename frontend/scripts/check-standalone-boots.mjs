#!/usr/bin/env node
/**
 * Start the deployment bundle and ask it for a page and for the files that page names.
 *
 * WHY THIS EXISTS. `output: "standalone"` has been configured since 19 July 2026 and the bundle it
 * produced answered every request with a 500 for seventeen days (a tracing exclude removed the
 * server's own chunks — the story is in next.config.js). Nothing caught it, and nothing could have:
 * the systemd unit runs `node server.mjs` against the dist, the gate builds the dist, the E2E
 * suite drives the dist. Not one of them ever started `<dist>/standalone/server.js`. A build
 * artefact nobody opens is an artefact nobody knows about — the same lesson the PDF export paid
 * for in `scripts/check-pdf-artefact.mjs`.
 *
 * So this opens it: boot the bundle on a free port, fetch `/`, then fetch the first scripts and
 * stylesheets the returned HTML itself names. The three failure modes it separates:
 *   · 500 on the page      → the bundle is missing server chunks (the tracing exclude)
 *   · 200 page, 404 assets → `static`/`public` were not copied in (see pack-standalone.mjs)
 *   · page names no assets → something rendered, but not this application
 *
 * It never touches the live `.next`: the dist comes from NEXT_DIST_DIR, exactly as the gate builds
 * it. Read-only; it starts a server, asks it three questions and kills it.
 */
import { spawn } from "node:child_process";
import http from "node:http";
import { existsSync } from "node:fs";
import net from "node:net";
import path from "node:path";
import process from "node:process";

const FRONTEND = path.resolve(import.meta.dirname, "..");
const DIST = process.env.NEXT_DIST_DIR || ".next";
const BUNDLE = path.join(FRONTEND, DIST, "standalone");
// THE PRODUCT'S FRONT DOOR, not Next's generated `server.js`. What this application serves on
// :3000 is `server.mjs` — the /api proxy, the trusted-proxy reader, the demo spawn — and a gate
// that boots the other one would pass on a bundle nobody can deploy.
const ENTRY = path.join(BUNDLE, "server.mjs");
const MARKER = path.join(BUNDLE, "balance-bundle.json");
const READY_TIMEOUT_MS = 60_000;
const TOTAL_TIMEOUT_MS = 120_000;

const fail = (message, log) => {
  console.error(`[standalone] FAIL — ${message}`);
  if (log?.trim())
    console.error(`[standalone] server said:\n${log.trim().split("\n").slice(-12).join("\n")}`);
  process.exit(1);
};

if (!existsSync(ENTRY)) {
  fail(`no bundle at ${path.relative(FRONTEND, ENTRY)} — run \`npm run build\` first.`);
}
if (!existsSync(MARKER)) {
  fail(
    `${path.relative(FRONTEND, MARKER)} is missing — the bundle was not packed, so the server ` +
      `inside it would load next.config.js and fail on a build-only dependency.`,
  );
}

const freePort = () =>
  new Promise((resolve, reject) => {
    const probe = net.createServer();
    probe.once("error", reject);
    probe.listen(0, "127.0.0.1", () => {
      const { port } = probe.address();
      probe.close(() => resolve(port));
    });
  });

const port = await freePort();
const base = `http://127.0.0.1:${port}`;
let log = "";

/* A STUB BACKEND, because the proxy is the half that cannot come from the build.
 * A `next.config.js` rewrite for /api/* is resolved when the build runs, so a bundle would carry the
 * backend URL of whichever machine built it — an artefact built on this box has a LAN address in
 * its route manifest. `server.mjs` proxies at request time instead, and this is what proves the
 * bundle kept that behaviour: a request through the bundle must come out here. */
const PROXY_PROOF = "balance-standalone-proxy-proof";
const backendPort = await freePort();
const backend = http.createServer((req, res) => {
  res.writeHead(200, { "content-type": "application/json" });
  res.end(JSON.stringify({ proof: PROXY_PROOF, path: req.url }));
});
await new Promise((r) => backend.listen(backendPort, "127.0.0.1", r));

const server = spawn(process.execPath, [ENTRY], {
  cwd: BUNDLE,
  env: {
    ...process.env,
    NODE_ENV: "production",
    PORT: String(port),
    DASHBOARD_PORT: String(port),
    EXPOSE_HOST: "127.0.0.1",
    HOSTNAME: "127.0.0.1",
    BACKEND_URL: `http://127.0.0.1:${backendPort}`,
    // No env file: the bundle must not need the source tree's backend/.env to start.
    BALANCE_ENV_FILE: "",
    // The bundle must stand on its own: nothing here points it back at the working tree.
    NEXT_DIST_DIR: undefined,
  },
  stdio: ["ignore", "pipe", "pipe"],
});
server.stdout.on("data", (d) => (log += d));
server.stderr.on("data", (d) => (log += d));
server.on("exit", (code) => {
  if (!done) fail(`the bundle exited on its own with code ${code} before it answered.`, log);
});

let done = false;
const stop = () => {
  done = true;
  if (!server.killed) server.kill("SIGTERM");
};
const guard = setTimeout(() => {
  stop();
  fail(`no answer within ${TOTAL_TIMEOUT_MS / 1000}s.`, log);
}, TOTAL_TIMEOUT_MS);
guard.unref();

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

// ── Wait for the listener ───────────────────────────────────────────────────
const readyBy = Date.now() + READY_TIMEOUT_MS;
let page = null;
while (Date.now() < readyBy) {
  try {
    const res = await fetch(base + "/", { redirect: "manual" });
    page = res;
    break;
  } catch {
    await sleep(250);
  }
}
if (!page) {
  stop();
  fail(`the bundle never listened on ${base} within ${READY_TIMEOUT_MS / 1000}s.`, log);
}

// ── 1 · the page itself ─────────────────────────────────────────────────────
if (page.status !== 200) {
  stop();
  fail(`GET / returned ${page.status}, not 200.`, log);
}
const html = await page.text();
if (html.length < 500) {
  stop();
  fail(`GET / returned ${html.length} bytes — too short to be the application shell.`, log);
}

// ── 2 · the files that page names ───────────────────────────────────────────
const assets = [
  ...new Set([
    ...(html.match(/\/_next\/static\/[^"']+?\.js/g) ?? []),
    ...(html.match(/\/_next\/static\/[^"']+?\.css/g) ?? []),
  ]),
].slice(0, 6);

if (assets.length === 0) {
  stop();
  fail("the page named no scripts and no stylesheets — that is not this application.", log);
}

const bad = [];
for (const asset of assets) {
  const res = await fetch(base + asset);
  if (res.status !== 200) bad.push(`${asset} → ${res.status}`);
}
// ── 3 · the /api proxy, which is why this server exists ─────────────────────
let proxyProblem = "";
try {
  const proxied = await fetch(base + "/api/v1/ping");
  const body = await proxied.text();
  if (proxied.status !== 200) proxyProblem = `GET /api/v1/ping returned ${proxied.status}`;
  else if (!body.includes(PROXY_PROOF))
    proxyProblem = `the proxy answered, but not from the backend: ${body.slice(0, 120)}`;
  else if (!body.includes("/api/v1/ping"))
    proxyProblem = `the backend saw a different path: ${body.slice(0, 120)}`;
} catch (err) {
  proxyProblem = `GET /api/v1/ping through the bundle failed: ${err.message}`;
}

stop();
backend.close();
clearTimeout(guard);

if (proxyProblem) {
  fail(`${proxyProblem} — the bundle serves pages but cannot reach the backend.`, log);
}

if (bad.length) {
  fail(
    `the page renders but ${bad.length} of ${assets.length} of its own assets do not load:\n  ` +
      bad.join("\n  "),
    log,
  );
}

console.log(
  `[standalone] OK — ${DIST}/standalone booted its own server.mjs, GET / is 200 ` +
    `(${html.length} bytes), all ${assets.length} asset(s) the page names load, and /api/* reached ` +
    `the backend it was pointed at.`,
);
