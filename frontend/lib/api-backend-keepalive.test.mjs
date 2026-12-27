/**
 * The `/api/*` proxy closes an idle connection to the backend before the backend does.
 *
 * uvicorn closes a keep-alive connection after 5 s idle and says nothing about it in its answer;
 * with Node's global agent the proxy kept the socket for 5 s too, and a request about 5 s after
 * the one before was written on a socket uvicorn was closing: ECONNRESET, a 502 from a healthy
 * backend (the install test, 20 October 2026). The backend here behaves as uvicorn does: HTTP/1.1
 * keep-alive, no `Keep-Alive` header, an idle connection closed after 5 s.
 */
import http from "node:http";
import net from "node:net";

import { afterAll, beforeAll, describe, expect, it } from "vitest";

import { BACKEND_IDLE_MS, forwardApiRequest } from "./proxy-headers.mjs";

const UVICORN_KEEP_ALIVE_MS = 5_000;

let backend;
let proxy;
let delayMs = 0;
const connections = [];

beforeAll(async () => {
  backend = net.createServer((socket) => {
    const conn = { closedBy: null, opened: Date.now(), lastAnswer: 0, closedAt: 0 };
    connections.push(conn);
    let idle;
    const armIdle = () => {
      clearTimeout(idle);
      idle = setTimeout(() => {
        conn.closedBy ??= "backend";
        socket.destroy();
      }, UVICORN_KEEP_ALIVE_MS);
    };
    socket.on("data", () => {
      clearTimeout(idle);
      setTimeout(() => {
        socket.write(
          "HTTP/1.1 200 OK\r\ncontent-type: application/json\r\ncontent-length: 2\r\n\r\n{}",
        );
        conn.lastAnswer = Date.now();
        armIdle();
      }, delayMs);
    });
    socket.on("end", () => {
      conn.closedBy ??= "proxy";
      conn.closedAt = Date.now();
      clearTimeout(idle);
      socket.end();
    });
    socket.on("error", () => {});
  });
  await new Promise((resolve) => backend.listen(0, "127.0.0.1", resolve));
  const origin = `http://127.0.0.1:${backend.address().port}`;
  proxy = http.createServer((req, res) => {
    forwardApiRequest(req, res, { target: new URL(req.url, origin), headers: {} });
  });
  await new Promise((resolve) => proxy.listen(0, "127.0.0.1", resolve));
});

afterAll(async () => {
  proxy.closeAllConnections();
  await new Promise((resolve) => proxy.close(resolve));
  await new Promise((resolve) => backend.close(resolve));
});

function ask() {
  return new Promise((resolve, reject) => {
    const req = http.get(
      {
        hostname: "127.0.0.1",
        port: proxy.address().port,
        path: "/api/v1/auth/status",
        agent: false,
      },
      (res) => {
        res.resume();
        res.on("end", () => resolve(res.statusCode));
      },
    );
    req.on("error", reject);
  });
}

async function waitFor(check, ms) {
  const until = Date.now() + ms;
  while (!check() && Date.now() < until) await new Promise((resolve) => setTimeout(resolve, 50));
}

describe("the proxy's connections to the backend", () => {
  it("lets go of an idle one before uvicorn would, and reuses it until then", async () => {
    expect(BACKEND_IDLE_MS).toBeLessThan(UVICORN_KEEP_ALIVE_MS);
    connections.length = 0;
    expect(await ask()).toBe(200);
    expect(await ask()).toBe(200);
    expect(connections).toHaveLength(1);
    await waitFor(() => connections[0].closedBy, UVICORN_KEEP_ALIVE_MS + 1_000);
    expect(connections[0].closedBy).toBe("proxy");
    expect(connections[0].closedAt - connections[0].lastAnswer).toBeLessThan(UVICORN_KEEP_ALIVE_MS);
  }, 10_000);

  it("still waits for an answer slower than the idle window", async () => {
    connections.length = 0;
    delayMs = BACKEND_IDLE_MS + 300;
    try {
      expect(await ask()).toBe(200);
    } finally {
      delayMs = 0;
    }
  }, 10_000);
});
