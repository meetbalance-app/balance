/**
 * Regression tests for C49: the `/api/*` proxy in `server.mjs` must append the real socket
 * peer to `X-Forwarded-For` before forwarding.
 *
 * Why this matters: the backend resolves the client IP for the login rate limiter and the
 * login audit by walking `X-Forwarded-For` from the RIGHT and taking the first hop that is
 * not a trusted proxy (`backend/app/core/client_ip.py`, `auth.py::_client_ip`). The proxy is
 * always the loopback peer, so that walk only yields the genuine client if the proxy appends
 * what it actually observed. Forwarding the client's header verbatim let any LAN client forge
 * its rate-limit bucket; sending no header at all collapsed every client onto `127.0.0.1`,
 * turning the documented per-IP limit into one global bucket.
 *
 * These drive a real HTTP round trip through a proxy wired exactly like `server.mjs` wires it,
 * so the assertions cover what the backend actually receives on the wire.
 */
import { mkdtempSync, readFileSync, renameSync, utimesSync, writeFileSync } from "node:fs";
import http from "node:http";
import { tmpdir } from "node:os";
import { join } from "node:path";

import { afterAll, beforeAll, describe, expect, it, vi } from "vitest";

// Passes every read through, unless a test asks the next one to return an emptied file.
const fsHook = vi.hoisted(() => ({ emptyNextRead: false }));
vi.mock("node:fs", async (importOriginal) => {
  const fs = await importOriginal();
  return {
    ...fs,
    readFileSync: (...args) => {
      if (fsHook.emptyNextRead) {
        fsHook.emptyNextRead = false;
        return "";
      }
      return fs.readFileSync(...args);
    },
  };
});

import {
  backendEnvFile,
  buildForwardedHeaders,
  droppedHeaderLogger,
  parseTrustedProxies,
  trustedProxiesFile,
  trustedProxiesSource,
} from "./proxy-headers.mjs";

const ENV_LINES = JSON.parse(
  readFileSync(
    join(import.meta.dirname, "../../backend/tests/fixtures/trusted_proxy_env_lines.json"),
    "utf8",
  ),
).cases;

/**
 * Mirrors the backend's right-most-untrusted walk (`client_ip.py`). `trusted` is the
 * TRUSTED_PROXY_IPS set — in the default topology that is the frontend proxy itself.
 */
function resolveClientIp(forwarded, peer, trusted) {
  const hops = (forwarded ?? "")
    .split(",")
    .map((h) => h.trim())
    .filter(Boolean);
  for (let i = hops.length - 1; i >= 0; i -= 1) {
    if (!trusted.includes(hops[i])) return hops[i];
  }
  return peer;
}

let backend;
let proxy;
let received = [];
let dropped = [];

beforeAll(async () => {
  backend = http.createServer((req, res) => {
    received.push({
      xff: req.headers["x-forwarded-for"],
      xfh: req.headers["x-forwarded-host"],
      xfp: req.headers["x-forwarded-proto"],
      trust: req.headers["x-balance-trusted-proxies"],
      peer: req.socket.remoteAddress,
    });
    res.writeHead(200);
    res.end("ok");
  });
  await new Promise((resolve) => backend.listen(0, "127.0.0.1", resolve));

  // Wired exactly as server.mjs wires the /api/* branch.
  proxy = http.createServer((req, res) => {
    const target = new URL(req.url, `http://127.0.0.1:${backend.address().port}`);
    const proxyReq = http.request(
      {
        hostname: target.hostname,
        port: target.port,
        path: target.pathname,
        method: req.method,
        headers: buildForwardedHeaders(req.headers, req.socket?.remoteAddress, target.host, {
          // The default install: loopback is the only trusted peer, so 127.0.0.2 below is a LAN
          // visitor and 127.0.0.1 an on-box reverse proxy.
          trustedProxies: parseTrustedProxies("127.0.0.1,::1"),
          trustedProxiesRaw: "127.0.0.1,::1",
          dropped: (peer, name) => dropped.push({ peer, name }),
        }),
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
  await new Promise((resolve) => backend.close(resolve));
});

/**
 * Issue a request through the proxy from a specific loopback source address, so the proxy
 * observes genuinely different socket peers (127.0.0.1 vs 127.0.0.2 are both bindable).
 */
function callThroughProxy({ localAddress, forgedXff, forgedHost, forgedProto }) {
  return new Promise((resolve, reject) => {
    const req = http.request(
      {
        hostname: "127.0.0.1",
        port: proxy.address().port,
        path: "/api/v1/auth/login",
        method: "GET",
        localAddress,
        headers: {
          ...(forgedXff ? { "x-forwarded-for": forgedXff } : {}),
          ...(forgedHost ? { "x-forwarded-host": forgedHost } : {}),
          ...(forgedProto ? { "x-forwarded-proto": forgedProto } : {}),
        },
      },
      (res) => {
        res.resume();
        res.on("end", () => resolve(received[received.length - 1]));
      },
    );
    req.on("error", reject);
    req.end();
  });
}

describe("C49 — proxy appends the real peer to X-Forwarded-For", () => {
  it("appends the observed peer so a forged header cannot win the rate-limit bucket", async () => {
    // 127.0.0.2 stands in for a LAN client; 127.0.0.1 is the proxy, i.e. the only
    // address the backend trusts (TRUSTED_PROXY_IPS in the default topology).
    const seen = await callThroughProxy({ localAddress: "127.0.0.2", forgedXff: "1.2.3.4" });

    // The client's forged value must survive only to the LEFT of the appended peer.
    expect(seen.xff).toBe("1.2.3.4, 127.0.0.2");
    expect(seen.xff.split(",").pop().trim()).toBe("127.0.0.2");
    // So the backend resolves the observed peer, never the forged claim.
    expect(resolveClientIp(seen.xff, seen.peer, ["127.0.0.1"])).toBe("127.0.0.2");
    expect(resolveClientIp(seen.xff, seen.peer, ["127.0.0.1"])).not.toBe("1.2.3.4");
  });

  it("sets the header from the peer when the client sends none", async () => {
    const seen = await callThroughProxy({ localAddress: "127.0.0.2" });

    // The limiter-disabled failure mode: an absent or empty header makes every client
    // collapse onto the proxy's own loopback peer, i.e. one global bucket.
    expect(seen.xff).toBeDefined();
    expect(seen.xff.trim()).not.toBe("");
    expect(seen.xff).toBe("127.0.0.2");
  });

  it("keeps distinct peers in distinct buckets even when both forge the same header", async () => {
    const a = await callThroughProxy({ localAddress: "127.0.0.1", forgedXff: "9.9.9.9" });
    const b = await callThroughProxy({ localAddress: "127.0.0.2", forgedXff: "9.9.9.9" });

    const lastHop = (seen) => seen.xff.split(",").pop().trim();
    expect(lastHop(a)).toBe("127.0.0.1");
    expect(lastHop(b)).toBe("127.0.0.2");
    // Two forgers claiming one identity must still be rate-limited separately.
    expect(lastHop(a)).not.toBe(lastHop(b));
  });
});

/**
 * #1116 — the same rule for the two headers that name the visitor's HOST and SCHEME. The backend
 * derives the passkey RP ID from `X-Forwarded-Host` and the session cookie's `Secure` flag from
 * `X-Forwarded-Proto`, and its only peer is this proxy, which it trusts. So this proxy is where a
 * visitor's copy has to stop: from an untrusted peer the two headers say what the proxy observed
 * (the Host it was given, plain http); from a trusted upstream proxy they pass through as before,
 * because that upstream is the one that saw the real edge.
 */
describe("#1116 — X-Forwarded-Host and -Proto are the proxy's own observation unless the peer is trusted", () => {
  it("replaces a LAN visitor's X-Forwarded-Host with the Host it was actually given", async () => {
    const seen = await callThroughProxy({ localAddress: "127.0.0.2", forgedHost: "evil.example" });

    // What the backend derives the RP ID from: the address the browser addressed, never the claim.
    expect(seen.xfh).toBe(`127.0.0.1:${proxy.address().port}`);
    expect(seen.xfh).not.toContain("evil.example");
  });

  it("replaces a LAN visitor's X-Forwarded-Proto with the scheme it actually serves", async () => {
    const seen = await callThroughProxy({ localAddress: "127.0.0.2", forgedProto: "https" });

    // The cookie's Secure flag follows this. Plain http is what this listener speaks.
    expect(seen.xfp).toBe("http");
  });

  it("states both headers even when the visitor sent neither", async () => {
    const seen = await callThroughProxy({ localAddress: "127.0.0.2" });

    expect(seen.xfh).toBe(`127.0.0.1:${proxy.address().port}`);
    expect(seen.xfp).toBe("http");
  });

  it("passes a trusted upstream proxy's X-Forwarded-Host and -Proto through unchanged", async () => {
    // 127.0.0.1 is on the list: an on-box reverse proxy that terminated TLS for balance.example.
    const seen = await callThroughProxy({
      localAddress: "127.0.0.1",
      forgedHost: "balance.example",
      forgedProto: "https",
    });

    expect(seen.xfh).toBe("balance.example");
    expect(seen.xfp).toBe("https");
  });

  it("states its own observation for a trusted peer that sent neither header", async () => {
    // An on-box reverse proxy that preserves Host but sets no X-Forwarded-* (nginx without the
    // two proxy_set_header lines): before this, nothing was forwarded and the backend fell back
    // to the Host THIS proxy rewrote — 127.0.0.1:8000 — so the passkey RP ID became 127.0.0.1.
    const seen = await callThroughProxy({ localAddress: "127.0.0.1" });

    expect(seen.xfh).toBe(`127.0.0.1:${proxy.address().port}`);
    expect(seen.xfp).toBe("http");
  });

  it("tells the backend which list it applied, on every request it forwards", async () => {
    // The backend reads this header back in GET /system/config, so a save that reached one
    // reader and not the other is visible rather than assumed (the trusted-proxies screen).
    const seen = await callThroughProxy({ localAddress: "127.0.0.2" });
    expect(seen.trust).toBe("127.0.0.1,::1");
  });

  it("reports which header it dropped, from which peer, and nothing when nothing was sent", async () => {
    dropped = [];
    await callThroughProxy({ localAddress: "127.0.0.2", forgedHost: "evil.example" });
    await callThroughProxy({ localAddress: "127.0.0.2" });
    await callThroughProxy({ localAddress: "127.0.0.1", forgedHost: "balance.example" });

    // Once for the forged header; nothing for the bare request; nothing for the trusted peer.
    expect(dropped).toEqual([{ peer: "127.0.0.2", name: "x-forwarded-host" }]);
  });
});

describe("#1116 — the journal line says it once per peer and names the setting", () => {
  it("logs one line per (peer, header) and names TRUSTED_PROXY_IPS in it", () => {
    const lines = [];
    const report = droppedHeaderLogger((line) => lines.push(line));
    report("203.0.113.9", "x-forwarded-host");
    report("203.0.113.9", "x-forwarded-host");
    report("203.0.113.9", "x-forwarded-proto");
    report("203.0.113.10", "x-forwarded-host");

    expect(lines).toHaveLength(3);
    for (const line of lines) {
      expect(line).toContain("TRUSTED_PROXY_IPS");
      expect(line).toContain("backend/.env");
    }
    expect(lines[0]).toContain("203.0.113.9");
    expect(lines[0]).toContain("x-forwarded-host");
  });
});

describe("#1116 — parseTrustedProxies reads the backend's TRUSTED_PROXY_IPS shape", () => {
  it("takes addresses and CIDRs, IPv4 and IPv6, and skips what it cannot parse", () => {
    const list = parseTrustedProxies("127.0.0.1, ::1,203.0.113.0/24 , not-an-ip, 2001:db8::/32");
    expect(list.check("127.0.0.1")).toBe(true);
    expect(list.check("::1", "ipv6")).toBe(true);
    expect(list.check("203.0.113.40")).toBe(true);
    expect(list.check("2001:db8::9", "ipv6")).toBe(true);
    expect(list.check("198.51.100.1")).toBe(false);
  });

  it("an empty value trusts nobody — this proxy is the edge", () => {
    expect(parseTrustedProxies("")).toBeNull();
    expect(parseTrustedProxies("   ")).toBeNull();
  });

  it("never trusts a range of every address: a /0 written by hand is skipped, as the backend skips it (#1383)", () => {
    const warn = vi.spyOn(console, "warn").mockImplementation(() => {});
    try {
      expect(parseTrustedProxies("0.0.0.0/0")).toBeNull();
      expect(parseTrustedProxies("::/0")).toBeNull();
      const list = parseTrustedProxies("127.0.0.1, 0.0.0.0/0");
      expect(list.check("127.0.0.1")).toBe(true);
      expect(list.check("198.51.100.1")).toBe(false);
      expect(warn).toHaveBeenCalledWith(expect.stringContaining("would trust every address"));
    } finally {
      warn.mockRestore();
    }
  });
});

/**
 * THE LIST IS READ FROM THE FILE THE BACKEND WRITES, and re-read when that file moves. A save in
 * Settings → System lands in backend/.env; the backend clears its settings cache, and this is how
 * the proxy follows without a restart: one stat per forwarded request, a re-read when the inode,
 * size, mtime or ctime changed. A file without the line, or no file, falls back to the environment — the harness and a
 * container — and an environment value that is set but empty trusts nobody.
 */
describe("trusted-proxies screen — the proxy follows backend/.env without a restart", () => {
  const dir = mkdtempSync(join(tmpdir(), "proxy-trust-"));
  const envFile = join(dir, ".env");
  let tick = 1_700_000_000;
  const write = (text) => {
    writeFileSync(envFile, text);
    tick += 10;
    utimesSync(envFile, tick, tick); // a distinct mtime whatever the clock did
  };

  it("reads the line, and picks up a change on the next request", () => {
    write("SECRET_KEY=x\nTRUSTED_PROXY_IPS=127.0.0.1,::1\n");
    const source = trustedProxiesSource({ envFile, envValue: "" });
    expect(source.current().raw).toBe("127.0.0.1,::1");
    expect(source.current().list.check("198.51.100.7")).toBe(false);

    write("SECRET_KEY=x\nTRUSTED_PROXY_IPS=127.0.0.1,::1,198.51.100.7\n");
    expect(source.current().raw).toBe("127.0.0.1,::1,198.51.100.7");
    expect(source.current().list.check("198.51.100.7")).toBe(true);
  });

  it("reads a quoted value the way the backend writes one", () => {
    write('TRUSTED_PROXY_IPS="127.0.0.1, ::1"\n');
    expect(trustedProxiesSource({ envFile, envValue: "" }).current().raw).toBe("127.0.0.1, ::1");
  });

  it("reads a value with a long run of blanks in one pass, and still cuts a comment after one", () => {
    // 200,000 blanks took the old pattern about a minute (measured 12 s at 100,000): it tried the
    // run once from every blank in it.
    const blanks = " ".repeat(200_000);
    write(`TRUSTED_PROXY_IPS=127.0.0.1,::1${blanks}x\n`);
    expect(trustedProxiesSource({ envFile, envValue: "" }).current().raw).toBe(
      `127.0.0.1,::1${blanks}x`,
    );
    write(`TRUSTED_PROXY_IPS=127.0.0.1,::1${blanks}# note ${blanks}#\n`);
    expect(trustedProxiesSource({ envFile, envValue: "" }).current().raw).toBe("127.0.0.1,::1");
  });

  it("falls back to the environment when the file has no such line", () => {
    write("SECRET_KEY=x\n");
    const source = trustedProxiesSource({ envFile, envValue: "198.51.100.9" });
    expect(source.current().raw).toBe("198.51.100.9");
  });

  it("falls back to the environment when there is no file, and to nobody when that is empty", () => {
    const gone = trustedProxiesSource({ envFile: join(dir, "missing.env"), envValue: "" });
    expect(gone.current().raw).toBe("");
    expect(gone.current().list).toBeNull();
  });

  it("uses the backend's loopback default when neither the file nor the environment says", () => {
    write("SECRET_KEY=x\n");
    const source = trustedProxiesSource({ envFile, envValue: undefined });
    expect(source.current().raw).toBe("127.0.0.1,::1");
  });

  it("picks up a second save inside the same mtime tick, by its size or its inode", () => {
    write("TRUSTED_PROXY_IPS=127.0.0.1\n");
    const same = tick;
    const source = trustedProxiesSource({ envFile, envValue: "" });
    expect(source.current().raw).toBe("127.0.0.1");

    writeFileSync(envFile, "TRUSTED_PROXY_IPS=127.0.0.1,198.51.100.7\n");
    utimesSync(envFile, same, same);
    expect(source.current().raw).toBe("127.0.0.1,198.51.100.7");

    // The same size and mtime, written beside and renamed over: only the inode differs.
    const beside = join(dir, ".env.new");
    writeFileSync(beside, "TRUSTED_PROXY_IPS=127.0.0.1,198.51.100.8\n");
    utimesSync(beside, same, same);
    renameSync(beside, envFile);
    expect(source.current().raw).toBe("127.0.0.1,198.51.100.8");
  });

  it("keeps the last list while a save has emptied the file and not yet written it", () => {
    write("TRUSTED_PROXY_IPS=127.0.0.1\n");
    const source = trustedProxiesSource({ envFile, envValue: "127.0.0.1,198.51.100.0/24" });
    expect(source.current().raw).toBe("127.0.0.1");

    writeFileSync(envFile, ""); // the truncate of an in-place save
    expect(source.current().raw).toBe("127.0.0.1");
    expect(source.current().list.check("198.51.100.7")).toBe(false);

    write("TRUSTED_PROXY_IPS=::1\n");
    expect(source.current().raw).toBe("::1");
  });

  it("keeps the last list when the save empties the file between the stat and the read", () => {
    write("TRUSTED_PROXY_IPS=127.0.0.1\n");
    const source = trustedProxiesSource({ envFile, envValue: "127.0.0.1,198.51.100.0/24" });
    expect(source.current().raw).toBe("127.0.0.1");

    write("TRUSTED_PROXY_IPS=::1\n");
    fsHook.emptyNextRead = true; // the stat saw the old size, the read found the truncate
    expect(source.current().raw).toBe("127.0.0.1");
    expect(source.current().raw).toBe("::1"); // not pinned: the next request reads the write
  });

  it("trusts nobody, once and with a warning, when the file stays empty past the grace", () => {
    write("TRUSTED_PROXY_IPS=127.0.0.1\n");
    let clock = 0;
    const source = trustedProxiesSource({
      envFile,
      envValue: "127.0.0.1,198.51.100.0/24",
      now: () => clock,
    });
    expect(source.current().raw).toBe("127.0.0.1");
    const warn = vi.spyOn(console, "warn").mockImplementation(() => {});
    try {
      writeFileSync(envFile, "");
      expect(source.current().raw).toBe("127.0.0.1");
      clock = 2000;
      expect(source.current().raw).toBe("127.0.0.1");
      clock = 2001;
      expect(source.current().raw).toBe("");
      expect(source.current().list).toBeNull();
      expect(warn).toHaveBeenCalledTimes(1);
      expect(String(warn.mock.calls[0][0])).not.toContain("127.0.0.1");

      write("TRUSTED_PROXY_IPS=::1\n");
      expect(source.current().raw).toBe("::1");
      // A later truncate gets its own grace and its own warning.
      writeFileSync(envFile, "");
      expect(source.current().raw).toBe("::1");
      clock = 5000;
      expect(source.current().raw).toBe("");
      expect(warn).toHaveBeenCalledTimes(2);
    } finally {
      warn.mockRestore();
    }
  });

  it("falls back as usual when the file is empty before any list was read", () => {
    write("");
    const source = trustedProxiesSource({ envFile, envValue: "198.51.100.9" });
    expect(source.current().raw).toBe("198.51.100.9");
  });

  it("does not read the file at all when no path is given", () => {
    const source = trustedProxiesSource({ envFile: "", envValue: "" });
    expect(source.current().raw).toBe("");
  });

  // The value each text gives, as the backend's own reader takes it: one list, walked by the
  // backend's suite too (#2241). Null sets nothing, so the default stands here.
  it.each(ENV_LINES.map((c) => [c.text, c.value]))(
    "reads %j as the backend does: %j",
    (text, value) => {
      write(text);
      const source = trustedProxiesSource({ envFile, envValue: undefined });
      expect(source.current().raw).toBe(value ?? "127.0.0.1,::1");
    },
  );
});

describe("backendEnvFile — the proxy reads the file the backend writes (#1383)", () => {
  const has =
    (...paths) =>
    (p) =>
      paths.includes(p);

  it("finds backend/.env three levels up, where the production unit starts the bundle", () => {
    expect(
      backendEnvFile("/opt/balance/frontend/.next/standalone", has("/opt/balance/backend/.env")),
    ).toBe("/opt/balance/backend/.env");
  });

  it("finds it one level up in development", () => {
    expect(backendEnvFile("/opt/balance/frontend", has("/opt/balance/backend/.env"))).toBe(
      "/opt/balance/backend/.env",
    );
  });

  it("falls back to the development path when there is none", () => {
    expect(backendEnvFile("/srv/x/frontend", has())).toBe("/srv/x/backend/.env");
  });
});

describe("trustedProxiesFile — the frontend reads its own file, never backend/.env (#1765)", () => {
  const nothing = () => false;

  it("reads the file the unit names in BALANCE_FRONTEND_ENV_FILE", () => {
    expect(
      trustedProxiesFile(
        {
          BALANCE_FRONTEND_ENV_FILE: "/opt/balance/backend/.env.frontend",
          BALANCE_ENV_FILE: "/opt/balance/backend/.env",
        },
        "/opt/balance/frontend/.next/standalone",
        nothing,
      ),
    ).toBe("/opt/balance/backend/.env.frontend");
  });

  it("follows BALANCE_ENV_FILE where no frontend file is named, as the harness sets it", () => {
    expect(
      trustedProxiesFile({ BALANCE_ENV_FILE: "/tmp/e2e/.env" }, "/srv/x/frontend", nothing),
    ).toBe("/tmp/e2e/.env");
  });

  it("finds backend/.env in development, where neither is set", () => {
    expect(trustedProxiesFile({}, "/srv/x/frontend", nothing)).toBe("/srv/x/backend/.env");
  });
});

describe("the scheme this proxy observed (#1764)", () => {
  const trusted = parseTrustedProxies("127.0.0.1,::1");

  it("tells the backend https when the visitor's connection was TLS, whatever the visitor claimed", () => {
    const out = buildForwardedHeaders(
      { host: "box.local:3000", "x-forwarded-proto": "http" },
      "192.0.2.50",
      "127.0.0.1:8000",
      { trustedProxies: trusted, proto: "https" },
    );
    expect(out["x-forwarded-proto"]).toBe("https");
    expect(out["x-forwarded-host"]).toBe("box.local:3000");
  });

  it("still says http for a plain-HTTP connection", () => {
    const out = buildForwardedHeaders({ host: "127.0.0.1:3000" }, "127.0.0.1", "127.0.0.1:8000", {
      trustedProxies: null,
      proto: "http",
    });
    expect(out["x-forwarded-proto"]).toBe("http");
  });

  it("keeps a trusted proxy's own scheme, and falls back to what was observed", () => {
    const fromProxy = buildForwardedHeaders(
      { host: "b.example", "x-forwarded-proto": "https" },
      "127.0.0.1",
      "127.0.0.1:8000",
      { trustedProxies: trusted, proto: "http" },
    );
    expect(fromProxy["x-forwarded-proto"]).toBe("https");
    const silent = buildForwardedHeaders({ host: "b.example" }, "127.0.0.1", "127.0.0.1:8000", {
      trustedProxies: trusted,
      proto: "https",
    });
    expect(silent["x-forwarded-proto"]).toBe("https");
  });
});
