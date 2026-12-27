/**
 * The dashboard's listener (#1764): HTTPS by default, on the port it always had.
 *
 * With local TLS on (TLS_CERT_FILE and TLS_KEY_FILE, which the installer points at the certificate
 * its own authority signed), ONE port answers three ways, decided by the first byte a connection
 * sends:
 *
 * - a TLS handshake (0x16) gets HTTPS with that certificate;
 * - plain HTTP from loopback, or from a peer in TRUSTED_PROXY_IPS, is served as before. Everything
 *   inside the box speaks plain HTTP to 127.0.0.1:3000 — the backend's PDF renderer, the demo, the
 *   smoke checks, an on-box reverse proxy — and a proxy elsewhere that is already trusted keeps its
 *   plain-HTTP upstream;
 * - plain HTTP from anyone else is redirected (308) to https:// on the same host, port and path,
 *   so a bookmark or a typed address still arrives, and the HSTS header the app sends in production
 *   then applies to every later visit.
 *
 * With local TLS off (both settings empty: a reverse proxy terminates TLS instead) it is the plain
 * HTTP server it always was.
 */
import { X509Certificate } from "node:crypto";
import { readFileSync } from "node:fs";
import http from "node:http";
import net from "node:net";

import { createListener, isTrustedPeer } from "./proxy-headers.mjs";

/** How long a new connection may stay silent before its first byte decides where it goes. */
const FIRST_BYTE_TIMEOUT_MS = 30_000;

/** A Host header this listener will put in a redirect: a name or address, an optional port. */
const HOST_HEADER =
  /^(?:[A-Za-z0-9](?:[A-Za-z0-9.-]*[A-Za-z0-9])?|\[[0-9A-Fa-f:.]+\])(?::\d{1,5})?$/;

/**
 * The TLS material named in the environment, read now, or `null` when local TLS is off.
 *
 * Half a setting is refused rather than taken as "off": a box whose operator asked for HTTPS must
 * not quietly serve plain HTTP because one of the two lines went missing.
 *
 * @param {Record<string, string | undefined>} env
 * @param {(path: string) => Buffer} [read]
 * @returns {{ cert: Buffer, key: Buffer, ca: Buffer | null } | null}
 */
export function tlsSettings(env, read = readFileSync) {
  const certFile = (env.TLS_CERT_FILE ?? "").trim();
  const keyFile = (env.TLS_KEY_FILE ?? "").trim();
  const caFile = (env.TLS_CA_FILE ?? "").trim();
  if (!certFile && !keyFile) return null;
  if (!certFile || !keyFile) {
    throw new Error(
      "TLS_CERT_FILE and TLS_KEY_FILE are set together, or both left empty to turn local TLS off",
    );
  }
  const load = (file) => {
    try {
      return read(file);
    } catch (err) {
      throw new Error(`cannot read ${file}: ${err.code ?? err.message}`);
    }
  };
  return {
    cert: load(certFile),
    key: load(keyFile),
    ca: caFile ? oneCertificate(caFile, load(caFile)) : null,
  };
}

/**
 * The authority a device downloads (#1998): the one certificate in `content`, re-encoded, so
 * nothing else in the file is handed out. Anyone who asks gets it, unauthenticated, so a file that
 * also holds a key — or anything but exactly one certificate — is refused, naming the file.
 *
 * @param {string} file
 * @param {Buffer} content
 * @returns {Buffer}
 */
function oneCertificate(file, content) {
  const labels = [...content.toString("latin1").matchAll(/-----BEGIN ([^\r\n-]*)-----/g)].map(
    (match) => match[1],
  );
  if (labels.some((label) => label !== "CERTIFICATE")) {
    throw new Error(
      `TLS_CA_FILE ${file} holds a key or another block beside the certificate; it is handed to anyone who asks, so it must hold the certificate alone`,
    );
  }
  if (labels.length !== 1) {
    throw new Error(
      `TLS_CA_FILE ${file} must hold one certificate, the authority's; it holds ${labels.length}`,
    );
  }
  try {
    return Buffer.from(new X509Certificate(content).toString());
  } catch {
    throw new Error(`TLS_CA_FILE ${file} holds no certificate that can be read`);
  }
}

/**
 * Whether a plain-HTTP connection from this peer is served rather than redirected.
 *
 * @param {string | undefined} remoteAddress
 * @param {import("node:net").BlockList | null} trustedProxies
 */
export function plainHttpServed(remoteAddress, trustedProxies) {
  if (!remoteAddress) return false;
  const addr = remoteAddress.startsWith("::ffff:") ? remoteAddress.slice(7) : remoteAddress;
  if (addr === "::1" || (net.isIPv4(addr) && addr.startsWith("127."))) return true;
  return isTrustedPeer(remoteAddress, trustedProxies);
}

/** The answer to a plain-HTTP request from anyone else: the same address over HTTPS. */
export function httpsRedirect(req, res) {
  const host = req.headers.host ?? "";
  if (!HOST_HEADER.test(host)) {
    res.writeHead(400, { "content-type": "text/plain" });
    res.end("Bad Request");
    return;
  }
  res.writeHead(308, {
    location: `https://${host}${req.url ?? "/"}`,
    "content-type": "text/plain",
    "cache-control": "no-store",
  });
  res.end("This dashboard is served over HTTPS.\n");
}

/**
 * The dashboard server: plain HTTP when `tls` is null, otherwise the three-way listener above.
 * Either way the caller `listen()`s on what is returned and handles its `error` event.
 *
 * The served routes are `createListener`'s, so a client's `Expect: 100-continue` is decided the
 * same way over HTTPS as over plain HTTP (#1779); the redirect answers it with the redirect, and
 * never invites a body it would not read.
 *
 * @param {{
 *   onRequest: import("node:http").RequestListener,
 *   tls: { cert: Buffer, key: Buffer } | null,
 *   plainServed: (remoteAddress: string | undefined) => boolean,
 *   serverOptions?: import("node:http").ServerOptions,
 * }} options `serverOptions` (Node's timeouts) for every route; the defaults when absent.
 * @returns {import("node:net").Server}
 */
export function createDashboardServer({ onRequest, tls, plainServed, serverOptions = {} }) {
  const plain = createListener(onRequest, null, serverOptions);
  if (!tls) return plain;
  const secure = createListener(onRequest, tls, serverOptions);
  const redirect = http.createServer(serverOptions, httpsRedirect);
  redirect.on("checkContinue", httpsRedirect);
  for (const inner of [plain, secure, redirect]) {
    // A client that resets mid-handshake is its own problem, never the process's.
    inner.on("clientError", (_err, socket) => socket.destroy());
    inner.on("tlsClientError", (_err, socket) => socket.destroy());
  }
  const port = net.createServer((socket) => {
    socket.on("error", () => socket.destroy());
    socket.setTimeout(FIRST_BYTE_TIMEOUT_MS, () => socket.destroy());
    socket.once("data", (chunk) => {
      socket.setTimeout(0);
      socket.pause();
      socket.unshift(chunk);
      const target =
        chunk[0] === 0x16 ? secure : plainServed(socket.remoteAddress) ? plain : redirect;
      target.emit("connection", socket);
      process.nextTick(() => socket.resume());
    });
  });
  // THE ROUTES NEVER LISTEN THEMSELVES — the port hands them their connections — and Node starts
  // an HTTP server's header and request timeouts when that server listens. So they start and stop
  // with the port: without it a request whose headers never finish held its connection for good.
  port.on("listening", () => {
    for (const inner of [plain, secure, redirect]) inner.emit("listening");
  });
  port.on("close", () => {
    for (const inner of [plain, secure, redirect]) inner.close();
  });
  return port;
}
