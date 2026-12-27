/**
 * A backend that answers every question with "nothing yet" — so the empty state can be MEASURED
 * rather than described.
 *
 * The dashboard's data is fetched by the Next server, not by the browser, so Playwright's request
 * interception never sees it: a run that hollowed the client's requests emptied seven calls out of
 * fifty and left every card showing live figures while reporting them clean. This sits between the
 * two instead. It forwards each request to the real backend, takes the real response, and hollows
 * it — arrays to `[]`, numbers to `0`, strings and booleans kept — so every contract stays valid
 * and no card falls into its ERROR state by accident.
 *
 * Auth is deliberately NOT hollowed: emptying the session would land the run on the login screen,
 * which is a different state and not this one.
 *
 * Usage, from `frontend/`:
 *   node harness/design/hollow-proxy.mjs 8012 http://127.0.0.1:8010
 *   NEXT_DIST_DIR=.next-shots NODE_ENV=production BACKEND_URL=http://127.0.0.1:8012 \
 *     DASHBOARD_PORT=3011 node server.mjs
 */
import { createServer } from "node:http";

const port = Number(process.argv[2] ?? 8012);
const upstream = process.argv[3] ?? "http://127.0.0.1:8010";

/** Keep the shape, drop the substance. */
const hollow = (v) =>
  Array.isArray(v)
    ? []
    : v && typeof v === "object"
      ? Object.fromEntries(Object.entries(v).map(([k, x]) => [k, hollow(x)]))
      : typeof v === "number"
        ? 0
        : v;

/** Anything the session depends on passes through untouched. */
const PASSTHROUGH = /\/(auth|system|session)/;

/**
 * TWO STATES, one proxy, switched at runtime over `/__mode?set=…`.
 *
 * `hollow` — the default, described above: every card renders its empty branch.
 * `unavailable` — everything passes through UNCHANGED except the financial-health payload, whose
 *   components all report `available: false`. That is her "gat in een gevulde balk": there are
 *   transactions, the bar is full, and one cell alone cannot be computed. It cannot be reached by
 *   hollowing (an empty bar wins over an absent cell) and it cannot be reached from the browser
 *   (the dashboard fetches server-side), so the switch has to live here.
 *
 * A control route rather than a second instance: this is one process in front of one frontend, and
 * two more of each to reach one state is a cost the state does not justify.
 */
let mode = "hollow";

createServer(async (req, res) => {
  if (req.url.startsWith("/__mode")) {
    const wanted = new URL(req.url, "http://x").searchParams.get("set");
    if (wanted === "hollow" || wanted === "unavailable") mode = wanted;
    res.writeHead(200, { "content-type": "application/json" }).end(JSON.stringify({ mode }));
    return;
  }
  const body =
    req.method === "GET" || req.method === "HEAD"
      ? undefined
      : await new Promise((r) => {
          const chunks = [];
          req.on("data", (c) => chunks.push(c));
          req.on("end", () => r(Buffer.concat(chunks)));
        });
  let up;
  try {
    up = await fetch(upstream + req.url, {
      method: req.method,
      headers: { ...req.headers, host: new URL(upstream).host },
      body,
      redirect: "manual",
    });
  } catch (e) {
    res.writeHead(502).end(String(e));
    return;
  }
  const text = await up.text();
  const ct = up.headers.get("content-type") ?? "";
  const headers = {};
  up.headers.forEach((v, k) => {
    if (k !== "content-length" && k !== "content-encoding") headers[k] = v;
  });
  if (!ct.includes("json") || PASSTHROUGH.test(req.url)) {
    res.writeHead(up.status, headers).end(text);
    return;
  }
  let out = text;
  try {
    const parsed = JSON.parse(text);
    if (mode === "unavailable") {
      // One payload, one field. Everything else is the real answer, because the point of this
      // state is a bar that is otherwise full.
      if (/financial-health/.test(req.url) && Array.isArray(parsed?.components)) {
        parsed.components = parsed.components.map((c) => ({ ...c, available: false }));
        out = JSON.stringify(parsed);
      }
    } else {
      out = JSON.stringify(hollow(parsed));
    }
  } catch {
    /* not JSON after all — pass it on unchanged */
  }
  res.writeHead(up.status, headers).end(out);
}).listen(port, "127.0.0.1", () => {
  console.log(`hollow proxy on 127.0.0.1:${port} -> ${upstream} (mode: ${mode})`);
  console.log(`  switch with: curl -s '127.0.0.1:${port}/__mode?set=unavailable'`);
});
