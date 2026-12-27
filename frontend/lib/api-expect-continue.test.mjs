/**
 * A client's `Expect: 100-continue` is answered by whoever decides about the body (#1779).
 *
 * Node's server sends `100 Continue` itself unless a `checkContinue` listener is present, so a
 * client that waits for it was told to send its body before the proxy or the backend had looked at
 * the request. These drive `createListener` — the server `server.mjs` starts — with
 * `forwardApiRequest` behind it, between a client that waits for `100 Continue` as curl does (and
 * sends anyway after a while, as curl does too) and stand-in backends, and record when, if ever,
 * the client was told to continue.
 */
import http from "node:http";
import net from "node:net";

import { afterAll, beforeAll, beforeEach, describe, expect, it } from "vitest";

import { createListener, forwardApiRequest } from "./proxy-headers.mjs";

const MB = 1024 * 1024;
const RECEIPTS = "/api/v1/transactions/attachments";
const IMPORT = "/api/v1/transactions/import";
const REFUSAL = '{"detail":"Authentication required."}';
/** How long the stand-in backend takes before it asks for a body. */
const ASK_DELAY_MS = 200;
/** How long the client waits for `100 Continue` before it sends the body anyway. */
const CLIENT_WAIT_MS = 1500;

let backend;
let refusing;
const refusingSockets = new Set();
let proxy;
/** When the stand-in backend asked for a body (`performance.now()`), once per request. */
let asked = [];
/** One entry per request a stand-in was given: the body bytes that reached it, and its end. */
let arrived = [];
/** One promise per connection the proxy was given: the bytes it read, once the connection closed. */
let proxyReads = [];
/** Requests outside /api/ that reached the page handler. */
let pages = 0;

function track(emitter) {
  const entry = { bytes: 0 };
  entry.closed = new Promise((resolve) => emitter.on("close", resolve));
  arrived.push(entry);
  return entry;
}

/** Everything the stand-ins were given, once each connection has closed (or after 2 s). */
async function forwardedBytes() {
  const quiet = new Promise((resolve) => setTimeout(resolve, 2000));
  await Promise.race([Promise.all(arrived.map((entry) => entry.closed)), quiet]);
  return arrived.reduce((sum, entry) => sum + entry.bytes, 0);
}

/** What the proxy read from the client, headers included, once its connections have closed. */
async function proxyReadBytes() {
  const read = await Promise.all(proxyReads);
  return read.reduce((sum, bytes) => sum + bytes, 0);
}

beforeAll(async () => {
  // Asks for a body ASK_DELAY_MS after the headers, reads it whole and says how much it read.
  // `x-stand-in: silent` makes it a backend that never asks.
  backend = http.createServer((req, res) => {
    const entry = track(req);
    req.on("data", (chunk) => {
      entry.bytes += chunk.length;
    });
    req.on("end", () => {
      res.writeHead(201, { "content-type": "application/json" });
      res.end(JSON.stringify({ bytes: entry.bytes }));
    });
  });
  backend.on("checkContinue", (req, res) => {
    if (req.headers["x-stand-in"] !== "silent") {
      setTimeout(() => {
        asked.push(performance.now());
        res.writeContinue();
      }, ASK_DELAY_MS);
    }
    backend.emit("request", req, res);
  });
  // Answers as the backend answers a request without a valid session: 401 once the headers are
  // in, without asking for the body — then counts whatever of the body arrives anyway.
  refusing = net.createServer((socket) => {
    refusingSockets.add(socket);
    const entry = track(socket);
    let head = Buffer.alloc(0);
    socket.on("error", () => {});
    socket.on("data", (data) => {
      if (head === null) {
        entry.bytes += data.length;
        return;
      }
      head = Buffer.concat([head, data]);
      const end = head.indexOf("\r\n\r\n");
      if (end < 0) return;
      entry.bytes += head.length - end - 4;
      head = null;
      socket.write(
        "HTTP/1.1 401 Unauthorized\r\ncontent-type: application/json\r\n" +
          `content-length: ${REFUSAL.length}\r\n\r\n${REFUSAL}`,
      );
    });
  });
  await new Promise((resolve) => backend.listen(0, "127.0.0.1", resolve));
  await new Promise((resolve) => refusing.listen(0, "127.0.0.1", resolve));
  const backendUrl = `http://127.0.0.1:${backend.address().port}`;
  const refusingUrl = `http://127.0.0.1:${refusing.address().port}`;

  // What server.mjs does: `/api/*` is forwarded, everything else is a page.
  proxy = createListener((req, res) => {
    if (!req.url.startsWith("/api/")) {
      pages += 1;
      req.resume();
      req.on("end", () => {
        res.writeHead(200, { "content-type": "text/plain" });
        res.end("page");
      });
      return;
    }
    const origin = req.headers["x-stand-in"] === "refuse" ? refusingUrl : backendUrl;
    forwardApiRequest(req, res, { target: new URL(req.url, origin), headers: req.headers });
  });
  proxy.on("connection", (socket) => {
    proxyReads.push(new Promise((resolve) => socket.on("close", () => resolve(socket.bytesRead))));
  });
  await new Promise((resolve) => proxy.listen(0, "127.0.0.1", resolve));
});

afterAll(async () => {
  proxy.closeAllConnections();
  backend.closeAllConnections();
  for (const socket of refusingSockets) socket.destroy();
  await new Promise((resolve) => proxy.close(resolve));
  await new Promise((resolve) => backend.close(resolve));
  await new Promise((resolve) => refusing.close(resolve));
});

beforeEach(() => {
  asked = [];
  arrived = [];
  proxyReads = [];
  pages = 0;
});

/**
 * POST `size` declared bytes through the proxy with `Expect: 100-continue`. The body is written on
 * `100 Continue`, or after CLIENT_WAIT_MS without one, and not at all once an answer is in.
 * Resolves with the answer and when the client was told to continue (`null`: never).
 */
function upload(path, size, { headers = {} } = {}) {
  return new Promise((resolve, reject) => {
    const chunk = Buffer.alloc(64 * 1024);
    let written = 0;
    let sending = false;
    let continuedAt = null;
    let answered = false;
    const req = http.request(
      {
        hostname: "127.0.0.1",
        port: proxy.address().port,
        path,
        method: "POST",
        headers: {
          "content-type": "application/octet-stream",
          "content-length": String(size),
          expect: "100-continue",
          ...headers,
        },
      },
      (res) => {
        answered = true;
        clearTimeout(fallback);
        let body = "";
        res.setEncoding("utf8");
        res.on("data", (text) => {
          body += text;
        });
        res.on("end", () => {
          resolve({
            status: res.statusCode,
            body,
            continuedAt,
            contentType: res.headers["content-type"],
          });
          req.destroy();
        });
      },
    );
    // Writing into a connection the proxy has closed fails; the answer came before that.
    req.on("error", (err) => setTimeout(() => reject(err), 1000));
    const pump = () => {
      while (written < size && !req.destroyed && !answered) {
        const n = Math.min(chunk.length, size - written);
        written += n;
        if (!req.write(n === chunk.length ? chunk : chunk.subarray(0, n))) {
          req.once("drain", pump);
          return;
        }
      }
      if (!req.destroyed && !answered) req.end();
    };
    const send = () => {
      if (sending || answered) return;
      sending = true;
      pump();
    };
    req.on("continue", () => {
      continuedAt = performance.now();
      send();
    });
    const fallback = setTimeout(send, CLIENT_WAIT_MS);
    req.flushHeaders();
  });
}

describe("#1779 — the proxy says `100 Continue` only when the backend did", () => {
  it("answers an upload over the route's limit with 413 before the client is told to send", async () => {
    const { status, continuedAt } = await upload(RECEIPTS, 50 * MB);
    expect(status).toBe(413);
    expect(continuedAt).toBeNull();
    expect(arrived).toEqual([]);
    expect(await proxyReadBytes()).toBeLessThan(MB);
  });

  it("relays a refusal given without asking, and the client never sends the body", async () => {
    const { status, body, continuedAt } = await upload(IMPORT, 10 * MB, {
      headers: { "x-stand-in": "refuse" },
    });
    expect(status).toBe(401);
    expect(body).toBe(REFUSAL);
    expect(continuedAt).toBeNull();
    expect(await forwardedBytes()).toBe(0);
    expect(await proxyReadBytes()).toBeLessThan(MB);
  });

  it("passes the backend's `100 Continue` on, and not before the backend gave it", async () => {
    const { status, body, continuedAt } = await upload(RECEIPTS, 2 * MB);
    expect(status).toBe(201);
    expect(JSON.parse(body).bytes).toBe(2 * MB);
    expect(asked).toHaveLength(1);
    expect(continuedAt).not.toBeNull();
    expect(continuedAt).toBeGreaterThanOrEqual(asked[0]);
  });

  it("says nothing for a backend that never asks, and forwards what the client sends anyway", async () => {
    const { status, body, continuedAt } = await upload(RECEIPTS, 2 * MB, {
      headers: { "x-stand-in": "silent" },
    });
    expect(status).toBe(201);
    expect(JSON.parse(body).bytes).toBe(2 * MB);
    expect(continuedAt).toBeNull();
  });

  it("refuses the expectation with 417 outside /api/, where no backend decides", async () => {
    const { status, continuedAt, contentType } = await upload("/render/report-pdf", 2 * MB);
    expect(status).toBe(417);
    // Its text names its charset, as the proxy's own 502 does (#2113).
    expect(contentType).toBe("text/plain; charset=utf-8");
    expect(continuedAt).toBeNull();
    expect(pages).toBe(0);
  });
});
