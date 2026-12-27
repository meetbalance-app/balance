/**
 * The dashboard's listener with local TLS on (#1764): one port, three answers.
 *
 * A connection that opens with a TLS handshake gets HTTPS with the installation's certificate. A
 * plain-HTTP one from loopback or a trusted proxy is served as before — the backend's PDF renderer,
 * the demo, the smoke checks and an on-box reverse proxy all speak plain HTTP to 127.0.0.1:3000.
 * Every other plain-HTTP connection is sent to HTTPS. These drive real sockets against a real
 * certificate made by `scripts/local_tls.sh`, the tool the installer runs.
 */
import { execFileSync } from "node:child_process";
import { mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import http from "node:http";
import https from "node:https";
import { tmpdir } from "node:os";
import { join } from "node:path";

import { afterAll, beforeAll, describe, expect, it } from "vitest";

import { parseTrustedProxies } from "./proxy-headers.mjs";
import {
  createDashboardServer,
  httpsRedirect,
  plainHttpServed,
  tlsSettings,
} from "./tls-listener.mjs";

const NAME = "balance-test.local";
const dir = mkdtempSync(join(tmpdir(), "balance-tls-"));
const tlsDir = join(dir, "tls");

let server;
let port;
let servePlain = true;

function get(options, transport = http) {
  return new Promise((resolve, reject) => {
    // A fresh connection each time: the first byte of a connection decides its route.
    const req = transport.request({ host: "127.0.0.1", port, agent: false, ...options }, (res) => {
      let body = "";
      res.on("data", (chunk) => (body += chunk));
      res.on("end", () => resolve({ status: res.statusCode, headers: res.headers, body, res }));
    });
    req.on("error", reject);
    req.end();
  });
}

beforeAll(async () => {
  execFileSync(
    "bash",
    [
      join(import.meta.dirname, "..", "..", "scripts", "local_tls.sh"),
      "ensure",
      "--dir",
      tlsDir,
      "--name",
      NAME,
      "--ip",
      "127.0.0.1",
    ],
    { stdio: "pipe" },
  );
  const tls = tlsSettings({
    TLS_CERT_FILE: join(tlsDir, "server.crt"),
    TLS_KEY_FILE: join(tlsDir, "server.key"),
  });
  server = createDashboardServer({
    tls,
    plainServed: () => servePlain,
    onRequest: (req, res) => {
      res.writeHead(200, { "content-type": "application/json" });
      res.end(JSON.stringify({ encrypted: Boolean(req.socket.encrypted), url: req.url }));
    },
  });
  await new Promise((resolve) => server.listen(0, "127.0.0.1", resolve));
  port = server.address().port;
});

afterAll(async () => {
  await new Promise((resolve) => server.close(resolve));
  rmSync(dir, { recursive: true, force: true });
});

describe("one port, three answers", () => {
  it("answers a TLS handshake with the installation's certificate", async () => {
    const res = await get(
      { path: "/x", servername: NAME, ca: readFileSync(join(tlsDir, "ca.crt")) },
      https,
    );
    expect(res.status).toBe(200);
    expect(JSON.parse(res.body)).toEqual({ encrypted: true, url: "/x" });
    const cert = res.res.socket.getPeerCertificate();
    expect(cert.subjectaltname).toContain(`DNS:${NAME}`);
  });

  it("is refused by a client that does not trust the authority", async () => {
    await expect(get({ path: "/", servername: NAME }, https)).rejects.toThrow(/certificate/i);
  });

  it("serves plain HTTP to loopback and trusted proxies, as before", async () => {
    servePlain = true;
    const res = await get({ path: "/api/v1/auth/status" });
    expect(res.status).toBe(200);
    expect(JSON.parse(res.body)).toEqual({ encrypted: false, url: "/api/v1/auth/status" });
  });

  it("sends every other plain-HTTP visitor to HTTPS on the same host and path", async () => {
    servePlain = false;
    const res = await get({ path: "/settings?tab=a", headers: { host: `${NAME}:3000` } });
    servePlain = true;
    expect(res.status).toBe(308);
    expect(res.headers.location).toBe(`https://${NAME}:3000/settings?tab=a`);
  });
});

/**
 * A request that waits for `100 Continue` before it sends its body, and what it was told: whether
 * it was invited to send, and the final answer.
 */
function askToSend(options, transport = http) {
  return new Promise((resolve, reject) => {
    let continued = false;
    const req = transport.request(
      {
        host: "127.0.0.1",
        port: options.port ?? port,
        agent: false,
        method: "POST",
        ...options,
        headers: { expect: "100-continue", "content-length": "5", ...options.headers },
      },
      (res) => {
        res.resume();
        res.on("end", () => {
          resolve({ status: res.statusCode, continued, headers: res.headers });
          req.destroy();
        });
      },
    );
    req.on("continue", () => {
      continued = true;
      req.end("hello");
    });
    req.on("error", reject);
  });
}

describe("a client that waits for `100 Continue` is answered by the listener's own rule (#1779)", () => {
  it("over HTTPS: outside /api/ nothing decides about a body, so it is refused, never invited", async () => {
    const res = await askToSend(
      { path: "/x", servername: NAME, ca: readFileSync(join(tlsDir, "ca.crt")) },
      https,
    );
    expect(res).toMatchObject({ status: 417, continued: false });
  });

  it("over plain HTTP from loopback, the same", async () => {
    servePlain = true;
    const res = await askToSend({ path: "/x" });
    expect(res).toMatchObject({ status: 417, continued: false });
  });

  it("over plain HTTP from anyone else: the redirect, and no invitation to send the body here", async () => {
    servePlain = false;
    const res = await askToSend({ path: "/api/v1/x", headers: { host: `${NAME}:3000` } });
    servePlain = true;
    expect(res).toMatchObject({ status: 308, continued: false });
    expect(res.headers.location).toBe(`https://${NAME}:3000/api/v1/x`);
  });

  it("with local TLS off, the plain listener it always was", async () => {
    const off = createDashboardServer({
      tls: null,
      plainServed: () => true,
      onRequest: (_req, res) => res.end("page"),
    });
    await new Promise((resolve) => off.listen(0, "127.0.0.1", resolve));
    try {
      const res = await askToSend({ path: "/x", port: off.address().port });
      expect(res).toMatchObject({ status: 417, continued: false });
    } finally {
      await new Promise((resolve) => off.close(resolve));
    }
  });
});

describe("a request whose headers never finish is closed on every route", () => {
  /* Node enforces `headersTimeout` from a check it starts when an HTTP server LISTENS. The three
     routes are handed their connections and never listen themselves, so they are started with the
     port's own listener. Short timeouts here; the defaults (60 s, checked every 30 s) apply on a box. */
  const quick = { headersTimeout: 300, requestTimeout: 600, connectionsCheckingInterval: 100 };
  let timed;
  let timedPort;

  beforeAll(async () => {
    timed = createDashboardServer({
      tls: tlsSettings({
        TLS_CERT_FILE: join(tlsDir, "server.crt"),
        TLS_KEY_FILE: join(tlsDir, "server.key"),
      }),
      plainServed: () => servePlain,
      onRequest: (_req, res) => res.end("page"),
      serverOptions: quick,
    });
    await new Promise((resolve) => timed.listen(0, "127.0.0.1", resolve));
    timedPort = timed.address().port;
  });

  afterAll(() => new Promise((resolve) => timed.close(resolve)));

  /** Open a connection, send half a request, and say how long the server kept it open. */
  function halfRequest(open) {
    return new Promise((resolve) => {
      const started = Date.now();
      const socket = open();
      const give = () => socket.write("GET / HTTP/1.1\r\nHost: x\r\n");
      socket.once(socket.encrypted === undefined ? "connect" : "secureConnect", give);
      socket.on("error", () => {});
      socket.on("close", () => resolve(Date.now() - started));
      setTimeout(() => {
        socket.destroy();
        resolve(Infinity);
      }, 5_000);
    });
  }

  it("over HTTPS", async () => {
    const tls = await import("node:tls");
    const held = await halfRequest(() =>
      tls.connect({
        host: "127.0.0.1",
        port: timedPort,
        servername: NAME,
        ca: readFileSync(join(tlsDir, "ca.crt")),
      }),
    );
    expect(held).toBeLessThan(3_000);
  });

  it("over plain HTTP from loopback, and from anyone else", async () => {
    const net = await import("node:net");
    for (const plain of [true, false]) {
      servePlain = plain;
      const held = await halfRequest(() => net.connect({ host: "127.0.0.1", port: timedPort }));
      servePlain = true;
      expect(held, plain ? "the served route" : "the redirect").toBeLessThan(3_000);
    }
  });
});

describe("httpsRedirect", () => {
  function redirectFor(host) {
    const out = {};
    httpsRedirect(
      { headers: { host }, url: "/p" },
      {
        writeHead: (status, headers) => Object.assign(out, { status, headers }),
        end: () => {},
      },
    );
    return out;
  }

  it("keeps a host with a port and a bracketed IPv6 host", () => {
    expect(redirectFor("box.local:3000").headers.location).toBe("https://box.local:3000/p");
    expect(redirectFor("[fd00::1]:3000").headers.location).toBe("https://[fd00::1]:3000/p");
  });

  it("refuses a Host that is not a host", () => {
    expect(redirectFor("evil.example/x").status).toBe(400);
    expect(redirectFor("").status).toBe(400);
    expect(redirectFor("a b").status).toBe(400);
  });
});

describe("plainHttpServed", () => {
  const list = parseTrustedProxies("127.0.0.1,::1,192.0.2.7");

  it("serves loopback in every spelling", () => {
    for (const peer of ["127.0.0.1", "127.0.0.9", "::1", "::ffff:127.0.0.1"]) {
      expect(plainHttpServed(peer, null)).toBe(true);
    }
  });

  it("serves a trusted proxy and nobody else on the LAN", () => {
    expect(plainHttpServed("192.0.2.7", list)).toBe(true);
    expect(plainHttpServed("::ffff:192.0.2.7", list)).toBe(true);
    expect(plainHttpServed("192.0.2.8", list)).toBe(false);
    expect(plainHttpServed(undefined, list)).toBe(false);
  });
});

describe("tlsSettings", () => {
  it("is off when neither file is named — local TLS switched off, or an older install", () => {
    expect(tlsSettings({})).toBeNull();
    expect(tlsSettings({ TLS_CERT_FILE: "", TLS_KEY_FILE: " " })).toBeNull();
  });

  it("refuses half a setting rather than serving plain HTTP where HTTPS was asked for", () => {
    expect(() => tlsSettings({ TLS_CERT_FILE: join(tlsDir, "server.crt") })).toThrow(
      /TLS_KEY_FILE/,
    );
  });

  it("names the file it cannot read", () => {
    const missing = join(dir, "nope.pem");
    expect(() => tlsSettings({ TLS_CERT_FILE: missing, TLS_KEY_FILE: missing })).toThrow(missing);
  });

  it("reads the authority for its download when one is named", () => {
    const ca = join(tlsDir, "ca.crt");
    const settings = tlsSettings({
      TLS_CERT_FILE: join(tlsDir, "server.crt"),
      TLS_KEY_FILE: join(tlsDir, "server.key"),
      TLS_CA_FILE: ca,
    });
    expect(settings.ca.toString()).toContain("BEGIN CERTIFICATE");
  });

  // THE DOWNLOAD IS ONE PUBLIC CERTIFICATE (#1998). Whatever TLS_CA_FILE named was handed to anyone
  // who asked for /balance-local-ca.crt, unauthenticated: a PEM holding the authority's key with its
  // certificate gave the key away. The file is read now, and refused unless it holds exactly one
  // certificate and no key; the start then fails and says why, as it does for a file it cannot read.
  describe("TLS_CA_FILE", () => {
    const pem = (name) => readFileSync(join(tlsDir, name), "utf8");
    const settingsWith = (content) => {
      const file = join(dir, `ca-${Math.random().toString(36).slice(2)}.pem`);
      writeFileSync(file, content);
      return () =>
        tlsSettings({
          TLS_CERT_FILE: join(tlsDir, "server.crt"),
          TLS_KEY_FILE: join(tlsDir, "server.key"),
          TLS_CA_FILE: file,
        });
    };

    it("refuses a file that holds a private key beside the certificate", () => {
      expect(settingsWith(pem("ca.crt") + pem("ca.key"))).toThrow(/TLS_CA_FILE.*key/);
      expect(settingsWith(pem("ca.key") + pem("ca.crt"))).toThrow(/TLS_CA_FILE.*key/);
    });

    it("refuses a file that holds more than one certificate", () => {
      expect(settingsWith(pem("ca.crt") + pem("server.crt"))).toThrow(/TLS_CA_FILE.*one/);
    });

    it("refuses a file that holds no certificate", () => {
      expect(settingsWith(pem("server.key"))).toThrow(/TLS_CA_FILE/);
      expect(settingsWith("not a certificate\n")).toThrow(/TLS_CA_FILE/);
    });

    it("hands out the one certificate and nothing else in the file", () => {
      const settings = settingsWith(`a note above it\n${pem("ca.crt")}`)();
      expect(settings.ca.toString().trim()).toBe(pem("ca.crt").trim());
    });
  });
});
