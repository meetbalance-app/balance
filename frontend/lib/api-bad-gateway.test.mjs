/**
 * The `/api/*` proxy's own 502 says what its body is (#2031).
 *
 * When the backend cannot be reached, `forwardApiRequest` answers 502 itself, and that answer went
 * out with no Content-Type: a browser was left to guess what "Bad Gateway" was. These drive real
 * requests through the proxy at a port nothing listens on and read the answer the client gets.
 */
import http from "node:http";

import { afterAll, afterEach, beforeAll, describe, expect, it, vi } from "vitest";

import { forwardApiRequest } from "./proxy-headers.mjs";

let proxy;
let deadOrigin;

beforeAll(async () => {
  // A port that was free a moment ago and is closed again: nothing answers there.
  const probe = http.createServer();
  await new Promise((resolve) => probe.listen(0, "127.0.0.1", resolve));
  deadOrigin = `http://127.0.0.1:${probe.address().port}`;
  await new Promise((resolve) => probe.close(resolve));

  proxy = http.createServer((req, res) => {
    forwardApiRequest(req, res, { target: new URL(req.url, deadOrigin), headers: req.headers });
  });
  await new Promise((resolve) => proxy.listen(0, "127.0.0.1", resolve));
});

afterAll(async () => {
  proxy.closeAllConnections();
  await new Promise((resolve) => proxy.close(resolve));
});

function ask(method, body, path = "/api/v1/accounts") {
  return new Promise((resolve, reject) => {
    const req = http.request(
      {
        hostname: "127.0.0.1",
        port: proxy.address().port,
        path,
        method,
        headers: body ? { "content-type": "application/json", "content-length": body.length } : {},
      },
      (res) => {
        let text = "";
        res.setEncoding("utf8");
        res.on("data", (chunk) => (text += chunk));
        res.on("end", () => resolve({ status: res.statusCode, headers: res.headers, text }));
      },
    );
    req.on("error", reject);
    req.end(body);
  });
}

describe("#2031 — the proxy's 502 carries a Content-Type", () => {
  it("answers a read the backend never got with plain text in UTF-8", async () => {
    const answer = await ask("GET");
    expect(answer.status).toBe(502);
    expect(answer.headers["content-type"]).toBe("text/plain; charset=utf-8");
    expect(answer.text).toBe("Bad Gateway");
  });

  it("answers a write with a body the same way", async () => {
    const answer = await ask("POST", '{"name":"x"}');
    expect(answer.status).toBe(502);
    expect(answer.headers["content-type"]).toBe("text/plain; charset=utf-8");
  });
});

describe("#2113 — the proxy's 502 leaves a line in the frontend's journal", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("writes one warning with the method, the route and the error's code, and no name or query", async () => {
    const warn = vi.spyOn(console, "warn").mockImplementation(() => {});
    const answer = await ask(
      "GET",
      undefined,
      "/api/v1/counterparties/Jansen%20Bakkerij?q=Utrecht",
    );
    expect(answer.status).toBe(502);
    expect(warn).toHaveBeenCalledTimes(1);
    const line = warn.mock.calls[0].join(" ");
    expect(line).toContain("502");
    expect(line).toContain("GET /api/v1/counterparties");
    expect(line).toContain("ECONNREFUSED");
    expect(line).not.toMatch(/Jansen|Bakkerij|Utrecht|\?/);
  });
});

describe("#2154 — a backend that fails after the answer started leaves a line too", () => {
  let backend;
  let cutProxy;

  beforeAll(async () => {
    // Headers and the first part of the body, then the connection drops: a download cut short.
    // Under `/whole/` the whole body goes first, and only then the connection.
    backend = http.createServer((req, res) => {
      res.writeHead(200, {
        "content-type": "application/octet-stream",
        "content-length": "100000",
      });
      // The socket is taken from the request: `res.socket` is already null once the response
      // has finished and let go of it, which raced the `end` callback (#2306).
      const { socket } = req;
      if (req.url.includes("/whole/")) {
        res.end(Buffer.alloc(100000), () => socket.destroy());
        return;
      }
      res.write(Buffer.alloc(1000));
      setTimeout(() => socket.destroy(), 20);
    });
    await new Promise((resolve) => backend.listen(0, "127.0.0.1", resolve));
    const origin = `http://127.0.0.1:${backend.address().port}`;
    cutProxy = http.createServer((req, res) => {
      forwardApiRequest(req, res, { target: new URL(req.url, origin), headers: req.headers });
    });
    await new Promise((resolve) => cutProxy.listen(0, "127.0.0.1", resolve));
  });

  afterAll(async () => {
    cutProxy.closeAllConnections();
    backend.closeAllConnections();
    await new Promise((resolve) => cutProxy.close(resolve));
    await new Promise((resolve) => backend.close(resolve));
  });

  afterEach(() => {
    vi.restoreAllMocks();
  });

  /** What the visitor's download came to: cut off, complete, or still waiting after two seconds. */
  function download(path) {
    return new Promise((resolve) => {
      const waited = setTimeout(() => resolve("still waiting"), 2000);
      const req = http.get(
        { hostname: "127.0.0.1", port: cutProxy.address().port, path },
        (res) => {
          res.resume();
          res.on("end", () => resolve(res.complete ? "complete" : "cut off"));
          res.on("error", () => resolve("cut off"));
          res.on("close", () => resolve(res.complete ? "complete" : "cut off"));
        },
      );
      req.on("error", () => resolve("cut off"));
      req.on("close", () => clearTimeout(waited));
    });
  }

  it("cuts the visitor's answer off and writes one warning with the status, method, route and code", async () => {
    const warn = vi.spyOn(console, "warn").mockImplementation(() => {});

    const outcome = await download("/api/v1/attachments/Jansen%20Bakkerij/download?q=Utrecht");

    expect(warn).toHaveBeenCalledTimes(1);
    const line = warn.mock.calls[0].join(" ");
    expect(line).toContain("[proxy] 200 GET /api/v1/attachments");
    expect(line).toContain("ECONNRESET");
    expect(line).not.toMatch(/Jansen|Bakkerij|Utrecht|\?/);
    expect(outcome).toBe("cut off");
  });

  it("writes nothing for an answer given whole before the connection drops", async () => {
    const warn = vi.spyOn(console, "warn").mockImplementation(() => {});

    const outcome = await download("/api/v1/attachments/whole/download");

    expect(outcome).toBe("complete");
    expect(warn).not.toHaveBeenCalled();
  });
});
