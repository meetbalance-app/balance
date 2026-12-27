/**
 * Header construction and forwarding for the `/api/*` proxy in `server.mjs`.
 *
 * Extracted so the forwarding rules can be tested without booting Next.js
 * (`server.mjs` prepares a real Next app at module scope and is therefore not importable).
 */
import { existsSync, readFileSync, statSync } from "node:fs";
import http from "node:http";
import https from "node:https";
import { dirname, join } from "node:path";
import { BlockList, isIP } from "node:net";

/**
 * The backend's own default for TRUSTED_PROXY_IPS (`backend/app/core/config.py`): loopback only.
 * One line in backend/.env, two readers — the backend copies it into the frontend's own file
 * (`backend/.env.frontend`, #1765), which is what this proxy reads in production.
 */
const DEFAULT_TRUSTED_PROXY_IPS = "127.0.0.1,::1";
// How long an emptied env file keeps the last trust list: one save's truncate-to-write gap.
const EMPTY_GRACE_MS = 2000;

/**
 * How long the proxy keeps an idle connection to the backend open for the next request.
 *
 * uvicorn closes a keep-alive connection that has been idle for 5 s (`--timeout-keep-alive`, its
 * default, which `balance.service` keeps) and sends no `Keep-Alive: timeout=` hint. Node's global
 * agent keeps an idle socket for 5 s as well, so a request that came about 5 s after the one
 * before was written on a socket uvicorn was closing at that same moment: the backend reset it,
 * and the visitor got a 502 "backend unreachable (ECONNRESET)" from a healthy backend (the install
 * test, 20 October 2026: the smoke check's last call, then the spec's first one 5 s later). The
 * proxy lets go a second before uvicorn does, the margin Node keeps itself under a server's hint.
 */
export const BACKEND_IDLE_MS = 4_000;

/** The proxy's connections to the backend: kept alive, and closed by this side first. */
const backendAgent = new http.Agent({
  keepAlive: true,
  scheduling: "lifo",
  timeout: BACKEND_IDLE_MS,
});

/**
 * Parse the backend's TRUSTED_PROXY_IPS shape — comma-separated addresses and CIDRs, IPv4 or
 * IPv6, unparsable entries and a range of every address skipped, exactly as
 * `client_ip.py::_parse_trusted_proxies` reads it (#2019: `trusted-proxy-entries.test.mjs` walks
 * the backend's own list of cases through this reader).
 *
 * @param {string | undefined} raw
 * @returns {BlockList | null} `null` when nothing is trusted: this proxy is the edge.
 */
export function parseTrustedProxies(raw) {
  const list = new BlockList();
  let any = false;
  for (const part of (raw ?? "").split(",")) {
    const entry = part.trim();
    if (!entry) continue;
    const [addr, prefix, ...more] = entry.split("/");
    const family = isIP(addr);
    if (!family || more.length > 0) continue;
    const type = family === 6 ? "ipv6" : "ipv4";
    if (prefix === undefined) {
      list.addAddress(addr, type);
    } else {
      const bits = prefixLength(prefix, family);
      if (bits === null) continue;
      if (trustsEveryAddress(addr, bits, type)) {
        // A RANGE OF EVERY ADDRESS IS NEVER A PROXY (#1383), as the backend reads it too. Settings
        // refuses one on save; one written into backend/.env by hand reached this edge unchecked
        // and let every visitor name their own address and host.
        // The message names no value: it comes from the environment, and a log line carries none.
        console.warn(
          "TRUSTED_PROXY_IPS: a /0 range, or an IPv6 range holding ::ffff:0:0/96, would trust " +
            "every address; it is ignored.",
        );
        continue;
      }
      list.addSubnet(addr, bits, type);
    }
    any = true;
  }
  return any ? list : null;
}

/**
 * The prefix length Python's `ipaddress` reads after the slash, or `null` where it refuses one:
 * ASCII digits up to the family's width — `Number()` also took `8.0`, `0x8`, ` 8` and `1e1` — or,
 * for IPv4, a dotted netmask, else a hostmask.
 *
 * @param {string} prefix
 * @param {number} family 4 or 6
 * @returns {number | null}
 */
function prefixLength(prefix, family) {
  if (/^[0-9]+$/.test(prefix)) {
    const bits = Number(prefix);
    return bits <= (family === 6 ? 128 : 32) ? bits : null;
  }
  if (family !== 4 || isIP(prefix) !== 4) return null;
  const mask = prefix
    .split(".")
    .map((octet) => Number(octet).toString(2).padStart(8, "0"))
    .join("");
  if (/^1*0*$/.test(mask)) return `${mask}0`.indexOf("0");
  if (/^0*1*$/.test(mask)) return `${mask}1`.indexOf("1");
  return null;
}

/**
 * A range of every address, judged by what it trusts as `client_ip.py::trusts_every_address`
 * judges it (#2019): a `/0`, or an IPv6 range holding the IPv4-mapped block, which a BlockList
 * reads as every IPv4 address.
 *
 * @param {string} addr
 * @param {number} bits
 * @param {"ipv4" | "ipv6"} type
 */
function trustsEveryAddress(addr, bits, type) {
  if (bits === 0) return true;
  if (type !== "ipv6" || bits > 96) return false;
  const range = new BlockList();
  range.addSubnet(addr, bits, type);
  return range.check("::ffff:0:0", "ipv6");
}

/**
 * @param {string | undefined} remoteAddress the socket peer (`::ffff:` IPv4-mapped forms included)
 * @param {BlockList | null} trustedProxies
 */
export function isTrustedPeer(remoteAddress, trustedProxies) {
  if (!remoteAddress || !trustedProxies) return false;
  const addr = remoteAddress.startsWith("::ffff:") ? remoteAddress.slice(7) : remoteAddress;
  const family = isIP(addr);
  if (!family) return false;
  return trustedProxies.check(addr, family === 6 ? "ipv6" : "ipv4");
}

/**
 * The `dropped` callback for `server.mjs`: one line per (peer, header) for the life of the
 * process, naming the setting — a self-hoster whose own TLS proxy is not on the list sees the
 * proxy's forwarded headers replaced (passkeys bound to the internal address, the session cookie
 * without `Secure`), and this line in the journal is what tells them which value to set.
 *
 * @param {(line: string) => void} log
 */
export function droppedHeaderLogger(log) {
  const seen = new Set();
  return (peer, name) => {
    const key = `${peer} ${name}`;
    if (seen.has(key)) return;
    seen.add(key);
    log(
      `[proxy] replaced a ${name} header sent by ${peer || "an unknown peer"} with what this ` +
        "proxy observed — if that peer is your reverse proxy, add its IP to TRUSTED_PROXY_IPS " +
        "in backend/.env and restart balance-frontend.service",
    );
  };
}

/**
 * The header on which this proxy tells the backend which list it is applying, on every request
 * it forwards. `GET /system/config` reads it back and reports `trusted_proxy_ips_in_sync`, so a
 * save that reached the backend and not this proxy is seen, not assumed (the trusted-proxies
 * screen). Loopback hop only; a visitor cannot reach the backend port to send their own.
 */
const TRUST_HEADER = "x-balance-trusted-proxies";

// A `.env` line as the backend reads it (python-dotenv, then pydantic-settings in any case, #2241):
// an optional `export`, a key bare or in single quotes, blanks around `=`; no `=` sets nothing.
// A blank and then `#` after the `=` is an empty value and a comment (python-dotenv 1.2.4, #2365).
const BLANK = "[^\\S\\r\\n\\ufeff]";
const ENV_LINE = new RegExp(
  `^${BLANK}*(?:export${BLANK}+)?('[^']+'|[^=#\\s]+)${BLANK}*(?:=(${BLANK}*)(.*)|(?:#.*)?)$`,
  "s",
);
const QUOTED = new RegExp(
  `^(?:'((?:\\\\.|[^'\\\\])*)'|"((?:\\\\.|[^"\\\\])*)")${BLANK}*(?:#.*)?$`,
  "s",
);
const ESCAPED = { a: "\x07", b: "\b", f: "\f", n: "\n", r: "\r", t: "\t", v: "\v" };

/**
 * The value `.env`'s text gives TRUSTED_PROXY_IPS: the last line that sets it wins; null when none
 * does, or the last is the bare name. A line python-dotenv cannot parse (a quote left open, text
 * after the closing one) is skipped, as it skips it. A quoted value over several lines, which no
 * writer of the file makes (`core/env_lines.py`), is not read here.
 *
 * @param {string} text
 * @returns {string | null}
 */
function trustedProxiesFromEnvText(text) {
  let value = null;
  for (const line of text.replace(/^\ufeff/, "").split(/\r\n|\r|\n/)) {
    const binding = ENV_LINE.exec(line);
    if (!binding || binding[1].replace(/^'(.*)'$/s, "$1").toLowerCase() !== "trusted_proxy_ips") {
      continue;
    }
    const raw = binding[3];
    if (raw === undefined) {
      value = null;
    } else if (binding[2] && raw[0] === "#") {
      value = "";
    } else if (raw[0] === "'" || raw[0] === '"') {
      const quoted = QUOTED.exec(raw);
      if (!quoted) continue;
      value =
        quoted[1] !== undefined
          ? quoted[1].replace(/\\([\\'])/g, "$1")
          : quoted[2].replace(/\\([\\'"abfnrtv])/g, (_, c) => ESCAPED[c] ?? c);
    } else {
      // Only from the first blank of a run, so a long run of blanks is scanned once, not once
      // per blank in it.
      value = raw.replace(/(?<!\s)\s+#.*/s, "").trimEnd();
    }
  }
  return value;
}

/**
 * The list, read from the file the backend writes and re-read when that file moves — one `stat`
 * per forwarded request, a re-read when its inode, size, mtime or ctime changed (two saves inside
 * one mtime tick still differ in ctime or size). A read that finds no trust line is not kept. An
 * empty file — an in-place save caught between its truncate and its write, by the `stat` or by
 * the read after it — keeps the last list read for `EMPTY_GRACE_MS`, so that save neither falls
 * back to a stale list nor pins one until the file moves again; a file still empty after that
 * trusts nobody until it holds a list again — the safe side while the two may disagree. The
 * grace runs on a monotonic clock, so a wall clock stepped back cannot stretch it. That is
 * how a save in Settings → System reaches this proxy without a restart: the backend clears its
 * settings cache, this follows the file. Precedence: the file's line when the file has one; else
 * the environment (the harness and a container, which have no file or pin a value); else the
 * backend's own default. An environment value that is set but empty trusts nobody.
 *
 * @param {{ envFile?: string, envValue?: string, defaultValue?: string,
 *   now?: () => number }} options
 * @returns {{ current(): { raw: string, list: BlockList | null } }}
 */
export function trustedProxiesSource({
  envFile,
  envValue,
  defaultValue = DEFAULT_TRUSTED_PROXY_IPS,
  now = () => performance.now(),
}) {
  let seen = null;
  let fileValue = null;
  let emptySince = null;
  let warnedEmpty = false;
  let raw = null;
  let list = null;
  return {
    current() {
      let value = null;
      if (envFile) {
        try {
          const stat = statSync(envFile);
          const key = `${stat.ino}:${stat.size}:${stat.mtimeMs}:${stat.ctimeMs}`;
          const text = stat.size !== 0 && key !== seen ? readFileSync(envFile, "utf8") : null;
          if ((stat.size === 0 || text === "") && fileValue !== null) {
            // A save caught between its truncate and its write: the last list stands for a
            // moment, then nobody — never the stale fallback, never the old list for good.
            seen = null;
            emptySince ??= now();
            if (now() - emptySince <= EMPTY_GRACE_MS) {
              value = fileValue;
            } else {
              value = "";
              if (!warnedEmpty) {
                warnedEmpty = true;
                console.warn("[proxy] backend env file stayed empty; trusting no proxy for now");
              }
            }
          } else {
            emptySince = null;
            warnedEmpty = false;
            if (text !== null) {
              fileValue = trustedProxiesFromEnvText(text);
              seen = fileValue === null ? null : key;
            }
            value = fileValue;
          }
        } catch {
          seen = null;
          fileValue = null;
          emptySince = null;
          warnedEmpty = false;
        }
      }
      if (value === null) value = envValue ?? defaultValue;
      if (value !== raw) {
        raw = value;
        list = parseTrustedProxies(value);
      }
      return { raw, list };
    },
  };
}

/**
 * Where an `/api/*` request goes on the backend, or `null` when it may not go anywhere (#1705).
 *
 * `new URL()` folds `..` into the path, `%2e%2e` and a backslash included, so `/api/../health` and
 * `/api/%2e%2e/metrics` passed a check on the raw path and reached `/health` and `/metrics`. A
 * path with a `..` segment — after decoding, split on a slash or a backslash — is refused, and so
 * is one that ends up outside `/api/` once normalised.
 *
 * Only a request target in origin form goes anywhere (#1924): `new URL()` takes an absolute-form
 * target (`GET http://host:port/api/x`) or a `//host` / `/\host` one as its own host, and the proxy
 * then connected there. The target must start with one slash and resolve to the backend's origin.
 *
 * @param {string} rawUrl `req.url` as the client sent it
 * @param {string} backendUrl the backend origin
 * @returns {URL | null}
 */
export function apiProxyTarget(rawUrl, backendUrl) {
  if (!/^\/(?![/\\])/.test(rawUrl)) return null;
  const rawPath = rawUrl.split(/[?#]/, 1)[0];
  let decoded;
  try {
    decoded = decodeURIComponent(rawPath);
  } catch {
    return null;
  }
  if (decoded.split(/[/\\]/).includes("..")) return null;
  const target = new URL(rawUrl, backendUrl);
  if (target.origin !== new URL(backendUrl).origin) return null;
  return target.pathname.startsWith("/api/") ? target : null;
}

const MB = 1024 * 1024;

/**
 * The most body bytes the proxy forwards to a route (#1758): a little over what the backend route
 * itself takes, so a file just over the backend's own limit still gets the backend's answer, which
 * names it. Matched on the decoded path, the one the backend routes on.
 */
const BODY_LIMITS = [
  // A database backup (`system.py::MAX_RESTORE_BYTES`, 256 MB).
  [/^\/api\/v1\/system\/restore\/?$/, 257 * MB],
  // A receipt, on either upload route (`attachments.py::_MAX_BYTES`, 10 MB).
  [/^\/api\/v1\/transactions\/(?:[^/]+\/)?attachments\/?$/, 11 * MB],
];

/**
 * Every other route. The largest body the app sends to one is a report's HTML for a PDF (two
 * million characters, `ReportPdfExportRequest`); a bank statement is at most 5 MB.
 */
const DEFAULT_BODY_LIMIT = 16 * MB;

const TOO_LARGE = "Request body too large.";

/**
 * @param {string} pathname the backend path a request is forwarded to
 * @returns {number} the most body bytes forwarded to it
 */
export function apiBodyLimit(pathname) {
  let path = pathname;
  try {
    path = decodeURIComponent(pathname);
  } catch {
    // `apiProxyTarget` refuses a path that does not decode before it is forwarded.
  }
  const route = BODY_LIMITS.find(([pattern]) => pattern.test(path));
  return route ? route[1] : DEFAULT_BODY_LIMIT;
}

/** How long a connection stays open after an answer given before its body was complete. */
const LINGER_MS = 1000;

/**
 * Stop reading a request body and close the connection after the answer about to be given.
 *
 * Closing as soon as the answer is out would reset a connection the client is still sending on,
 * and the reset can reach the client before the answer does. So the answer is followed by the end
 * of the stream, and the connection itself goes LINGER_MS later; in between, no more of the body
 * is read than one stream buffer.
 */
function closeAfterEarlyAnswer(req, res) {
  const socket = req.socket;
  req.pause();
  // Left alone, the server reads the rest of a body nobody has read from, after the answer, to
  // keep the connection for a next request. A `read()` counts as reading from it; what it returns
  // arrived already and is dropped.
  req.read();
  res.on("finish", () => {
    socket.end();
    setTimeout(() => socket.destroy(), LINGER_MS);
  });
}

/** The proxy's own 413, in the backend's error shape. */
function answerTooLarge(req, res) {
  closeAfterEarlyAnswer(req, res);
  res.writeHead(413, { "content-type": "application/json" });
  res.end(JSON.stringify({ detail: TOO_LARGE, error: { code: "http_413", message: TOO_LARGE } }));
}

/** How long the proxy waits for the backend to ask for a body before it sends the body anyway. */
const CONTINUE_WAIT_MS = 1000;

/** Requests whose client waits for `100 Continue` from this proxy before it sends the body. */
const AWAITING_CONTINUE = new WeakSet();

/**
 * Forward an `/api/*` request to `target` and relay the backend's answer, with no more of the body
 * than the backend asks for and the route takes (`apiBodyLimit`, #1758):
 *
 * - a declared `Content-Length` over the limit is answered 413 here, and nothing is forwarded;
 * - a body is sent only once the backend asks for it (`Expect: 100-continue`). The backend answers
 *   a request without a valid session without asking, and that answer is relayed with none of the
 *   body forwarded; a backend that does not ask within CONTINUE_WAIT_MS is sent the body anyway.
 *   A client that sent `Expect: 100-continue` itself (`createListener`, #1779) is told to continue
 *   only when the backend asks; without that it sends when its own wait runs out;
 * - a body without a declared length is counted as it passes and cut off with a 413 at the limit;
 * - an answer that arrives before the whole body was forwarded ends the forwarding.
 *
 * After an answer given before the body is complete the connection closes
 * (`closeAfterEarlyAnswer`), so the rest of the body is not waited for.
 *
 * @param {http.IncomingMessage} req the visitor's request
 * @param {http.ServerResponse} res the answer to the visitor
 * @param {{ target: URL, headers: Record<string, string | string[] | undefined> }} options
 */
export function forwardApiRequest(req, res, { target, headers }) {
  const limit = apiBodyLimit(target.pathname);
  if (Number(req.headers["content-length"]) > limit) {
    answerTooLarge(req, res);
    return;
  }
  const hasBody =
    req.headers["transfer-encoding"] !== undefined || Number(req.headers["content-length"]) > 0;
  let started = false; // the body is being forwarded
  let ended = false; // all of it was
  let stopped = false; // none of the rest will be
  let waiting;
  // The route's first three segments alone (#2113): past them a path can carry a name.
  const route = target.pathname.split("/").slice(0, 4).join("/");
  // An answer already under way that the backend fails is cut off rather than left waiting, and
  // the journal says so once, whichever side noticed (#2154); one already given stands. A drop
  // after the headers reaches the backend's answer, not the request, so both listen.
  const cutOff = (err) => {
    if (res.writableEnded || res.destroyed) return;
    console.warn(
      `[proxy] ${res.statusCode} ${req.method} ${route}: answer cut off, backend failed (${err.code ?? "error"})`,
    );
    res.destroy();
  };
  const proxyReq = http.request(
    {
      hostname: target.hostname,
      port: target.port || 80,
      path: target.pathname + (target.search ?? ""),
      method: req.method,
      headers: hasBody ? { ...headers, expect: "100-continue" } : headers,
      agent: backendAgent,
    },
    (proxyRes) => {
      clearTimeout(waiting);
      proxyRes.on("error", cutOff);
      if (ended) {
        res.writeHead(proxyRes.statusCode ?? 500, proxyRes.headers);
        proxyRes.pipe(res, { end: true });
        return;
      }
      stopped = true;
      if (!req.complete) closeAfterEarlyAnswer(req, res);
      // This connection's own fate is decided here, whatever the backend said about its own.
      const relayed = { ...proxyRes.headers };
      delete relayed.connection;
      delete relayed["keep-alive"];
      res.writeHead(proxyRes.statusCode ?? 500, relayed);
      proxyRes.pipe(res, { end: true });
      proxyRes.on("end", () => proxyReq.destroy());
    },
  );
  proxyReq.on("error", (err) => {
    clearTimeout(waiting);
    if (res.headersSent) {
      cutOff(err);
      return;
    }
    stopped = true;
    if (!req.complete) closeAfterEarlyAnswer(req, res);
    console.warn(
      `[proxy] 502 ${req.method} ${route}: backend unreachable (${err.code ?? "error"})`,
    );
    res.writeHead(502, { "content-type": "text/plain; charset=utf-8" });
    res.end("Bad Gateway");
  });
  const forwardBody = () => {
    clearTimeout(waiting);
    if (started || stopped) return;
    started = true;
    let forwarded = 0;
    req.on("data", (chunk) => {
      if (stopped) return;
      forwarded += chunk.length;
      if (forwarded > limit) {
        stopped = true;
        proxyReq.destroy();
        answerTooLarge(req, res);
        return;
      }
      if (!proxyReq.write(chunk)) {
        req.pause();
        proxyReq.once("drain", () => {
          if (!stopped) req.resume();
        });
      }
    });
    req.on("end", () => {
      if (stopped) return;
      ended = true;
      proxyReq.end();
    });
  };
  if (hasBody) {
    proxyReq.flushHeaders();
    proxyReq.on("continue", () => {
      // A client that waits for `100 Continue` hears the backend's own, and no other (#1779).
      if (AWAITING_CONTINUE.has(req) && !stopped && !res.headersSent) res.writeContinue();
      forwardBody();
    });
    waiting = setTimeout(forwardBody, CONTINUE_WAIT_MS);
  } else {
    forwardBody();
  }
}

/**
 * The dashboard's HTTP server: `onRequest` answers every request (#1779).
 *
 * Left alone, Node answers a client's `Expect: 100-continue` with `100 Continue` itself, before
 * `onRequest` runs, so the body was on its way before the proxy or the backend had looked at the
 * request. With the `checkContinue` listener nothing is said for it here: an `/api/*` request goes
 * to `onRequest`, and `forwardApiRequest` passes the backend's own `100 Continue` on when the
 * backend asks for the body; any other path has no backend behind it to decide, and is answered
 * 417. Any other expectation already gets Node's 417.
 *
 * With `tls` it answers HTTPS with that certificate, by the same rule (#1764).
 *
 * @param {(req: http.IncomingMessage, res: http.ServerResponse) => void} onRequest
 * @param {{ cert: Buffer, key: Buffer } | null} [tls]
 * @param {http.ServerOptions} [options] Node's server options (its timeouts); the defaults if absent
 * @returns {http.Server | https.Server}
 */
export function createListener(onRequest, tls = null, options = {}) {
  const server = tls
    ? https.createServer({ ...options, cert: tls.cert, key: tls.key }, onRequest)
    : http.createServer(options, onRequest);
  server.on("checkContinue", (req, res) => {
    if (!(req.url ?? "").split(/[?#]/, 1)[0].startsWith("/api/")) {
      closeAfterEarlyAnswer(req, res);
      res.writeHead(417, { "content-type": "text/plain; charset=utf-8" });
      res.end("Expectation Failed");
      return;
    }
    AWAITING_CONTINUE.add(req);
    onRequest(req, res);
  });
  return server;
}

/**
 * Build the outbound header set for a proxied `/api/*` request.
 *
 * @param {Record<string, string | string[] | undefined>} reqHeaders inbound request headers
 * @param {string | undefined} remoteAddress the socket peer as observed by this proxy
 * @param {string} targetHost the backend `host` header value
 * @param {{ trustedProxies?: BlockList | null, trustedProxiesRaw?: string, dropped?: (peer: string, name: string) => void, proto?: "http" | "https" }} [options]
 *   `proto` is the scheme of the visitor's connection to this listener: `https` over local TLS (#1764).
 * @returns {Record<string, string | string[] | undefined>}
 */
export function buildForwardedHeaders(reqHeaders, remoteAddress, targetHost, options = {}) {
  const { trustedProxies = null, trustedProxiesRaw, dropped, proto = "http" } = options;
  // X-FORWARDED-HOST AND -PROTO ARE THIS PROXY'S OWN OBSERVATION unless the peer is a trusted
  // upstream proxy (#1116). The backend derives the passkey RP ID from the first and the session
  // cookie's Secure flag from the second, and its only peer is this proxy, which it trusts — so
  // a visitor's copy, passed through verbatim, chose the RP ID a passkey was bound to. From an
  // untrusted peer both headers now say what was observed: the Host the visitor addressed, and
  // the scheme of the connection — https over local TLS (#1764), else plain http — which is what
  // gives the session cookie its Secure flag. A trusted upstream (an on-box reverse proxy
  // on loopback, or the IP listed in TRUSTED_PROXY_IPS) saw the real edge, so its values pass.
  // Same rule as X-Forwarded-For below — that one appends because the chain is a list; these
  // two are a single value, so they are replaced.
  // A TRUSTED PEER THAT SENT NEITHER HEADER still gets this proxy's observation — an on-box
  // reverse proxy that preserves Host but sets no X-Forwarded-* used to leave the backend with
  // the Host THIS proxy rewrote, 127.0.0.1:8000, and a passkey RP ID of 127.0.0.1.
  const peerTrusted = isTrustedPeer(remoteAddress, trustedProxies);
  const forwarded = { ...reqHeaders };
  if (!peerTrusted) {
    for (const name of ["x-forwarded-host", "x-forwarded-proto"]) {
      if (reqHeaders[name] !== undefined && dropped) dropped(remoteAddress ?? "", name);
    }
    forwarded["x-forwarded-host"] = reqHeaders.host;
    forwarded["x-forwarded-proto"] = proto;
  } else {
    forwarded["x-forwarded-host"] = reqHeaders["x-forwarded-host"] ?? reqHeaders.host;
    forwarded["x-forwarded-proto"] = reqHeaders["x-forwarded-proto"] ?? proto;
  }
  if (trustedProxiesRaw !== undefined) forwarded[TRUST_HEADER] = trustedProxiesRaw;
  return {
    ...forwarded,
    host: targetHost,
    // Append the real socket peer to X-Forwarded-For before forwarding, so the backend's
    // trusted-proxy resolver takes the right-most untrusted hop as the genuine client.
    // Without this, a client-supplied XFF is forwarded verbatim (spoofable), and with no
    // XFF every client collapses to the loopback peer — one global rate-limit/audit bucket.
    // The client's own header, if any, stays to the LEFT of the appended peer, so it can
    // never win the right-most-untrusted walk.
    "x-forwarded-for": [reqHeaders["x-forwarded-for"], remoteAddress].filter(Boolean).join(", "),
  };
}

/**
 * WHERE backend/.env IS, seen from the directory `server.mjs` runs in (#1383).
 *
 * In development that is `frontend/`, one level under the repository. In production the unit starts
 * `frontend/.next/standalone/server.mjs`, three levels under it, and the fixed `../backend/.env`
 * pointed at `frontend/.next/backend/.env`, which never exists: a trusted proxy saved in Settings →
 * System then reached the backend at once and this proxy only at the next restart. The nearest
 * ancestor that holds `backend/.env` is the one; with none, the development path, as before.
 */
export function backendEnvFile(startDir, exists = existsSync) {
  let dir = startDir;
  for (let depth = 0; depth < 4; depth += 1) {
    const parent = dirname(dir);
    const candidate = join(parent, "backend", ".env");
    if (exists(candidate)) return candidate;
    if (parent === dir) break;
    dir = parent;
  }
  return join(dirname(startDir), "backend", ".env");
}

/**
 * THE FILE THIS PROXY READS TRUSTED_PROXY_IPS FROM (#1765).
 *
 * In production the unit names `backend/.env.frontend` in BALANCE_FRONTEND_ENV_FILE: the lines of
 * backend/.env the frontend service reads, which the backend rewrites after every save. The
 * service runs as a user of its own and cannot open backend/.env at all. Where no such file is
 * named — the E2E harness, which points both processes at a copy through BALANCE_ENV_FILE, and a
 * development checkout — the file the backend reads, as before.
 *
 * @param {Record<string, string | undefined>} env
 * @param {string} startDir the directory `server.mjs` runs in
 * @param {(path: string) => boolean} [exists]
 */
export function trustedProxiesFile(env, startDir, exists = existsSync) {
  if (env.BALANCE_FRONTEND_ENV_FILE) return env.BALANCE_FRONTEND_ENV_FILE;
  if (env.BALANCE_ENV_FILE !== undefined) return env.BALANCE_ENV_FILE;
  return backendEnvFile(startDir, exists);
}
