import { existsSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { parse } from "node:url";

import nextEnvPkg from "@next/env";

import {
  apiProxyTarget,
  buildForwardedHeaders,
  droppedHeaderLogger,
  forwardApiRequest,
  trustedProxiesFile,
  trustedProxiesSource,
} from "./lib/proxy-headers.mjs";
import { devRequested, nodeEnvFor } from "./lib/dev-mode.mjs";
import { demoFrontendEnv } from "./lib/demo-env.mjs";
import { demoBackendFor, demoHousehold, householdCookie } from "./lib/demo-household.mjs";
import { createDashboardServer, plainHttpServed, tlsSettings } from "./lib/tls-listener.mjs";

/* THE SAME SERVER RUNS FROM THE SOURCE TREE AND FROM THE DEPLOYMENT BUNDLE, and the one thing that
 * differs is where Next's config comes from.
 *
 * In the tree, `next()` loads `next.config.js` from disk. Inside `<dist>/standalone/` that throws:
 * loading a config pulls in `next/dist/compiled/webpack/webpack-lib`, a BUILD-time dependency the
 * bundle deliberately does not carry (measured — "Cannot find module …/webpack-lib" before this
 * existed). Next's own generated `server.js` never loads a config either; it inlines the one the
 * build resolved and hands it over through `__NEXT_PRIVATE_STANDALONE_CONFIG`, which
 * `next/dist/server/config.js` reads instead of touching the filesystem, and which is also what
 * makes it forgive the missing webpack hook.
 *
 * So: when `pack-standalone.mjs` has marked this directory as a bundle, take the config the build
 * already resolved and pass it the same way. One server file, two homes, no second definition of
 * how this application is configured.
 *
 * `next` is imported lazily below because that env var has to be set BEFORE the module reads it.
 */
const BUNDLE_MARKER = join(import.meta.dirname, "balance-bundle.json");
const bundle = existsSync(BUNDLE_MARKER) ? JSON.parse(readFileSync(BUNDLE_MARKER, "utf8")) : null;
if (bundle) {
  // The bundle is self-contained: everything it serves is resolved from its own directory, never
  // from wherever the service happened to be started.
  process.chdir(import.meta.dirname);
  const required = join(import.meta.dirname, bundle.distDir, "required-server-files.json");
  if (!existsSync(required)) {
    console.error(
      `Bundle is incomplete: ${bundle.distDir}/required-server-files.json is missing. ` +
        `Rebuild with \`npm run build\`.`,
    );
    process.exit(1);
  }
  process.env.__NEXT_PRIVATE_STANDALONE_CONFIG = JSON.stringify(
    JSON.parse(readFileSync(required, "utf8")).config,
  );
}

const { default: next } = await import("next");

const { loadEnvConfig } = nextEnvPkg;
loadEnvConfig(process.cwd());

// Backend URL — can be overridden at runtime for demo subprocess.
// Falls back to NEXT_PUBLIC_API_URL then localhost:8000.
const BACKEND_URL =
  process.env.BACKEND_URL ?? process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";
// THE DEMO'S TWO HOUSEHOLDS (#1822): the demo frontend is given the American backend beside the
// Dutch one (`lib/demo-env.mjs`), and sends each visitor to one of them by the household cookie
// (`lib/demo-household.mjs`). Every other server has the one backend above.
const DEMO_HOUSEHOLDS_SERVED = Boolean(
  process.env.BALANCE_DEMO_SUBPROCESS && process.env.BACKEND_URL_US,
);
// Which peers may speak for the visitor (#1116). The same TRUSTED_PROXY_IPS the backend reads: in
// production from backend/.env.frontend, the lines of backend/.env this service may read, which
// the backend rewrites after every save (#1765); elsewhere from the file the backend reads —
// backend/.env, or the one BALANCE_ENV_FILE names (the harness points both processes at a copy).
// Read per request with an mtime check, so a save in Settings → System reaches this proxy without
// a restart. No file, or no line in it: the environment — which the systemd unit fills from that
// same file at start, and the harness or a container sets outright; set but empty trusts nobody,
// this listener being the edge. Neither: the backend's default.
const ENV_FILE = trustedProxiesFile(process.env, import.meta.dirname);
const TRUSTED_PROXIES = trustedProxiesSource({
  envFile: ENV_FILE,
  envValue: process.env.TRUSTED_PROXY_IPS,
});
const reportDroppedHeader = droppedHeaderLogger((line) => console.warn(line));

// HTTPS ON THE LAN BY DEFAULT (#1764): the certificate the installer's own authority signed, named
// by TLS_CERT_FILE / TLS_KEY_FILE (backend/.env, copied into the frontend's file). Both empty: local
// TLS is off — a reverse proxy terminates it — and this is the plain HTTP server it always was.
// Named but unreadable: the start fails and says which file, rather than serving plain HTTP where
// HTTPS was asked for.
let TLS = null;
try {
  TLS = tlsSettings(process.env);
} catch (err) {
  console.error(`Local TLS is configured but cannot be used: ${err.message}`);
  process.exit(1);
}
/** Where the installation's authority can be downloaded, to install it on a device (#1764). */
const CA_DOWNLOAD_PATH = "/balance-local-ca.crt";

function getArgValue(flag) {
  const index = process.argv.findIndex((entry) => entry === flag);
  if (index < 0) return undefined;
  return process.argv[index + 1];
}

function parsePort(value, fallback) {
  const parsed = Number.parseInt(String(value ?? ""), 10);
  if (!Number.isFinite(parsed) || parsed < 1 || parsed > 65535) {
    return fallback;
  }
  return parsed;
}

/* DEV IS ASKED FOR, NEVER FALLEN INTO (#563) — the reason is in `lib/dev-mode.mjs`. It used to be
   `|| process.env.NODE_ENV !== "production"`, which made `npm run start` a dev server, and a dev
   server deletes the dist directory it is pointed at. */
const dev = devRequested(process.argv);
const declaredEnv = nodeEnvFor(process.argv, process.env);
if (declaredEnv) process.env.NODE_ENV = declaredEnv;
const cliPort = getArgValue("--port");
const cliHostname = getArgValue("--hostname");

const dashboardPort = parsePort(process.env.DASHBOARD_PORT ?? cliPort ?? process.env.PORT, 3000);
const hostname =
  process.env.EXPOSE_HOST ??
  process.env.HOSTNAME_OVERRIDE ??
  cliHostname ??
  process.env.HOSTNAME ??
  "0.0.0.0";

const app = next({ dev, hostname, port: dashboardPort });
const handle = app.getRequestHandler();

function startServer({ port, onRequest, label }) {
  // With local TLS: HTTPS for a TLS handshake, plain HTTP for loopback and trusted proxies, a
  // redirect to HTTPS for everyone else — one port (lib/tls-listener.mjs).
  const server = createDashboardServer({
    onRequest,
    tls: TLS,
    plainServed: (remoteAddress) => plainHttpServed(remoteAddress, TRUSTED_PROXIES.current().list),
  });
  server.on("error", (err) => {
    // A held port (EADDRINUSE) or any bind failure would otherwise be an unhandled 'error'
    // event that crashes with a stack trace and crash-loops the unit. Fail loudly and legibly.
    console.error(`${label} could not bind ${hostname}:${port}: ${err.message}`);
    process.exit(1);
  });
  server.listen(port, hostname, () => {
    if (TLS) {
      console.log(
        `${label} listening on https://${hostname}:${port} — plain HTTP is served to loopback and ` +
          "trusted proxies, and redirected to HTTPS for everyone else",
      );
    } else {
      console.log(`${label} listening on http://${hostname}:${port}`);
    }
  });
  return server;
}

await app.prepare();

startServer({
  port: dashboardPort,
  label: "Dashboard listener",
  onRequest: async (req, res) => {
    const parsedUrl = parse(req.url ?? "/", true);
    if (
      TLS?.ca &&
      parsedUrl.pathname === CA_DOWNLOAD_PATH &&
      (req.method === "GET" || req.method === "HEAD")
    ) {
      // The authority a device installs to trust this dashboard: a public certificate, no secret.
      res.writeHead(200, {
        "content-type": "application/x-x509-ca-cert",
        "content-disposition": 'attachment; filename="balance-local-ca.crt"',
        "cache-control": "no-store",
      });
      res.end(req.method === "HEAD" ? undefined : TLS.ca);
      return;
    }
    // Which household's backend this visitor talks to, on the demo frontend; remembered in a
    // cookie on the pages, so the API calls those pages make go to the same one.
    let backendUrl = BACKEND_URL;
    if (DEMO_HOUSEHOLDS_SERVED) {
      const { household, remember } = demoHousehold({
        url: req.url ?? "/",
        cookie: req.headers.cookie,
        acceptLanguage: req.headers["accept-language"],
      });
      backendUrl = demoBackendFor(household, process.env);
      if (remember && !parsedUrl.pathname?.startsWith("/api/")) {
        res.setHeader(
          "set-cookie",
          householdCookie(household, { secure: Boolean(req.socket?.encrypted) }),
        );
      }
    }
    // Proxy /api/* directly to the backend — this works at runtime even in
    // standalone mode where next.config.js rewrites are baked at build time.
    if (parsedUrl.pathname?.startsWith("/api/")) {
      const target = apiProxyTarget(req.url ?? "/", backendUrl);
      if (!target) {
        // A `..` segment, a path that leaves /api/ once normalised (#1705), or a target that is
        // not the backend's own origin (#1924): never forwarded.
        res.writeHead(400, { "content-type": "text/plain; charset=utf-8" });
        res.end("Bad Request");
        return;
      }
      const trust = TRUSTED_PROXIES.current();
      forwardApiRequest(req, res, {
        target,
        headers: buildForwardedHeaders(req.headers, req.socket?.remoteAddress, target.host, {
          trustedProxies: trust.list,
          trustedProxiesRaw: trust.raw,
          dropped: reportDroppedHeader,
          proto: req.socket?.encrypted ? "https" : "http",
        }),
      });
      return;
    }
    await handle(req, res, parsedUrl);
  },
});

// ── Demo instance: spawn a second Next.js server on port 3001 ────────────────
// Only when DEMO_INSTANCE=true and this process is not itself the demo server.
if (process.env.DEMO_INSTANCE === "true" && !process.env.BALANCE_DEMO_SUBPROCESS) {
  const { spawn } = await import("node:child_process");
  const { createHmac } = await import("node:crypto");
  // The demo backend's machine token is its own (#1636): an HMAC of this one, never this one —
  // `demo_api_token` in backend/app/main.py, the same algorithm over the same label. Its renders
  // post here with it and the render page reads its payload back with it, so the demo frontend
  // carries the same value. No token (a development box) stays no token.
  const operatorToken = (process.env.API_TOKEN ?? "").trim();
  const demoToken = operatorToken
    ? createHmac("sha256", operatorToken).update("balance-demo-api-token").digest("hex")
    : "";
  // Nothing of the operator's environment but how to run and where to bind (#1636):
  // `lib/demo-env.mjs` names what it keeps.
  const demoEnv = demoFrontendEnv(process.env, demoToken);
  const demoProc = spawn(process.execPath, [new URL(import.meta.url).pathname], {
    env: demoEnv,
    stdio: "inherit",
    detached: false,
  });
  demoProc.on("error", (err) => {
    console.error("[demo] Failed to start demo frontend:", err.message);
  });
  demoProc.on("exit", (code) => {
    console.log(`[demo] Demo frontend exited with code ${code}`);
  });
  console.log(`[demo] Demo frontend spawned on port 3001 (pid ${demoProc.pid})`);
}
