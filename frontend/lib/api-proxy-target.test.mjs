/**
 * The `/api/*` proxy in `server.mjs` forwards nothing outside `/api/` (#1705).
 *
 * It checked `startsWith("/api/")` on the raw path and let `new URL()` normalise it afterwards, so
 * `/api/../health`, `/api/%2e%2e/metrics` and `/api/%2E%2E/docs` reached backend routes outside
 * `/api`. These drive real requests through a proxy wired like the one in `server.mjs` and read what
 * the backend received. Nor does it forward anywhere but the backend (#1924): an absolute-form target
 * named another host and port, and the proxy connected there.
 */
import { readFileSync } from "node:fs";
import http from "node:http";
import { join } from "node:path";
import { parse } from "node:url";

import { afterAll, beforeAll, describe, expect, it } from "vitest";

import { apiProxyTarget } from "./proxy-headers.mjs";

let backend;
let other;
let proxy;
let received = [];
let receivedElsewhere = [];

beforeAll(async () => {
  backend = http.createServer((req, res) => {
    received.push(req.url);
    res.writeHead(200);
    res.end("ok");
  });
  await new Promise((resolve) => backend.listen(0, "127.0.0.1", resolve));
  const backendUrl = `http://127.0.0.1:${backend.address().port}`;
  // Another service on the same box, which the proxy must never reach.
  other = http.createServer((req, res) => {
    receivedElsewhere.push(req.url);
    res.writeHead(200);
    res.end("elsewhere");
  });
  await new Promise((resolve) => other.listen(0, "127.0.0.1", resolve));

  // Wired as server.mjs wires the /api/* branch: the parsed path picks the branch, the helper the target.
  proxy = http.createServer((req, res) => {
    if (!parse(req.url ?? "/", true).pathname?.startsWith("/api/")) {
      res.writeHead(404);
      res.end();
      return;
    }
    const target = apiProxyTarget(req.url ?? "/", backendUrl);
    if (!target) {
      res.writeHead(400);
      res.end("Bad Request");
      return;
    }
    const proxyReq = http.request(
      {
        hostname: target.hostname,
        port: target.port,
        path: target.pathname + target.search,
        method: req.method,
      },
      (proxyRes) => {
        res.writeHead(proxyRes.statusCode ?? 500, proxyRes.headers);
        proxyRes.pipe(res, { end: true });
      },
    );
    req.pipe(proxyReq, { end: true });
  });
  await new Promise((resolve) => proxy.listen(0, "127.0.0.1", resolve));
});

afterAll(async () => {
  await new Promise((resolve) => proxy.close(resolve));
  await new Promise((resolve) => other.close(resolve));
  await new Promise((resolve) => backend.close(resolve));
});

/** Send `path` byte for byte: `http.request` does not normalise a path it is given. */
function get(path) {
  return new Promise((resolve, reject) => {
    const req = http.request(
      { hostname: "127.0.0.1", port: proxy.address().port, path, method: "GET" },
      (res) => {
        res.resume();
        res.on("end", () => resolve(res.statusCode));
      },
    );
    req.on("error", reject);
    req.end();
  });
}

describe("the /api/* proxy forwards nothing outside /api/", () => {
  it.each([
    "/api/%2e%2e/metrics",
    "/api/../health",
    "/api/%2E%2E/docs",
    "/api/v1/waitlist/%2e%2e/%2e%2e/%2e%2e/health",
    "/api/..%5chealth",
    "/api/v1/%2e%2e%2f%2e%2e%2fhealth",
  ])("refuses %s, and the backend sees no request", async (path) => {
    received = [];
    expect(await get(path)).toBe(400);
    expect(received).toEqual([]);
  });

  it("still forwards an ordinary /api/ path with its query", async () => {
    received = [];
    expect(await get("/api/v1/status?x=1")).toBe(200);
    expect(received).toEqual(["/api/v1/status?x=1"]);
  });

  it("refuses a path whose escapes do not decode", () => {
    expect(apiProxyTarget("/api/%zz", "http://127.0.0.1:8000")).toBeNull();
  });
});

describe("the /api/* proxy forwards to its own backend only", () => {
  it.each(["http://127.0.0.1", "http://localhost"])(
    "refuses an absolute-form target at %s on another port, and neither service sees a request",
    async (origin) => {
      received = [];
      receivedElsewhere = [];
      expect(await get(`${origin}:${other.address().port}/api/tags`)).toBe(400);
      expect(receivedElsewhere).toEqual([]);
      expect(received).toEqual([]);
    },
  );

  it.each(["//", "/\\"])("does not forward a target that starts %s host", async (lead) => {
    received = [];
    receivedElsewhere = [];
    expect(await get(`${lead}127.0.0.1:${other.address().port}/api/tags`)).not.toBe(200);
    expect(receivedElsewhere).toEqual([]);
    expect(received).toEqual([]);
  });

  it.each([
    "http://169.254.169.254/api/x",
    "https://127.0.0.1:8000/api/x",
    "//169.254.169.254/api/x",
    "/\\169.254.169.254/api/x",
    "*",
    "api/x",
  ])("gives no target for %s", (rawUrl) => {
    expect(apiProxyTarget(rawUrl, "http://127.0.0.1:8000")).toBeNull();
  });

  it("gives the backend's own origin for an origin-form target", () => {
    expect(apiProxyTarget("/api/v1/health?x=1", "http://127.0.0.1:8000")?.href).toBe(
      "http://127.0.0.1:8000/api/v1/health?x=1",
    );
  });
});

describe("the proxy's own text answers name their charset (#2113)", () => {
  // server.mjs cannot run here (it binds its port and serves a Next build), so its refusal is read
  // from its source, beside the proxy module's own answers; the 417 and 502 are also driven live.
  it.each(["server.mjs", "lib/proxy-headers.mjs"])("%s writes no text/plain without it", (file) => {
    const source = readFileSync(join(process.cwd(), file), "utf8");
    const plain = source.match(/"content-type":\s*"text\/plain[^"]*"/g) ?? [];
    expect(plain.length).toBeGreaterThan(0);
    expect(plain.filter((header) => !header.endsWith('; charset=utf-8"'))).toEqual([]);
  });

  it("server.mjs answers a target it refuses with 400 in that form", () => {
    const source = readFileSync(join(process.cwd(), "server.mjs"), "utf8");
    expect(source).toMatch(
      /if \(!target\) \{[^}]*res\.writeHead\(400, \{ "content-type": "text\/plain; charset=utf-8" \}\)/,
    );
  });
});
