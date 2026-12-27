/**
 * BEHIND A REVERSE PROXY — four hops, one list, and where a visitor's claim stops.
 *
 * WHY THIS ARTICLE NEEDED A DRAWING. *Signing in and staying safe* crossed the word floor the day
 * it gained a section on `TRUSTED_PROXY_IPS` (#1116), and the thing that section explains is a
 * shape: WHERE the request passes, WHICH hop is believed about the visitor's address and host, and
 * WHY the same list is read twice. A reader who has just put Caddy or nginx in front of port 3000
 * is asking "which box do I mean by the proxy's address" — that is a question about a picture.
 *
 * EVERY CLAIM ON IT IS THE ARTICLE'S OWN, and each is measured elsewhere in this repository: the
 * frontend replaces a forwarded header from a peer it does not trust (`lib/proxy-headers.test.mjs`
 * on the wire, `e2e/proxy-trust.spec.ts` through the real stack); the backend believes the
 * frontend because loopback is on the list by default (`tests/test_forwarded_header_trust.py`);
 * both read one line in `backend/.env` (the frontend through `backend/.env.frontend`, the backend's
 * copy of the lines it may read, #1765).
 *
 * THE VISITOR'S OWN HEADER IS DRAWN AND THEN STRUCK, the idiom `what-a-bank-link-can-and-cannot-do`
 * set: the question "could a visitor pick the address a passkey binds to?" has to be on the page
 * for the answer to land on it.
 */

/**
 * THE LABELSET, written out — her §5: "de labelset per tekening opgeschreven, zodat een vertaler
 * weet wat er te vertalen is zonder de SVG te openen". It is also what keeps this file inside the
 * house rule: `eslint.config.mjs` errors on JSX text containing a letter anywhere under
 * `src/components/**`, and an expression is not JSX text. The help surface is English-only by a
 * settled decision (`help-ui.ts`), so these are not i18n keys — they are the list a translator
 * would be handed on the day that decision changes.
 */
const L = {
  one_list_read_twice: "One list, read at two hops: which peer may speak for the visitor",
  a_request_passes:
    "A request passes from the visitor's browser, through a reverse proxy if you run one, to " +
    "the Balance frontend on port 3000 and on to the backend, which listens on the machine itself. " +
    "The headers that say where the visitor came from and which address they used are believed " +
    "only from a hop on the trusted-proxy list. The frontend and the backend both read that list " +
    "from the same line in the backend's .env file. Your own reverse proxy has to be on it; a " +
    "visitor who reaches the frontend directly is not, so a header they invent is replaced by " +
    "what the frontend saw.",
  who_is_believed: "WHO IS BELIEVED ABOUT THE VISITOR",
  the_visitor: "The visitor",
  a_browser_anywhere: "a browser, anywhere",
  your_proxy: "Your reverse proxy",
  optional_tls: "optional · terminates TLS",
  the_frontend: "Balance frontend",
  port_3000: "port 3000 · serves your network",
  the_backend: "Balance backend",
  loopback_only: "this machine only",
  the_list: "TRUSTED_PROXY_IPS in backend/.env",
  read_here: "read here",
  and_here: "and here",
  loopback_always: "the frontend is 127.0.0.1 to the backend, so it is on the list by default",
  add_your_proxy: "add your proxy's address · nothing to add when there is no proxy",
  a_header_the_visitor_invents: "X-Forwarded-Host: some.other.address",
  replaced_with_what_was_seen: "from a peer not on the list: replaced with what the frontend saw",
} as const;

const FONT = "'Instrument Sans',-apple-system,BlinkMacSystemFont,'Segoe UI',sans-serif";

/** The four hops, left to right in the order a request travels. */
const HOPS = [
  { x: 0, title: L.the_visitor, sub: L.a_browser_anywhere, dashed: false },
  { x: 178, title: L.your_proxy, sub: L.optional_tls, dashed: true },
  { x: 356, title: L.the_frontend, sub: L.port_3000, dashed: false },
  { x: 534, title: L.the_backend, sub: L.loopback_only, dashed: false },
] as const;

const BOX = { y: 26, w: 166, h: 58 } as const;

export function BehindAReverseProxy() {
  const muted = "rgb(var(--c-text-muted, 110 99 85))";
  const primary = "rgb(var(--c-text-primary, 36 30 22))";
  const border = "rgb(var(--c-border-strong, 209 203 188))";
  const outflow = "rgb(var(--c-fig-outflow, 142 65 48))";
  const mid = BOX.y + BOX.h / 2;
  return (
    <svg viewBox="0 0 700 226" role="img" aria-labelledby="rpx-t rpx-d" className="h-auto w-full">
      <title id="rpx-t">{L.one_list_read_twice}</title>
      <desc id="rpx-d">{L.a_request_passes}</desc>
      <g style={{ fontFamily: FONT }}>
        <text
          x={0}
          y={12}
          style={{ fontSize: "10.5px", fontWeight: "600", letterSpacing: ".09em", fill: muted }}
        >
          {L.who_is_believed}
        </text>

        {HOPS.map((hop) => (
          <g key={hop.title}>
            <rect
              x={hop.x}
              y={BOX.y}
              width={BOX.w}
              height={BOX.h}
              rx={10}
              style={{
                fill: "rgb(var(--c-bg-elevated, 240 236 227))",
                stroke: border,
                strokeDasharray: hop.dashed ? "5 4" : undefined,
              }}
            />
            <text
              x={hop.x + 12}
              y={BOX.y + 24}
              style={{ fontSize: "12.5px", fontWeight: "600", fill: primary }}
            >
              {hop.title}
            </text>
            <text x={hop.x + 12} y={BOX.y + 42} style={{ fontSize: "10px", fill: muted }}>
              {hop.sub}
            </text>
          </g>
        ))}

        {/* THE REQUEST, one way, on the three joins. */}
        {[166, 344, 522].map((x) => (
          <g key={x}>
            <line x1={x} y1={mid} x2={x + 8} y2={mid} style={{ stroke: muted, strokeWidth: 1.4 }} />
            <path
              d={`M${x + 6} ${mid - 4} L${x + 12} ${mid} L${x + 6} ${mid + 4} Z`}
              style={{ fill: muted }}
            />
          </g>
        ))}

        {/* THE LIST, read at the two Balance hops. One bracket from the frontend to the backend,
            hanging under both boxes, so "the same line" is a shape and not a sentence. */}
        <path
          d={`M${356 + 20} ${BOX.y + BOX.h} v14 h${534 + BOX.w - 20 - (356 + 20)} v-14`}
          style={{ fill: "none", stroke: border, strokeWidth: 1.2 }}
        />
        <text x={356 + 26} y={BOX.y + BOX.h + 11} style={{ fontSize: "9.5px", fill: muted }}>
          {L.read_here}
        </text>
        <text
          x={534 + BOX.w - 26}
          y={BOX.y + BOX.h + 11}
          textAnchor="end"
          style={{ fontSize: "9.5px", fill: muted }}
        >
          {L.and_here}
        </text>
        <rect
          x={356}
          y={BOX.y + BOX.h + 20}
          width={344}
          height={52}
          rx={10}
          style={{ fill: "rgb(var(--c-bg-surface, 252 250 246))", stroke: border }}
        />
        <text
          x={356 + 12}
          y={BOX.y + BOX.h + 40}
          style={{ fontSize: "12px", fontWeight: "600", fill: primary }}
        >
          {L.the_list}
        </text>
        <text x={356 + 12} y={BOX.y + BOX.h + 55} style={{ fontSize: "9.5px", fill: muted }}>
          {L.loopback_always}
        </text>
        <text x={356 + 12} y={BOX.y + BOX.h + 67} style={{ fontSize: "9.5px", fill: muted }}>
          {L.add_your_proxy}
        </text>

        {/* WHAT A VISITOR CANNOT DO. Their own forwarded header, drawn under the first hop, then
            struck: from a peer not on the list the frontend replaces it with what it saw. */}
        <rect
          x={0}
          y={178}
          width={700}
          height={40}
          rx={10}
          style={{
            fill: "rgb(var(--c-bg-surface, 252 250 246))",
            stroke: "rgb(var(--c-fig-outflow-line, 205 162 148))",
            strokeDasharray: "5 4",
          }}
        />
        <text
          x={14}
          y={203}
          style={{ fontSize: "11.5px", fill: outflow, textDecoration: "line-through" }}
        >
          {L.a_header_the_visitor_invents}
        </text>
        <text x={300} y={203} style={{ fontSize: "10.5px", fill: muted }}>
          {L.replaced_with_what_was_seen}
        </text>
      </g>
    </svg>
  );
}
