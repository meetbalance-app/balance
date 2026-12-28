# Security, hardening, auth & 2FA

> Part of the Balance rule set — see [CLAUDE.md](../../CLAUDE.md) for the index.

## 7. Security / hardening

- `ENVIRONMENT=production` enables strict mode: non-localhost `CORS_ORIGINS` required,
  `API_TOKEN` required (≥32 chars), HSTS header. The session cookie's `Secure` flag does not
  follow `ENVIRONMENT`: it follows `SESSION_COOKIE_SECURE` and the request's scheme (the
  *Enforcement* item under auth below). Production
  runs on `https://meetbalance.app` (TLS/reverse-proxy on external host). On a
  self-hosted box the **backend binds `127.0.0.1:8000` only** and the **frontend binds
  `EXPOSE_HOST:3000`** (default `0.0.0.0` → LAN reachable); the browser talks to the
  frontend, which proxies `/api/*` → the loopback backend (`frontend/server.mjs`). Port 8000 is
  never reachable off-host; the API is, through that proxy, wherever the dashboard answers — on
  the LAN by default. Set `EXPOSE_HOST=127.0.0.1` in `backend/.env` to keep the
  dashboard loopback-only too (e.g. behind your own reverse proxy).
- **HTTPS on the LAN by default (#1764, the owner's decision of 28 September 2026).** `install.sh`
  makes a certificate authority of the installation's own and a certificate for the box's name
  (`scripts/local_tls.sh`, installed root-owned as `/usr/local/sbin/balance-local-tls`, because the
  renewal runs it as root): EC P-256, the authority 10 years with a critical NameConstraints
  extension that permits only the names and addresses it was made for (with no address, it
  excludes all of them). One made since #1998 also says `extendedKeyUsage=serverAuth` and takes
  names of two labels or more: a one-label constraint (`DNS:box`) permits every name under it, and
  `--name com` made an authority for all of `.com`. One made before keeps what it has, a recorded
  one-label name included, because a new authority means every device trusts it again: the
  installer takes a one-label announced host only where the authority already carries it, and a
  one-label `BALANCE_TLS_NAME` stops a new authority with a message. The certificate lives 397
  days, renewed 30 days before it runs out by
  `balance-tls-renew.timer`, which restarts the frontend. Each run also reads the certificate the
  dashboard serves on `127.0.0.1:3000` and restarts the frontend while that is one of this
  authority's certificates other than the file, so a restart that failed is tried again the next
  day, and a restart that does not bring the new one up fails the unit (#1997); the unit reaches
  loopback only (`IPAddressDeny=any`, `IPAddressAllow=localhost`). The authority's key is root's (0600,
  `/etc/balance/tls/`, outside `backend/data`, and in the frontend unit's `InaccessiblePaths`); the
  certificate's key is 0640 `root:balance-frontend`. Passkeys need a name, so the certificate
  carries one (`install.sh:tls_name_for`: `BALANCE_TLS_NAME`, else the announced host when it is a
  name, else `<hostname>.local`); a name the authority does not cover is left off and reported —
  a new authority is made only on request, since every device must trust it again. The installer
  also writes `WEBAUTHN_RP_ID` for the certificate's name where it is missing (anew only with a new
  authority): uvicorn replaces the backend's peer with the address the frontend proxy forwards, so
  for a visitor off the box `client_ip.forwarded_headers_trusted` was false and the derived RP ID
  was the proxy's rewritten Host, `127.0.0.1`, which a browser refuses — measured with the local
  proof from a LAN address; from loopback, where every earlier test ran, it passed. Since #2166 the
  check judges the connection too: one that arrived on a loopback address is the bundled proxy's,
  whatever client uvicorn names, so a LAN visit derives the name it came in on (below). **The step
  follows three rules read off the box, and prints what it chose (#1814, the owner's decision of
  30 September 2026)** — production sat behind a TLS-terminating proxy with one passkey and an
  empty `WEBAUTHN_RP_ID`, and the step above would have written `<hostname>.local` over it:
  (1) an update never changes the name existing passkeys work under — `auth_webauthn_credentials`
  does not record it, so an empty `WEBAUTHN_RP_ID` is filled only when `passkeys_on_record` (the
  backend's venv Python as the service user, SQLite `mode=ro`, the database `DATABASE_URL` names)
  counts zero, and a count it cannot read fills nothing; (2) an entry of `TRUSTED_PROXY_IPS` off the
  box (`proxies_outside_the_box`: not `127.*`, `::1`, `::1/128` or `localhost`) means the proxy
  does TLS — no authority, no timer, `WEBAUTHN_*` untouched but for a `WEBAUTHN_RP_ID` equal to
  the first DNS name of the installer's own authority (`/etc/balance/tls/names`, the name it wrote
  on a first install reached directly), which is emptied while `passkeys_on_record` counts zero
  (#2083, the owner's decision of 5 October 2026: behind a proxy the name stays empty; any other
  name is an operator's and stays; the closing box says "emptied now"), and with it a
  `WEBAUTHN_ORIGIN` whose host is that name, also once an earlier run emptied the name alone
  (#2166: `_request_origin` answers a set origin first, so registration through the domain failed
  at its verify; an origin on another host, or beside an operator's name, stays), and where the certificate line is
  missing or empty all three of `TLS_CERT_FILE`, `TLS_KEY_FILE` and `TLS_CA_FILE` emptied together
  (`local_tls_off`; a key without its certificate stops the frontend, the demo server 30 September
  2026) — an empty `TLS_CERT_FILE` on a box reached directly takes the other two with it as well;
  (3) directly with no passkeys, HTTPS on the automatic name and that name for passkeys. An
  operator's `TLS_CERT_FILE`, `WEBAUTHN_RP_ID` and `WEBAUTHN_ORIGIN` always stay;
  `BALANCE_TLS_NEW_CA` is the one way to a new name and warns when passkeys exist. A proxy on the
  box is loopback and not seen; rule 1 covers it once a passkey exists. The frontend
  (`lib/tls-listener.mjs`) answers one port three ways by the connection's first byte: a TLS
  handshake gets HTTPS; plain HTTP from loopback or a `TRUSTED_PROXY_IPS` peer is served (the PDF
  renderer, the demo, the smoke checks and on-box or trusted proxies speak it); plain HTTP from
  anyone else gets a 308 to `https://` on the same host and path, and a Host header that is not a
  host gets a 400. Every route is `createListener`'s, so an `Expect: 100-continue` is decided as
  #1779 decides it over HTTPS too, and the redirect never invites a body; the routes start and stop
  with the port, so Node's header and request timeouts hold on each (a route that never listened
  kept a half-sent request's connection open for good). The demo frontend on
  :3001 keeps the three TLS paths (`lib/demo-env.mjs`) and answers the same way: HSTS holds a host
  on every port, with or without `includeSubDomains`, so once the dashboard was opened by its name
  a plain-HTTP demo on that name stopped opening (measured: Chromium turned `http://<name>:3001`
  into `https://<name>:3001` after one visit to `:3000`, and the handshake with a plain listener
  failed — also with the header stripped of `includeSubDomains`). Over TLS the proxy tells the backend `X-Forwarded-Proto: https`, so the session
  cookie carries `Secure`, and the HSTS header the app sends in production applies. Half a TLS
  setting, or a file the frontend cannot read, stops its start rather than serving plain HTTP
  where HTTPS was asked for, and so does a `TLS_CA_FILE` holding anything but exactly one
  certificate: a key in it went to anyone who asked for `/balance-local-ca.crt` (#1998). Only that
  certificate, re-encoded, is served (`tls-listener.test.mjs`). `TLS_CERT_FILE=` (empty) is the way
  to turn it off behind a proxy, and
  the installer leaves an empty line alone. Tests: `tests/test_local_tls.py` (the authority's
  constraints — a certificate it signs for another name does not verify — validity, modes,
  renewal), `tests/test_install_local_tls.py` (the name, the relying party, the order of the
  step), `tests/test_install_proxy_and_passkeys.py` (the three rules, the step cut out of
  install.sh and run against a proxy, passkeys and an operator's values; red on the step of #1764;
  the proxy case with both names empty red on 2d3626eb4; its own name emptied behind a proxy, #2083),
  `lib/tls-listener.test.mjs` (the three routes, `100-continue` on each),
  `lib/proxy-headers.test.mjs` (the scheme), `lib/demo-env.test.mjs` (the demo's TLS paths), and on a real install
  `.github/workflows/install-test.yml` plus the Playwright spec `e2e-tls/local-ca.spec.ts`
  (secure context, service worker, installability, a passkey registered after step-up and used to
  sign in — with the authority trusted, since Chromium's virtual authenticator does not check the
  certificate itself).
- **Neither proxy forwards a path that leaves its prefix (#1705).** Both matched their prefix on
  the path as it arrived and let the outgoing URL fold `..` afterwards, so `/api/%2e%2e/metrics`
  reached `/metrics` through the frontend and `/api/v1/waitlist/../../../health` reached `/health`
  and the login routes through the public landing. A path with a `..` segment — literal,
  percent-encoded, or behind an encoded slash or backslash — is refused with a 400 and never
  forwarded (`lib/proxy-headers.mjs:apiProxyTarget`, `landing_static.py:_proxy`);
  `scripts/smoke_public.sh` probes both spellings on the public origin.
- **The dashboard's proxy forwards to its own backend only (#1924).** `new URL(req.url, backend)`
  takes an absolute-form request target (`GET http://host:port/api/x HTTP/1.1`) as its own host, and
  `server.mjs` picks the `/api/*` branch on the parsed path, so a client of the listener could reach
  another host and port through it. `apiProxyTarget` accepts only an origin-form target (one leading
  slash, not `//` or `/\`) whose resolved origin is the backend's; anything else is a 400
  (`lib/api-proxy-target.test.mjs`, wired as `server.mjs` wires the branch). The landing's proxy
  builds its URL from a fixed origin and the path, so it never had this shape.
- **The dashboard proxy's own 502 says what it is (#2031).** When the backend cannot be reached,
  `forwardApiRequest` answers 502 itself, and that answer had no `Content-Type`; it is now
  `text/plain; charset=utf-8` (`lib/api-bad-gateway.test.mjs`, a proxy pointed at a closed port).
  So do the 400 for a target `server.mjs` refuses and the 417 outside `/api/` (#2113): those two
  said `text/plain` alone (`lib/api-proxy-target.test.mjs`, `lib/api-expect-continue.test.mjs`).
  The 502 also leaves one line in the frontend's journal (#2113): the method, the path's first
  three segments (`/api/v1/counterparties`; past them a path can carry a name, and the query is
  never written) and the error's code, such as `ECONNREFUSED`, so a backend the browser could not
  reach is on record (`lib/api-bad-gateway.test.mjs`). A backend that fails after its answer
  started leaves one line too, with the status already sent, and the visitor's answer is cut off
  rather than left waiting (#2154): such a drop reaches the backend's answer, not the request, and
  only the request was listened to, so a truncated download hung with nothing in the journal.
- **`server.mjs` is the one way from the dashboard to the backend (#2019).** `next.config.js` also
  rewrote `/api/:path*` to the backend, and Next matches a rewrite's source whatever its case:
  `/API/…` passed `server.mjs`'s `/api/` test and reached the backend through Next's own proxy,
  with the visitor's `X-Forwarded-For` as sent, which the backend's brakes and sign-in record then
  believed. The rewrite is gone; a path `server.mjs` does not proxy is a page or the not-found page
  (`security-headers.test.ts` holds that no rewrite leaves this origin).
- **A request body is read only after the request is authenticated (#1758).** FastAPI reads a
  body before a route's dependencies run, so the session check comes first in two places:
  - *Backend.* `BodyAuthGate` (`app/api/body_gate.py`, registered in `main.py` inside the
    request-id middleware) runs `enforce_auth` itself for every `/api/v1` request that declares a
    body (`Content-Length` above zero, or `Transfer-Encoding`), with the database the routes get,
    and answers a refusal through the app's own `HTTPException` handler — same status, same
    envelope, before anything reads the body. The open routes (`_is_open_auth_path`) and `OPTIONS`
    pass straight through without a database session; a request it accepts still meets the
    route's own `enforce_auth`. An accepted write checks its session twice (one extra session
    lookup and idle-window touch per write).
  - *Frontend proxy.* `forwardApiRequest` (`lib/proxy-headers.mjs`, called by `server.mjs`) sends a
    body only once the backend asks for it (`Expect: 100-continue`; uvicorn asks when the app
    first reads, and the proxy waits a second before sending anyway to a backend that never asks),
    so a refused request reaches the backend without its body. It forwards at most a per-route
    limit (`apiBodyLimit`: the two receipt upload routes 11 MB, `POST /system/restore` 257 MB — a
    little over what each route takes — everything else 16 MB) and answers 413 above it: before
    forwarding for a declared length, at the limit for a chunked body. After an answer given
    before the body is complete it stops reading, ends the stream and closes the connection a
    second later, so the client reads the answer rather than a reset.
    A client's own `Expect: 100-continue` is answered by whoever decides about the body (#1779):
    `server.mjs` starts its listener through `createListener`, whose `checkContinue` listener stops
    Node from sending `100 Continue` itself. An `/api/*` request is handed to `forwardApiRequest`,
    which passes the backend's `100 Continue` on when the backend asks, and says nothing otherwise
    (the client sends when its own wait runs out, and the body goes the way above); any other path
    has no backend behind it and is answered 417. So a request over the limit, or one the backend
    refuses, is answered before the client was ever told to send.
    Its connections to the backend are kept alive by an agent of its own (`backendAgent`) that
    closes an idle one after `BACKEND_IDLE_MS` (4 s), before uvicorn's 5 s keep-alive runs out: with
    both at 5 s a request at that moment was written on a socket uvicorn was closing and got a 502
    from a healthy backend (`lib/api-backend-keepalive.test.mjs`).
  - *Public landing proxy.* `landing_static.py:_proxy` forwards at most `_MAX_BODY_BYTES` — the
    frontend proxy's 16 MB default, `test_landing_proxy.py` holds the two equal — and answers 413
    in the same error shape above it (#1779): before reading for a declared length, at the limit
    for a chunked body, so no more than the limit is held in memory.
  `tests/test_a_request_body_waits_for_its_session.py` (an ASGI `receive` that counts: none of a
  50 MB upload is read without a session; with a session or the machine token it is stored),
  `frontend/lib/api-body-limit.test.mjs` (what a stand-in backend was given, and what the proxy
  read), `frontend/lib/api-expect-continue.test.mjs` (when, if ever, a waiting client was told to
  send), `tests/test_landing_proxy.py` (what the landing read of a 50 MB body: nothing, or the
  limit).

### The frontend's render routes (#1351, ADR-0043)

- `/render/report-pdf`, `/render/report-template` (POST), `/render/period-label` and
  `/render/workbook-labels` run inside the frontend, which the `/api` proxy does not cover. They
  accept only a caller carrying the machine `API_TOKEN` as a bearer (`lib/render-caller.ts`,
  constant-time); the backend's `report_pdf_renderer` sends it. Without a configured token they
  refuse in production and allow outside it (development, tests). At most two renders run at
  once; a third gets 429.
- The render page itself (`newPdfPage`) closes every WebSocket before it connects
  (`routeWebSocket`; the per-request route never saw one), and `/render/report-pdf`, which prints
  HTML the caller sent, runs with page script off. Playwright's `evaluate`/`waitForFunction` and
  `page.pdf` work without page script; the template route renders our own React page and keeps it.
- `/render/report-pdf` also launches its browser offline (the offline browser arguments in
  `report-pdf-finish.ts`): every name and address resolves to "not found" before the resolver is
  asked, every request goes to a proxy that is not there, loopback included, and WebRTC's UDP is
  refused. Request interception alone was not enough:
  Chromium fetches a `<link rel="prefetch">` past `page.route` (measured 13 November 2026, one GET
  to a listener the frontend could reach). `report-pdf-egress.test.ts`, in the artefact tier,
  drives the route with every kind of link hint and counts the connections a loopback listener
  gets: none. The template route keeps the network, since it loads our own page from loopback.
- The renderer's Chromium runs without a sandbox of its own (`--no-sandbox`), as the frontend
  service's user `balance-frontend` (#1765): a user that cannot open `backend/.env` or
  `backend/data`, in a unit where neither is in view, with an environment of a few settings
  (four, and the three paths of the dashboard's certificate).

### Input, upload and computation limits (#2031)

One overview of what the app accepts and how much work one request may cause (ASVS V2.1.3, V5.1.1,
V15.1.3). Balance has one user, so a per-user limit is the installation's limit. The rate limits
and the wrong passwords per address count per client address (an IPv6 /64 is one, for the sign-in
brakes, the waitlist and the demo's file cap: one machine usually holds a whole /64; an IPv6 /48 is
one for the sync and assistant limits, as for the sign-in brake's networks, #2835); they and the
assistant's daily caps
are counted in the process's memory and start again at a restart, while the account lockout is kept
with the account in the database.
A megabyte (MB) is 1024 × 1024 bytes. Each row names where the limit lives as `path::symbol`, and
`backend/tests/test_security_limits_table.py` reads every one of them back from its file: a row
whose symbol was renamed or moved goes red. It checks that the symbol exists, not the figure:
change the row with the constant.

| Kind | What | Limit | Where |
|---|---|---|---|
| Upload | Receipt (either upload route) | 10 MB; the declared type (where one is sent other than `application/octet-stream`, which most browsers send for HEIC, #2119) and the first bytes must both be PNG, JPEG, WebP, HEIC, HEIF or PDF, and a file named or sent as a PDF must be one (415 otherwise, #2030); stored under a random name with the type its bytes prove and that type's suffix (#2119), served back as a download with that type | `backend/app/api/v1/endpoints/attachments.py::_MAX_BYTES`, `backend/app/api/v1/endpoints/attachments.py::_ALLOWED_CONTENT_TYPES`, `backend/app/api/upload_content.py::receipt_type` |
| Upload | Bank statement import | 5 MB and 10,000 rows; CSV, PDF, CAMT.053 XML, MT940, OFX/QFX or plain text, told by the first bytes: a PDF, or text (no NUL byte, no image; UTF-16 judged as the text behind its byte order mark, #2119, where a unit that decodes to no character is binary, #2153) that is not a web page, behind any HTML or XML reading of a leading comment, `<?...>` or doctype (#2153); a file named or sent as a PDF must be one; the one-step import and its preview take text only (415 otherwise, #2030); the reviewed import (preview and commit) refuses past the row cap while it reads the file, a CSV's records and an MT940 file's entries counted no further than one past the cap before a row is made (MT940 before the library reads the file, on the one-step import and its preview too, #2944; its tags bounded too, 100,000 to a file and 64 `:86:`/`:NS:` to an entry, #2947) and every other reader's result checked right after its parse, before any row is looked up, the same on the screen that keys an old import from its file (#2832) | `backend/app/api/upload_content.py::statement_refusal`, `backend/app/api/v1/endpoints/transactions.py::_IMPORT_MAX_BYTES`, `backend/app/api/v1/endpoints/transactions.py::_IMPORT_MAX_ROWS`, `backend/app/services/bank_statement_import.py::TooManyStatementRows`, `backend/app/services/statement_formats.py::count_mt940_entries`, `backend/app/services/statement_formats.py::_MT940_MOST_TAGS`, `backend/app/api/v1/endpoints/source_keys.py::_MAX_ROWS` |
| Upload | XML in a statement (CAMT.053, OFX 2.x) | read through defusedxml: a document that declares an entity is refused | `backend/app/services/statement_formats.py::_camt053_root`, `backend/app/services/ofx_statement.py::_xml_root` |
| Upload | Receipt image read by OCR (#2832) | 64 million pixels, measured from the image's header before it is decoded; past it the OCR is marked failed and no variant is built (Pillow alone only warns from about 89 million) | `backend/app/services/receipt_ocr.py::_IMAGE_MAX_PIXELS` |
| Upload | Scanned statement PDF (and a PDF receipt) | at most 24 pages read by OCR, each drawn at no more than 40 million pixels (the crop box, the size pdfinfo measures, is what is drawn; a page the file makes larger is drawn at the lower resolution that fits, and one that fits at no resolution is not drawn, so a PDF of a few hundred bytes cannot make poppler draw gigabytes), poppler stopped after 60 seconds for the page sizes and for each page; the text layer is read with a 30-second time limit | `backend/app/services/receipt_ocr.py::_BANK_PDF_MAX_PAGES`, `backend/app/services/receipt_ocr.py::_PDF_PAGE_MAX_PIXELS`, `backend/app/services/receipt_ocr.py::_POPPLER_TIMEOUT_S`, `backend/app/services/receipt_ocr.py::_pdf_text_layer_pages` |
| Upload | Statement to key old imports by (duplicates screen) | 5 MB; the statement import's check of the first bytes | `backend/app/api/v1/endpoints/source_keys.py::_MAX_BYTES` |
| Upload | Pension overview (UPO) CSV | 1 MB; text by its first bytes (415 under `upo.unreadable` otherwise) | `backend/app/api/v1/endpoints/investments.py::upo_import` |
| Upload | Database restore | 256 MB uploaded; an encrypted backup must hold one database file of at most 256 MB unpacked, checked from its header before it is unpacked; the SQLite header, an integrity check, the expected tables, the schema version and the live database's triggers and views by name and text, none more (#2102) and none fewer (#2155), before anything is replaced; one restore at a time (409) | `backend/app/api/v1/endpoints/system.py::MAX_RESTORE_BYTES`, `backend/app/api/v1/endpoints/system.py::_validate_sqlite_backup`, `backend/app/api/v1/endpoints/system.py::_restore_in_progress` |
| Upload | Enable Banking private key (PEM) | 64 KB, and it must parse as a private key | `backend/app/api/v1/endpoints/system.py::MAX_CERT_BYTES` |
| Input | Any request body through the dashboard proxy | 16 MB; receipt uploads 11 MB and the restore 257 MB, a little over what each route takes; 413 above it | `frontend/lib/proxy-headers.mjs::DEFAULT_BODY_LIMIT`, `frontend/lib/proxy-headers.mjs::BODY_LIMITS` |
| Input | Any request body through the public landing's proxy | 16 MB, 413 above it | `backend/app/landing_static.py::_MAX_BODY_BYTES` |
| Input | Report HTML sent for a PDF | 2,000,000 characters; with it at most 256 stylesheet links and 256 style blocks, more is a 422 (#2113), of which the first 32 and 40 are used | `backend/app/schemas/report_template.py::ReportPdfExportRequest.report_html`, `backend/app/schemas/report_template.py::ReportPdfExportRequest.stylesheet_hrefs`, `backend/app/schemas/report_template.py::ReportPdfExportRequest.inline_style_blocks` |
| Input | A note block's text in a report template | 500 characters | `backend/app/services/report_templates.py::NOTE_MAX_LENGTH` |
| Input | One reader preference (saved filters and the like) | 64 KB | `backend/app/models/reader_preference.py::READER_PREFERENCE_MAX_BYTES` |
| Input | Password at setup | 12 to 256 characters; user name 3 to 64 | `backend/app/schemas/auth.py::MIN_PASSWORD_LENGTH`, `backend/app/schemas/auth.py::SetupRequest.password` |
| Input | Categorisation rule pattern | 500 characters, and it must compile | `backend/app/schemas/rule.py::RuleBase.pattern` |
| Input | Assistant | a question 500 characters, a chat message 2,000 and 64 messages a turn (#2113), a remembered fact 500 | `backend/app/schemas/assistant.py::AssistantAskRequest.question`, `backend/app/schemas/assistant.py::ChatMessage.content`, `backend/app/schemas/assistant.py::AssistantChatRequest.messages`, `backend/app/schemas/assistant.py::AssistantMemoryCreate.content` |
| Input | Transaction list | 1,000 rows a page, a search of 100 characters, 100 ids in a comma-separated filter, 2,000 ids in a category order | `backend/app/api/v1/endpoints/transactions.py::list_transactions`, `backend/app/api/v1/endpoints/transactions.py::_MAX_FILTER_IDS`, `backend/app/api/v1/endpoints/transactions.py::_MAX_CATEGORY_ORDER` |
| Input | Bulk selections of transactions | 5,000 ids to reset, re-categorise or tag in one call, 100 rows to hide in one merge, 10,000 rows to hide or put back as a group | `backend/app/api/v1/endpoints/transactions.py::_RESET_MAX_IDS`, `backend/app/api/v1/endpoints/transactions.py::_MERGE_MAX_IDS`, `backend/app/api/v1/endpoints/transactions.py::_GROUP_MAX_IDS` |
| Input | Activity log | 500 rows a page | `backend/app/api/v1/endpoints/activity.py::_PAGE_MAX` |
| Input | A client's request id header | 64 letters, digits, dashes or underscores; anything else is replaced | `backend/app/main.py::_request_id_for` |
| Computation | Transaction export (CSV) | 50,000 rows; more is refused with 413, never cut short | `backend/app/api/v1/endpoints/transactions.py::_CSV_EXPORT_MAX_ROWS` |
| Computation | Duplicate scan | 50,000 pairs looked at, 200 groups returned, and the answer says when the bound was reached | `backend/app/api/v1/endpoints/transactions.py::_DUP_MAX_PAIRS`, `backend/app/api/v1/endpoints/transactions.py::_DUP_MAX_GROUPS` |
| Computation | Testing a rule against the ledger | 2 seconds in a worker thread (422 when it runs out), each field cut to 2,000 characters | `backend/app/api/v1/endpoints/rules.py::_RULE_TEST_TIMEOUT_SECONDS`, `backend/app/api/v1/endpoints/rules.py::_RULE_TEST_MAX_FIELD_LEN` |
| Computation | Re-filing the rows a saved rule matches | 5 seconds; past it the rule stays saved and the next sync re-files | `backend/app/api/v1/endpoints/rules.py::_REAPPLY_SCAN_TIMEOUT_SECONDS` |
| Computation | Bank text a pattern is matched against | 256 characters, against catastrophic backtracking | `backend/app/services/categorization_ml.py::_MAX_MATCH_LEN`, `backend/app/services/sepa_remittance.py::_MAX_MATCH_LEN`, `backend/app/services/merchant_lookup.py::_P2P_MAX_TEXT` |
| Computation | Rows a correction re-files in one request | 2,000 | `backend/app/services/correction_propagation.py::_MAX_ROWS` |
| Computation | One Tesseract read of a receipt image or a scanned statement page | 30 seconds; a read that runs out counts as no text, and the other reads still decide (#2113) | `backend/app/services/receipt_ocr.py::_TESSERACT_TIMEOUT_S` |
| Computation | Rows in a report block | 1 to 5,000; the money flow 2 to 24 a side | `backend/app/services/report_planner.py::_ROW_LIMIT_BOUNDS_DEFAULT`, `backend/app/services/report_planner.py::_ROW_LIMIT_BOUNDS` |
| Computation | A report formula | an exponent or a number of decimals at most 1,000 from zero, numbers of at most 15,000 bits | `backend/app/services/report_planner.py::_FORMULA_MAX_EXPONENT`, `backend/app/services/report_planner.py::_FORMULA_MAX_BITS` |
| Computation | PDF renders | two at once, a third gets 429; the backend waits at most 90 seconds for one | `frontend/src/lib/render-caller.ts::MAX_RENDERS`, `backend/app/services/report_pdf_renderer.py::generate_report_pdf_bytes` |
| Computation | One account's transaction listing from the bank | 50 pages | `backend/app/services/enable_banking.py::EnableBankingClient.iter_transaction_pages` |
| Computation | Nightly model proposals | 1,000 counterparties a night, the most used first | `backend/app/services/model_proposals.py::NIGHTLY_CAP` |
| Computation | One assistant read-and-act loop | 30 seconds, then a local answer | `backend/app/core/config.py::Settings.ASSISTANT_AGENT_BUDGET_SECONDS` |
| Computation | Calls out of the box | a cloud language model 20 seconds, a local one 120, the ECB rates 15 | `backend/app/services/llm_providers.py::_TIMEOUT`, `backend/app/services/llm_providers.py::_OLLAMA_TIMEOUT`, `backend/app/services/fx.py::_HTTP_TIMEOUT` |
| Computation | How long the dashboard waits for a read | 15 seconds, and once more a second later; 30 for the reads that probe the host, GitHub or a running sync; it says so rather than waiting on | `frontend/src/lib/read-deadline.ts::READ_DEADLINE_MS`, `frontend/src/lib/read-deadline.ts::SLOW_READ_DEADLINE_MS` |
| Rate | Sign-in, 2FA and the other credential routes | 10 a minute per address (429; an IPv6 /64 is one address, `backend/app/core/client_ip.py::rate_key`) | `backend/app/api/v1/endpoints/auth.py::_LOGIN_RATE_LIMIT`, `backend/app/api/v1/endpoints/auth.py::_LOGIN_RATE_WINDOW_S` |
| Rate | Wrong second factors at sign-in, and failed password changes, on the account | 5, then locked for 15 minutes (settings) | `backend/app/core/config.py::Settings.LOGIN_MAX_FAILED_ATTEMPTS`, `backend/app/core/config.py::Settings.LOGIN_LOCKOUT_MINUTES` |
| Rate | Wrong names and passwords at sign-in and in the setup wizard from one address (#2124, #2146, SEC-AUTH-1) | half the account's limit, rounded up (3 of 5), then that address is refused (429) for the lockout's 15 minutes; none counts on the account | `backend/app/api/v1/endpoints/auth.py::_address_share`, `backend/app/api/v1/endpoints/auth.py::_failed_passwords` |
| Rate | Password checks at sign-in for the whole installation, once its count of wrong names and passwords from all networks reaches the account's limit (SEC-AUTH-1) | one per interval, 1 second doubling with the count up to 10; an attempt waits at most 10 seconds for its turn, and one whose turn is further away is answered 429 (`login.busy`) at once and books nothing, whatever the password and the name; one IPv4 /24 or IPv6 /48 adds at most an address's share (3) to the count in a run; a completed sign-in (password and code, or passkey) or a quiet 15 minutes starts the count again; passkey sign-in and reset links are never braked | `backend/app/api/v1/endpoints/auth.py::_installation_failures`, `backend/app/api/v1/endpoints/auth.py::_prefix_shares`, `backend/app/api/v1/endpoints/auth.py::_next_turn`, `backend/app/api/v1/endpoints/auth.py::_INSTALLATION_DELAY_MAX_S` |
| Rate | Password sign-ins in flight at once from one IPv4 /24 or IPv6 /48 (SEC-AUTH-1) | 2; one more is refused (429) at once, before anything is checked | `backend/app/api/v1/endpoints/auth.py::_SIGN_INS_IN_FLIGHT_PER_PREFIX_MAX` |
| Rate | Password checks from one IPv4 /24 or IPv6 /48 once it has put its share on the installation's count (SEC-AUTH-1) | one per 10 seconds on the network's own clock, waited before the check; a turn further away than 10 seconds is answered 429 at once and books nothing; cleared with the count | `backend/app/api/v1/endpoints/auth.py::_NETWORK_INTERVAL_S`, `backend/app/api/v1/endpoints/auth.py::_network_turns` |
| Rate | Password sign-ins from a browser that brings a valid device token, which take no turn of the installation's bound (SEC-AUTH-1) | 5 per lockout's 15 minutes per device, then 429 | `backend/app/api/v1/endpoints/auth.py::_DEVICE_LANE_MAX` |
| Rate | Codes tried on one sign-in challenge | 3 wrong codes end it; it lasts 300 seconds | `backend/app/api/v1/endpoints/auth.py::_CHALLENGE_MAX_ATTEMPTS`, `backend/app/api/v1/endpoints/auth.py::_CHALLENGE_TTL_S` |
| Rate | Starting a bank sync | 5 a minute per address (an IPv6 /48 is one address, #2835) | `backend/app/api/v1/endpoints/sync.py::_TRIGGER_RATE_LIMIT`, `backend/app/core/client_ip.py::network_key` |
| Rate | Assistant | 60 questions a minute per address (an IPv6 /48 is one address, #2835); 200 cloud calls a day, 24 more for the digest and "Why?" (settings) | `backend/app/core/config.py::Settings.ASSISTANT_RATE_LIMIT_PER_MINUTE`, `backend/app/core/config.py::Settings.ASSISTANT_DAILY_CALL_CAP`, `backend/app/core/config.py::Settings.ASSISTANT_DIGEST_DAILY_CALL_CAP` |
| Rate | Waitlist (public) | 5 sign-ups, 10 confirmations and 10 unsubscribes a minute per address (an IPv6 /64 is one address); 200 sign-ups an hour from all addresses together; one confirmation mail per address a day (#2080) | `backend/app/api/v1/endpoints/waitlist.py::_SIGNUP_RATE_LIMIT`, `backend/app/api/v1/endpoints/waitlist.py::_CONFIRM_RATE_LIMIT`, `backend/app/api/v1/endpoints/waitlist.py::_UNSUB_RATE_LIMIT`, `backend/app/api/v1/endpoints/waitlist.py::_SIGNUP_HOURLY_CAP`, `backend/app/services/waitlist.py::_RESEND_AFTER` |
| Rate | Founding survey (public) | 5 survey answers a minute per client (IPv4 address or IPv6 /64) | `backend/app/api/v1/endpoints/founding.py::_SURVEY_RATE_LIMIT` |

### Accepted deviations from ASVS 5.0 level 2 (#1757)

Balance was measured against the 253 requirements of OWASP ASVS 5.0.0 levels 1 and 2 on
28 September 2026; the measurement and its counts are in #1757. On 4 October 2026 the owner
decided each open point: build it (#2027 the password policy, #2028 signing out the other devices
after a new second factor, #2029 security events, #2030 uploads known by their bytes, #2031 the
headers and the limits overview above) or accept it. The consistency rules for combined data
(V2.1.2, #2098) are listed with what enforces each and its test in `backend-architecture.md`. The
accepted points are below, each with the requirements it leaves open and the reason. Five of them are also the written policies those
requirements ask for: the session policy, the fix times for dependencies, the crypto inventory,
the data levels and the list of log destinations.

- **Sessions: the lifetimes as they are, and no maximum count (V7.1.1, V7.1.2).** A session ends 7
  days after its last request (`SESSION_IDLE_TIMEOUT_MINUTES`; every request moves the window on)
  and 30 days after its sign-in whatever happens (`SESSION_ABSOLUTE_TIMEOUT_MINUTES`, also the most
  it may be set to); expired rows are deleted nightly. NIST SP 800-63B asks more at its second
  level (revision 3: a new sign-in every 12 hours and after 30 minutes idle). Balance deviates on
  purpose: it reads bank data and cannot move money, it has one account on its owner's own devices,
  and every act that changes how one signs in, or hands over or replaces the whole database, asks
  the password and the current code again whatever the session's age — a passkey, an API key, a
  new authenticator, recovery codes, a new password, signing out everywhere, a backup download, a
  restore (the step-ups under *Passkeys, step-ups and the password*). The app lock asks for the
  passkey after five minutes out of sight, a convenience against a glance at an unlocked device
  and not an access control (below). The number of sessions at once is not limited: every sign-in adds one, a
  sign-in ends the session its own browser still held (#1767), and none ends because another
  began. One owner signs in on a phone, a laptop and a tablet, and a maximum would sign one of
  them out unasked or refuse the next. The owner sees every live session under Settings → Devices
  and sessions and signs out any or all; a new password ends all the others, and a new second
  factor offers to (#2028).
- **The session cookie carries the `__Host-` prefix wherever it carries `Secure` (V3.3.1, V3.3.3,
  SEC-AUTH-3).** One rule, `deps.py::session_cookie_name`: with `SESSION_COOKIE_SECURE` on, the
  default, and a request that came over https (its own scheme, or `X-Forwarded-Proto` from a trusted
  proxy; on the LAN the default since #1764), the cookie is `__Host-balance_session`; everywhere else
  it is `balance_session`, without `Secure`: behind a TLS proxy that `TRUSTED_PROXY_IPS` does not
  name, on a box with local TLS turned off, and on the development and test stacks at
  `http://localhost`, because a browser refuses a `__Host-` cookie without `Secure` and the
  sign-in would succeed with the cookie dropped. Either way it is host-only (no `Domain`),
  `Path=/`, `HttpOnly` and `SameSite=Strict`. The prefix makes the browser keep the cookie only from
  a secure answer for this very host, so no sibling host (a `Domain=` of the parent) and no
  plain-http answer can set or overwrite it, and none can sign the browser out by planting one.
  Each request is read under its own name alone (`presented_session_token`): over https a
  `balance_session` is never believed, whoever set it. **The migration, the safest of the two
  options:** an earlier version's `balance_session` over https is not honoured once, it asks for one
  sign-in; honouring it would have honoured a cookie anyone on a sibling host could have planted.
  That sign-in ends the old cookie's session as well as any `__Host-` one the browser held
  (`presented_session_tokens`, #1767) and deletes the old cookie; signing out deletes both names,
  the `__Host-` one with the `Secure` its deletion needs. Only the cookie under the request's own
  name decides that a sign-out clears the browser (`Clear-Site-Data`): over https a lone
  `balance_session`, which a sibling host may have planted, is expired on its own, with no
  `Clear-Site-Data` and the `__Host-` cookie untouched. Plain-http installs keep their cookie and
  stay signed in. Tests: `test_the_session_cookie_is_host_prefixed_over_https.py`. A sign-in still
  replaces whatever cookie it finds, and `SameSite=Strict`, `HttpOnly` and the CSRF
  token hold either way. The language cookie (`balance.locale`) holds the chosen language only and
  carries neither the prefix nor `Secure`.
- **Logs stay on the box (V16.4.2, V16.4.3).** Nothing sends Balance's logs to another system.
  Where they are:

  | Where | What | Kept | Read by |
  |---|---|---|---|
  | journald, `balance.service` | every record of the backend, through the redaction filter: failed and slow requests (method, route template, status, time taken, client address, subject — `user:` or `key:` and its id — request id), security events (#2029), errors with their traceback, the jobs, the startup line; JSON lines in production | the host's journald limits | root; the owner through Settings → Activity log (its Technical kind) and the logpack |
  | `backend/data/logs/balance.jsonl` | the same records, JSON | 5 MB and three rotated files | the backend's user (0600, in a 0700 folder); the logpack, and the activity log where the journal cannot be read |
  | journald, `balance-frontend.service` | the frontend server: its proxy (a replaced forwarded header), its listener, the PDF renderer's failures | the host's journald limits | root; the logpack |
  | database, `login_audit` | each sign-in step and each change to how one signs in (passkeys, API keys, the authenticator, recovery codes, the password, signing out everywhere), refusals included: event, outcome, user name, address, browser | 90 days (`LOGIN_AUDIT_RETENTION_DAYS`) | the owner, Settings → Activity log (Access) |
  | database, the activity log | one row per thing the owner or a job did | 30 days (`ACTIVITY_LOG_RETENTION_DAYS`) | the owner, Settings → Activity log |
  | `/var/log/balance/` | the installer's and the updater's output (#1894) | the ten newest of each | root |

  Accepted: a logically separate log system is a second machine for one owner to run and secure,
  and it would carry the box's activity off it, the trade ADR-0009 already declined for an error
  service. An operator who wants a copy elsewhere forwards journald with the host's own tools. The
  backend's user can rewrite its own file and the database, so a compromised backend can edit its
  traces there; the journal is root's. Nothing leaves the box by itself.
- **Fix times for vulnerable dependencies (V15.1.1).** The policy the repository already follows:
  - Every ready pull request that changes a manifest, a lockfile or an audit's own file (a draft skips
    the audits until it is marked ready), every merge-queue run and every night,
    `.github/workflows/dependency-audit.yml` reads the three lockfiles:
    `pip-audit` fails on any known vulnerability in the backend, `npm audit` on a high or critical
    one in the frontend's or the landing's production dependencies, `osv-scanner` on any in the
    three that its ignore list does not name. The audit checks are required on main, so a
    new advisory stops every merge until it is dealt with. The pull request's skip decision runs
    on a self-hosted slot; the merge queue's audits, on GitHub's runner and never skipped by it, are
    the backstop before main.
  - Any severity, development dependencies included: fixed or ignored before the next merge, since
    `osv-scanner` fails on every advisory its ignore list does not name. Critical and high: fixed
    on main within 30 days at the latest (the target `SECURITY.md` sets for a reported
    vulnerability), merge or no merge. Medium and low: no date of their own; the next merge, or
    Dependabot's next round once a fixed release is seven days old, brings the fix.
  - No fixed release yet: an ignore with its reason, in `.osv-scanner.toml` with a hard end date
    (`ignoreUntil`), never open-ended; `pip-audit` takes one only as `--ignore-vuln` with the
    reason beside it, and none stands today.
  - Without an advisory: Dependabot proposes updates weekly for the backend, both npm trees and the
    workflows' actions, never a release younger than seven days (#1039); patch and minor updates
    merge by themselves once the required checks are green, majors by hand. A security fix that
    cannot wait is bumped by hand.
  - A box gets a fix by updating to main (Settings → System, or `docs/self-hosting/updating.md`).

  Two pieces no lockfile holds have a check of their own (V15.1.2, V15.2.1, #2097). The API
  reference's Scalar bundle: `backend/scripts/install_scalar_assets.sh` downloads it at a fixed
  version and keeps it only when its SHA-256 is the one recorded beside that version (#2113),
  npm's own file, since the package's bare URL is minified by jsDelivr on the fly; a download or a
  copy already present that differs is removed. The page names the same SHA-256 as the script's
  integrity, so the browser runs neither a copy changed after the install nor a changed one from
  jsDelivr, where `/api/scalar.js` sends it when no copy is present: that same file at that
  version, read across origins with CORS. The script's address carries the hash too, so a copy a
  browser cached under an older pin is fetched again rather than refused. A new version changes
  the installer and `main.py` together, or `tests/test_scalar_bundle_is_pinned.py` fails. Its
  advisories: `scripts/check_scalar_advisories.py`, a step of the audit job above, reads that
  version out of the installer and asks OSV, the database osv-scanner reads, about exactly that
  version of the npm package; one advisory fails the job, and so does a query that could not run
  (#2175).

  The PDF renderer's Chromium, which Playwright's npm package downloads and which no advisory
  database lists: `scripts/check_renderer_chromium.py`, a step of the audit job above, reads the
  build out of the `playwright-core` that `frontend/package-lock.json` pins (its hash checked),
  names it (Chromium 153.0.8010.12 from `playwright-core` 1.63.0 on 6 October 2026), and fails
  once a newer stable `playwright-core` has been out for more than 30 days, the fix time for a
  critical or high flaw: Chrome ships its security fixes in its releases, and a Playwright release
  is how they reach this Chromium (`tests/test_renderer_chromium_audit.py`). Accepted: a Chrome fix reaches the renderer only with
  the next Playwright release, which came every five to nine weeks in 2026, so it can take longer
  than 30 days. The renderer prints only this box's own report, reaches nothing outside the
  frontend, runs no script in HTML a caller sent, and runs as a user that reads none of the
  backend's secrets or data, though without Chromium's own sandbox (*The frontend's render
  routes* above).
- **No SBOM per installation (V15.1.2).** A CycloneDX SBOM of the production dependencies of the
  backend, the frontend and the landing is made, attested and published with every tagged release
  (the `sbom` job of `.github/workflows/release.yml`). Since #2085 a box runs the release its
  updater moved it to, which those SBOMs describe; a box past the newest release, or on the update
  channel `main` (the development box), runs a commit of main that no published SBOM describes
  exactly. Accepted: its inventory is the three lockfiles at that commit (`backend/uv.lock`, `frontend/package-lock.json`,
  `landing/package-lock.json`), which pin every version with its hash, which the audits above
  read, and from which the `sbom` job's commands make the same CycloneDX files for any commit.
- **Crypto inventory, and keys that live until they are replaced (V11.1.1, V11.1.2, V11.2.2,
  V11.2.3).** Every key, secret and primitive an installation holds, and where each is made
  (`backend/tests/test_security_crypto_inventory.py` reads every `path::symbol` back):

  | Key or secret | Made from | Primitive | Kept | Lifetime | Code |
  |---|---|---|---|---|---|
  | `SECRET_KEY` | the installer: 32 random bytes, as hex | the input of every HKDF-SHA256 and HMAC-SHA256 below | `backend/.env` (0600, the backend's user) and its backup ring; never the frontend's; the demo has a key of its own | until the owner rotates it (`scripts.rotate_secret`), which re-encrypts what is stored | `backend/app/core/config.py::Settings.SECRET_KEY` |
  | The stored-secret key: authenticator secrets, the SimpleFIN access URL | HKDF-SHA256 of `SECRET_KEY`, label `balance-totp-secret-v1` | Fernet: AES-128-CBC with HMAC-SHA256, encrypt-then-MAC | derived in memory, never stored | the `SECRET_KEY`'s | `backend/app/core/security.py::encrypt_secret` |
  | The channel key: notification channel addresses | the same, label `balance-notification-channel-v1` | Fernet | in memory | the `SECRET_KEY`'s | `backend/app/services/notification_channels.py::encrypt_channel_target` |
  | The backup key: the encrypted `.bkp` download | the same, label `balance-backup-v1` | Fernet, a chunk at a time | in memory | the `SECRET_KEY`'s; a `.bkp` that left the box opens only under the key it was made with | `backend/app/core/security.py::encrypt_fernet_file` |
  | The copies' server key: every copy of the database in `backend/data/backups/` (#2081) | the same, label `balance-backup-server-slot-v1` | AES-256-GCM wrapping each copy's own random 256-bit data key and the `SECRET_KEY` the copy was made under; the copy is AES-256-GCM in 1 MiB chunks under that key, each nonce the copy's prefix, the chunk's number and a last-chunk mark | in memory; the wrapped data key in the copy's header | the `SECRET_KEY`'s; a rotation wraps every copy's slot again, only the header changes | `backend/app/services/backup_cipher.py::_server_slot` |
  | The key-check key: `key_check.json` beside the database, which proves a key opens the data without a row read (MA-015) | the same, label `balance-key-check-v1` | HMAC-SHA256 over the label and a nonce of 32 random bytes, checked in constant time (`python -m app.cli.key_check verify <file>`) | in memory; the file (0600) holds only the nonce and the MAC, written at start when missing or of an older format and only once the running key opens the database's SECRET_KEY-derived values (or it holds none, #2708), never over a mismatch | the `SECRET_KEY`'s; a rotation writes the file again once the database is committed | `backend/app/core/key_check.py::_mac` |
  | Recovery key (#2081) | the owner's: an X25519 private key of 32 random bytes, written as base32 in groups of four, made by setup when the installation has none (`auth.setup_confirm`) or behind the step-up under Settings → System (`POST /system/backup/recovery-key`), returned in that one answer and shown once | per copy an ephemeral X25519 key, HKDF-SHA256 of the shared secret (label `balance-backup-recovery-slot-v1`), AES-256-GCM over the copy's data key and the `SECRET_KEY` it was made under; a new key seals every copy on the host to it through the server's slot (`set_recovery_slot`) | the public half and its date in `app_settings` (`backup.recovery_public_key`); the private half never on the server, in no file, table or log line (`test_the_recovery_key_is_shown_once.py`) | until the owner makes another; the off-site copies already sent keep the old one until their retention removes them | `backend/app/services/backup_recovery_key.py`, `backend/app/services/backup_cipher.py::new_recovery_key` |
  | The model key: the categorisation model's signature | the same, label `balance-ml-model-signature-v1` | HMAC-SHA256 | in memory | the `SECRET_KEY`'s; after a rotation the model is refused and the next sync trains a new one | `backend/app/core/security.py::ml_model_signature_key` |
  | Signed tokens: the sign-in challenge, a new authenticator's pending token, the waitlist's confirm and unsubscribe links | the backend, under `SECRET_KEY`; the waitlist's links under the waitlist's own key, sealed under `SECRET_KEY` (#2080) | HMAC-SHA256, checked in constant time before the content is read; a waitlist link's MAC cut to 128 bits | the browser, the mail | 300 seconds, 600 seconds; a new password or signing out everywhere voids a challenge; a link until its row goes | `backend/app/core/security.py::sign_login_challenge`, `backend/app/core/pending_totp.py::sign_pending_totp`, `backend/app/services/waitlist_key.py::token` |
  | Password | the owner: 12 to 256 characters, not a common or guessable one (#2027) | Argon2id at argon2-cffi's defaults (RFC 9106's low-memory profile), rehashed at sign-in when those defaults change | the hash, in the database | until the owner sets a new one; it never expires | `backend/app/core/security.py::hash_password` |
  | Recovery codes | ten codes of 10 hex characters (40 bits each) from `secrets` | Argon2id | the hashes, in the database | each spent once; a new set replaces them, the host's 2FA reset deletes them | `backend/app/core/security.py::generate_recovery_codes` |
  | Authenticator (TOTP) secret | 160 random bits | TOTP: 6 digits, 30-second steps, one step either side, each step taken once | encrypted under the stored-secret key | until a new authenticator or the host's 2FA reset | `backend/app/core/security.py::generate_totp_secret` |
  | Session token and its CSRF token | 48 random bytes (384 bits); the CSRF token 43 characters of the same generator | SHA-256 of the session token is stored, never the token | the cookie in the browser, the hash in the database | 7 days idle, 30 at most; a new one at every sign-in and re-confirmation (#1767) | `backend/app/core/security.py::generate_session_token` |
  | Machine `API_TOKEN` | the installer: 32 random bytes, as hex | compared in constant time | `backend/.env`, and the frontend's copy for its render routes (#1765); the demo gets an HMAC of it | until the owner changes it | `backend/app/core/config.py::Settings.API_TOKEN` |
  | Named API keys | 32 random bytes | SHA-256 is stored, and a 12-character prefix shown | the hash, in the database; the key is shown once | the expiry the owner set, if any; signing out everywhere, a new password, a reset link and the 2FA reset switch every key off | `backend/app/services/api_key_service.py::_generate_key` |
  | Passkeys | the owner's authenticator; the server holds the public key | EdDSA, ES256 or RS256 (py_webauthn's defaults), user verification required; a challenge lives 300 seconds and is spent once | the public keys, in the database | until deleted, one or all behind a step-up; signing out everywhere, a new password, a reset link and the 2FA reset delete them | `backend/app/services/webauthn_service.py::_create_challenge` |
  | The bank link's state, a render session's id | 32 random bytes each | compared, spent once | the backend's memory | 15 minutes; 300 seconds | `backend/app/api/v1/endpoints/sync.py::_issue_oauth_state`, `backend/app/services/report_render_session.py::create_render_session` |
  | CSP nonce | a random UUID per page (122 random bits) | — | the page | one answer | `frontend/src/proxy.ts::proxy` |
  | Enable Banking private key | the owner or Enable Banking's portal: RSA of 2048 bits or more (#1791) | RS256, JWTs that live one hour | `backend/data/certs/` (0600, the backend's user), the three keys it replaced beside it | until the owner uploads another; the certificate registered at Enable Banking ends it | `backend/app/services/enable_banking.py::_signing_key` |
  | SimpleFIN access URL | the bridge, in exchange for the setup token | a user and password sent as Basic auth, over https only | encrypted under the stored-secret key | until disconnected, or revoked at the bridge | `backend/app/services/simplefin.py::split_access_url` |
  | Web push (VAPID) key | generated at the first start with push on | EC P-256, ES256 | `backend/.env`, never the frontend's | until removed; a new key needs every device to subscribe again | `backend/app/services/push_notifications.py::auto_generate_vapid_keys` |
  | Local certificate authority | the installer, through its TLS script | EC P-256, SHA-256, name constraints on the box's names | `/etc/balance/tls/`, root's (0600), out of the frontend unit's view | 10 years; a new one only on request, since every device must trust it again | `scripts/local_tls.sh::make_ca` |
  | Dashboard certificate | signed by that authority | EC P-256, SHA-256; TLS 1.2 and 1.3 at Node's defaults | the key 0640, `root:balance-frontend` | 397 days, renewed 30 days before by `balance-tls-renew.timer` | `scripts/local_tls.sh::issue_leaf` |
  | Off-site copy | the owner's rclone *crypt* remote, around the newest copy with its recovery slot only (#2081) | rclone crypt's own cipher | the password in root's `rclone.conf` | the owner's | `scripts/backup_offsite.sh::refuse` |

  Accepted, three ways. *No fixed crypto-period* (V11.1.1): a key lives until it is replaced, as
  the table says. Rotating `SECRET_KEY` re-encrypts what is stored and is safe on any day, but it
  voids every exported backup, every open challenge and unsubscribe link and the model's signature,
  so it is the owner's act after a reason (a leak, a shared `.env`, a box changing hands), not a
  timer's; what lives briefly has its life in the table, and the certificate renews itself. No
  private key is shared beyond the service that uses it: the authority's is root's, the
  certificate's the frontend's group's, the Enable Banking and push keys the backend's. *Fernet is
  fixed in the code* (V11.2.2): a stored value names no algorithm beyond Fernet's version byte.
  Changing the cipher is a code change and a re-encryption, the one the rotation already makes in
  one transaction (`core/key_rotation`), and each derived key carries a versioned label for a
  successor to sit beside. *The Enable Banking key may be RSA-2048*, about 112 bits of security
  against the 128 asked (V11.2.3): it signs one-hour assertions to one party, which checks them
  against the certificate the owner registered, and Balance takes any longer RSA key (3072 bits
  reaches 128).
- **Data levels (V14.1.1, V14.1.2, V14.2.4).** The app treats what it holds at three levels, and
  each has its rules:

  | Level | What | Rules |
  |---|---|---|
  | 1. Secrets | the keys and credentials of the crypto inventory, and the third-party credentials in `backend/.env` (the mail password, the assistant providers' keys, the payment provider's key) | shown at most once, where the owner must copy it (a new API key, the recovery codes, the backups' recovery key, a new authenticator's QR code); never in a log line or a stored error, and the settings answer only whether one is set (`GET /system/config`); stored hashed where the app only compares, encrypted where it must read it back, else in a file only the service that uses it can read; never in the frontend service's environment beyond `API_TOKEN` (#1765); the ones that sign in (passkeys, API keys, the authenticator, recovery codes, the password) made or replaced only behind a step-up |
  | 2. Personal and financial | the ledger and everything about the owner's money and the people in it: accounts, balances, transactions, counterparty names and IBANs, notes, receipts, statements, reports, budgets, the bank session's payload, the assistant's conversations and memory; the login audit's addresses and browsers; on the public instance, the waitlist's addresses | personal data under the GDPR. Kept on the box, in the database and `backend/data`, readable by the backend's user only and not encrypted at rest (`docs/ARCHITECTURE.md`, the honesty note); answered only to an authenticated caller, with `Cache-Control: no-store`; masked in every log line and stored error (`core/redaction.py`), except a client's network address, which the access line and a security event write in clear so that a refused request can be tied to where it came from (#2113, #2096); what leaves the box, and for whom, is the integrations catalogue (`backend/app/services/integrations_catalog.py`, Settings → System), and the off-site copy goes encrypted or not at all; emptied from the browser at sign-out (#1763); kept as long as the owner keeps it, its logs and archives by their retention settings |
  | 3. Operational | what describes the system and not the money: counts, ids, versions, route templates, status codes, timings, request ids, setting names and switches, the schema revision | may be logged, shown in Settings → System, packed in the logpack and sent in an alert |

  A token the browser holds carries nothing of the first two levels in the clear: the sign-in
  challenge holds the user's id, an expiry, a nonce and a keyed stamp, and the pending
  authenticator token holds the new secret encrypted.
- **No virus scan of uploads (V5.4.3).** Receipts, statements, a restore and the Enable Banking key
  are not scanned by an antivirus engine. Accepted: every upload comes from the signed-in owner (no
  body is read before the session is checked, #1758) and goes back to that owner only; nothing in
  one is run or served to anyone else. In the public demo every visitor is the one demo user, and
  what visitors upload there is counted and emptied every night (#2017). Each kind is checked for what it claims to be (#2030 and the
  limits overview above): a receipt's first bytes must be an image or a PDF, and it is served back
  as a download with that type and `nosniff`; a statement must read as text or a PDF; a restore
  must be a SQLite database that passes an integrity check and carries Balance's tables and schema
  version; the key must parse as an RSA key. A scanner would be a resident service on every box,
  with a daily download of signatures from a third party, for files only their owner opens.
- **The installation is a git checkout (V13.4.1).** `/opt/balance` holds `.git`: the update
  fast-forwards `main` to the newest release (a `git pull --ff-only` on the update channel `main`,
  #2085) and rolls back to the commit before when its smoke check fails
  (`scripts/apply_update.sh`), the version shown is read from git (`backend/app/core/version.py`),
  and the backend does not start from a named branch other than main
  (`backend/scripts/check_live_branch.py`). Accepted, because nothing serves the tree: the backend
  listens on loopback and serves the API and one named file (`/api/scalar.js`), the frontend its
  build and the files of `frontend/public/` by name, the landing `landing/dist`. `.git` holds the
  code's history and nothing more: `.env`, the database and the keys are ignored by git, and the
  secret scans refuse a commit that carries one.

### systemd service hardening (non-root + sandboxed)

- The backend runs as the dedicated **non-root system user `balance`** (`User=balance`,
  `Group=balance`), the frontend as a user of its own, **`balance-frontend`** (#1765) — never root —
  so an app compromise can't act as root on a host holding decrypted bank data. Files it writes are its own alone: `UMask=0077` in both units, and the
  hardening step sets `backend/data` to 0700/0600 once (#1352). It sets that mode, and those of
  `.env`, its ring and the Enable Banking keys, as the service user, after giving it the tree
  (#2162): chmod follows a link, and as root it changed whatever file a link that user put at one of
  those names pointed to. `check_systemd_hardening.py` requires
  the `UMask` (ADR-0043). Three writers that run outside the units create their files 0600 themselves
  (#1596): the pre-update snapshot of `scripts/apply_update.sh`, which the in-app button starts in
  a transient unit without that `UMask`; the copy a repair takes first
  (`backend/scripts/_repair_backup.py`); and the audit CSV of
  `backend/scripts/reset_manual_balances.py`.
  Sandboxing: `NoNewPrivileges`, `ProtectSystem=strict`, `ProtectHome`,
  `PrivateTmp`, empty `CapabilityBoundingSet=`, `RestrictAddressFamilies=AF_INET AF_INET6
  AF_UNIX`, `Protect{KernelTunables,KernelModules,ControlGroups}`, `RestrictSUIDSGID`,
  `LockPersonality`. The **backend** also has `SystemCallFilter=@system-service` and
  `ReadWritePaths=/opt/balance/backend/data /opt/balance/backend/.env` (only the data dir and
  the `.env` the system-config endpoint rewrites are writable; all code is read-only).
  **Everything the app writes therefore lives under `backend/data/`** — the database, its own
  snapshots, report archives, uploaded receipts (`data/attachments/`) and the Enable Banking key
  (`data/certs/`). The last two were outside it until 5 September 2026 and simply could not be
  written on a hardened install; they moved rather than the sandbox widening, because the in-app
  update runs as `balance` and cannot install a unit (ADR-0014), so a repair needing a unit change
  reaches nobody. Rows and files written before the move are still read from
  `backend/storage/attachments/`; `services/local_files.py` copies them across once at startup and
  `apply_update.sh` removes the old tree on a later update, once nothing points into it — counted in
  the database file the update resolved for its pre-update copy, and kept when that file is missing
  or cannot be read (#2234). The count is the app's own (#2260): `backend/scripts/legacy_attachment_rows.py`,
  which the relocation filters by too, opens the database read-only, resolves every row as the app
  does (an absolute path included) and answers one integer; anything but a clean 0 keeps the tree.
  Run by root, the count runs as the database file's owner, because even a read-only open of a WAL
  database creates its `-wal` and `-shm`, and root-owned ones lock the service out; the owner is
  that of the file a link points at, and an owner root cannot name keeps the tree. A database, a
  data folder or its `certs/` or `attachments/` that resolves inside `backend/storage/` keeps it
  too, whatever the count says, and so does any link or mount point below `backend/storage/`, since
  something may be reached through it, and a `backend/storage/` that is itself a link, since a
  configured path may be spelled through it. Paths alone miss a bind mount whose source lies in the old
  tree, a link to one file in it, a link deeper in the data folder and a hard link, so what the data
  folder, the database and the paths the `.env` may set elsewhere (`ENABLE_BANKING_CERT_PATH`,
  `ENABLE_BANKING_SESSION_FILE`, `REPORT_ARCHIVE_DIR`, `REPORT_SHARE_MOCK_DIR`, `SMTP_PASS_FILE`,
  `LANDING_DIST_PATH`, and the frontend's `TLS_CERT_FILE`, `TLS_KEY_FILE` and `TLS_CA_FILE`, a
  relative one from every folder that reads it: `backend/`, `frontend/` and the bundle the service
  runs, `frontend/.next/standalone/`) reach, links followed, is also compared with the old tree by
  device and inode: one shared file, a
  walk that cannot finish or a `.env` the update cannot read keeps it. The count does the same per
  row: a row whose path lies outside the tree but whose file is one the tree holds (a hard link, a
  bind mount from inside it) counts; the tree's devices and inodes are the update's own walk of it,
  handed to the count on stdin, so the count itself lists no directory. The old `backend/certs/` is removed only once
  `backend/data/certs/balance.pem` exists and `ENABLE_BANKING_CERT_PATH` points under
  `backend/data/certs/`, and it is kept while it is itself a link, holds a link or a mount point, or
  shares a file with any of those paths, the `.env` itself included. A removal that fails half
  way is reported and the update goes on; what is left goes on a later update. At startup a legacy row the sandbox may not even stat is skipped, never the pass.
  **A third directory got there by accident** and is repaired the same way: a `.env` written
  from a `.env.example` that carried a field's unrendered default made installs create
  a directory under `backend/` whose name is `BASE_DIR` plus a trailing space, and archive
  reports into it — outside `ReadWritePaths`,
  so archiving failed, and untracked inside the repo tree, so `git clean` would have taken the
  reports with it. `config.py` refuses such a value and says so, `report_archives.py` still
  reads the root it named so nothing already written is stranded, and `local_files.py` carries
  the files across; the generator refuses to emit an unrenderable default at all. The
  **frontend** omits `SystemCallFilter`/`RestrictNamespaces` (they break the headless-Chromium
  PDF export) and writes only `.next/cache` + `.playwright-browsers` — both the backend user's, so
  in practice nothing: `install.sh` and `apply_update.sh` fill the browser directory as `balance`,
  and the unit's `install_pdf_renderer_deps.sh` only checks it from there.
- **What the frontend service gets (#1765).** It serves the LAN and runs the PDF renderer, so it
  holds only what it reads. `User=balance-frontend`: `backend/.env` is 0600 and `backend/data`
  0700, both the backend's, and the hardening step sets `.env` and its ring (`.env-backups/`,
  0700/0600) that way on every run — the installer created `.env` from the example at 0644.
  `InaccessiblePaths` takes `.env`, `.env-backups` and `data` out of the unit's view whatever their
  modes, and `ProtectProc=invisible` hides the backend's processes from its `/proc`. Its
  environment is a recorded allowlist: `EnvironmentFile=-/opt/balance/backend/.env.frontend`, which
  holds the lines of `.env` named in `backend/app/core/frontend_env.py` (`API_TOKEN` for the render
  routes, `EXPOSE_HOST`, `TRUSTED_PROXY_IPS`, `DEMO_INSTANCE`) and nothing else — never
  `SECRET_KEY`, the VAPID private key, an assistant or mail key. The backend writes it: at every
  start (`ExecStartPre=-… scripts.write_frontend_env`, and the frontend unit is `After=` the
  backend) and after every save in Settings → System (`system._upsert_env`), always in place, so
  the owner, group and mode the hardening step gave it hold — `balance:balance-frontend` 0640, the
  backend's user writes, the frontend's group reads. Root sets them on the file it opened without
  following a link, after `backend/` is that user's, and stops at a link or a second hard link there
  (#2190): a chown through a link to `/etc/shadow` handed that file to the user
  (`tests/test_hardening_frontend_env_refuses_a_link.py`). The backend unit may write that one file
  (`ReadWritePaths=-…/.env.frontend`) and never creates it; a save on an install without it leaves
  it absent. `scripts/check_systemd_hardening.py` refuses a frontend unit that loads another file,
  sets an `Environment=` name the gate does not list, or leaves the three paths in view, and holds its copy of the file's allowlist equal to the module's
  (`tests/test_frontend_service_separation.py`). Until `install.sh` installs the new units, a box
  runs the old frontend unit and `server.mjs` falls back to the file the backend reads.
- **A root job runs no file the service user can rewrite (#1930).** The tree under `/opt/balance`
  is `balance`'s, so a unit that runs as root runs a root-owned copy outside it, which `install.sh`
  puts in place on every run: the certificate renewal `/usr/local/sbin/balance-local-tls` and the
  off-site backup `/usr/local/sbin/balance-backup-offsite` (each given the install directory as an
  argument). A
  root-owned file inside the tree is not enough: its folder is `balance`'s, so the service user can
  rename it away and put its own in its place. The off-site unit stays root on purpose: root's `rclone.conf` holds the crypt password
  and the storage's credentials, out of the service user's reach, so a compromised app can neither
  read the copies off the box nor delete them. A unit an operator set up before has its `ExecStart`
  pointed at the copy by the next installer run, its destination lines left alone. The script
  writes its stamp into `backend/data` as that directory's owner (`runuser`), so a link put there
  aims no write of root's; a stamp that owner does not own (one root's script from the tree left) is
  removed first, and a write that still fails says so in the journal. What it runs as that owner,
  the stamp and the backend's script that makes what leaves (#2081), starts with an empty
  environment (`env -i`), as the restore helper's steps as the owner do: the unit's environment
  may carry the storage's credentials, which that user's code, or its `/proc`, would read.
  `scripts/check_systemd_hardening.py` refuses a unit in `deploy/systemd/`, or either app unit, that
  runs as root (no `User=`, or `User=root`) a file under the install tree, with no exception by name
  and failing closed: any word of an `Exec…=` line that names a path under the tree once `//`, `.`
  and `..` are resolved (`nice -n 10 /opt/balance/…`, `/opt//balance/…`), and any relative word but
  the command, an option or a number from the unit's working directory (`/` when it names none;
  `flock <lock> scripts/x.sh` from `/opt/balance`), the bare install directory as an argument being
  no file. Every copy root takes out of the tree is taken before the tree is handed over (#2190):
  the hardening step installs the units before `do_chown`, and step 6 of the installer copies the TLS tool, the off-site script and the
  renewal's and the health check's units into a folder only root reads before it runs that step, and
  installs them from there. Taken after, the service user could rewrite one first, and a unit's
  `ExecStartPre=+…` ran as root (`tests/test_root_copies_come_before_the_hand_over.py`).
- **Root writes no copy of `.env` through a link (#2093).** `install.sh` copies and prunes `.env`
  and runs `rotate_secret --auto` and `heal_env_defaults --auto` (as root until the service user
  exists, see below), in a tree the service user could write until step 3's `chown`, which leaves a
  link a link and a mode a mode. Before any of them writes, moves or prunes a copy,
  `backend/.env-backups` must be a folder, not a link, belong to `backend/`'s owner or to the user
  running the step, and hold no link, and neither it nor the folder of `.env` may be a link or
  writable by group or others: whoever may write either can put the link down after the check. Nor
  may `.env` itself be a link (#2162): the writers copied the file it named into the ring, and the
  heal and the installer's own writes to `.env` went through it (`_refusal` in
  `backend/scripts/_env_sidecars.py`, the same tests in the installer's `.env` block); otherwise the
  step stops and names the reason. The Python writers make the ring 0700, as the hardening leaves
  it. The heal also leaves `data/env-backups` alone when it or `data/` is a link or a folder of
  another user than those two, and moves each old copy by its content into a new 0600 file, opened
  without following a link (#2162): `data/` is the service's, and a copy that became a link after
  the listing was renamed into the ring and made 0600 through, or across file systems copied from
  the file it named. Before, a link at the ring had root copy every key into a folder that user
  chose and prune there, and a link inside the ring had root write `.env` through it. The rotation
  was already stopped at a link to the ring, by `git check-ignore` and for the wrong reason.
- **Root runs no Python of the service user's (#2162).** Between installs `backend/` is that user's,
  the venv and the interpreter in `backend/.uv-python` included, and what it put there outlives step
  3's `chown`: `uv sync --frozen` leaves a `.pth` file it does not know, which root then ran in
  every `uv run` of step 4. Once the service user exists, step 4 hands it what that Python writes
  after its own `.env` writes (the held list in `install.sh`: `.env`, its ring, `data/`, the venv
  and the two uv folders, and the folder `backend/` itself, where the key heal replaces `.env`
  through a file beside it) and runs the backend's Python as that user (`backend_build`: `uv sync`;
  `backend_run`: the key heal, the encryption of the copies, the `.env` heal, the migrations, `init_db`, the opt-in
  categorisation reset), with the uv cache and the managed Python an update gives it in `backend/`
  and its home in that cache; then all of it is the installer's owner's again for steps 5 and 6. The
  code root runs and installs there, `backend/scripts` and `backend/balance.service`, is never that
  user's to write, because the `chown` back would keep whatever content, mode and link it left
  there. So, once it is back, the step's first check runs again (a `backend/` or ring that user made
  writable to others, or a link at `.env`, stops the run before step 5 writes `.env` as root), and
  the rest of `backend/`'s top must be what it was, entry by entry with its inode, owner and change
  time (`backend_top`): an entry moved, replaced or added there stops it too. A first install has no
  service user yet and runs those as before (`tests/test_install_runs_no_python_as_root.py`).
- **The old backend is stopped while the tree is not the service user's (#2189).** From step 3's
  `chown` to step 6's restart the tree is the installer's owner's, but for what step 4 lends the
  service user, and step 4 migrates the database. An update stops both services just before that
  `chown`, after the refusals of step 3 (#1362), so a refused run leaves Balance running; step 6's
  restart starts them again. Before, the old backend ran through it and its scheduled jobs failed
  on `Permission denied` for minutes (`tests/test_install_stops_balance_before_the_hand_over.py`).
  `scripts/apply_update.sh` has no such window: on a hardened install it runs as the service user
  and changes no owner (its hardening step needs root, and does nothing as that user).
- **Root runs no git in the installation once the service user exists (#2190).** Between runs the
  repository is that user's, `.git/config` and the hooks included, and git runs what they name
  (`core.fsmonitor` on a status, a hook, `core.sshCommand`, an upload-pack, a credential helper).
  `install.sh` runs every git of its own in `/opt/balance` (`repo_git`: step 1's header fetch,
  step 3's fetch and reset, the version reads) as that user, from `/`, with `safe.directory` set for
  that call only; a tree a stopped run left to root is handed back to it first. Neither the
  installer nor the hardening step adds the checkout to the system-wide `safe.directory` any more,
  which had switched git's own guard off for root, nor, since #2220, `scripts/apply_update.sh` on
  a root run; step 3 of the next install removes an entry an earlier run added
  (`tests/test_no_run_marks_the_installation_safe_for_every_user.py`). That root run, a legacy
  install's update, gives the tree to the service user in its own hardening step, so its git after
  that step (the rollback's `rev-parse` and `reset`, the deploy tag) runs as the tree's owner
  (`tests/test_update_git_after_the_hardening_step.py`), and since #2238 so do the rollback's
  `uv sync`, `npm ci`, builds and schema read, with the HOME a run as that user gives itself: as
  root they left files in the venv, node_modules and the build that user's next update could not
  replace (`tests/test_update_rollback_builds_as_the_tree_owner.py`). A first install clones as
  root, as before (`tests/test_install_git_runs_as_the_service_user.py`).
- **Step 3 leaves root no code the service user could still change (#2190).** Its `chown -R` keeps
  every mode, and git tracks no folder's: after it `chmod -R go-w` closes a folder that user opened
  to everyone, where a process of its own (step 4 runs the backend's Python as it) could otherwise
  replace a script before step 5 runs it as root. And where the service user exists, a run from
  inside the installation that does not update (an untracked file on a path the update writes)
  stops instead of building the code already there, which that user could have committed or changed
  (`tests/test_install_runs_no_code_the_service_user_could_change.py`).
- **Root builds only the code it read itself (#2220).** The service user's git configuration decides
  more than what that git runs: where its fetch goes (`url.<x>.insteadOf`, a fetch refspec), where
  its reset writes (`core.worktree`), which files a status calls clean, and a hook may rewrite a
  tracked file after the reset. So step 3 takes an anchor of root's own: `git ls-remote` of the
  repository it fetches from, run by root with no configuration but its own, from `/`, never asking,
  before the service user's git fetches anything (a run refused there leaves the tree as it was)
  and once more after the reset, as main may have moved on (after a fresh clone, that clone's own
  refs). The commits from there down to HEAD are read as the
  service user and hashed by root's `python3 -I`, which follows only a parent a hashed commit names;
  HEAD's tree comes from them. Once the tree is root's and no process of the service user's is left,
  root hashes the work tree at that tree's paths into an index of its own (`update-index
  --index-info`, `write-tree --missing-ok`, none of the installation's configuration read), and the
  run goes on only when that gives HEAD's tree; otherwise step 3 stops and nothing is built. Root's
  `python3 -I` hashes each file's bytes as they lie, never git: git converts a file by any
  `.gitattributes` before it hashes it, an untracked one the service user left too (`text` turns
  CRLF into LF, `working-tree-encoding` UTF-16 into UTF-8), so a changed file hashed as HEAD's
  (`tests/test_install_hashes_the_bytes_as_they_lie.py`, for step 5's check after the build too). The
  address is the operator's: an origin that only the installation's own `.git/config` names (the
  fork rule of #2043) is refused where the service user exists, and named, until
  `BALANCE_REPO_URL` names it; a private repository root cannot read needs the token as the
  installer's first argument. And every process of the service user's ends before a folder of its
  goes to root, at step 3's hand-over and step 4's hand-back: one it started with setsid outlived
  `runuser` and kept writing through a descriptor it had opened. Its user manager is stopped first
  and started again when the run ends (`tests/test_install_anchors_the_code_root_builds.py`; the
  skip-worktree bit and the open descriptor: `tests/test_install_hidden_changes_and_open_files_stop_the_run.py`).
- **HEAD is not older than the release root reads (#2233).** Which commit step 3 resets to comes
  from the service user's repository (its tags, its origin/main), and #2220's anchor took HEAD when it
  was any commit of main: a fetch kept from a newer tag (`remote.origin.tagOpt`) or a refspec mapping
  origin/main to an older branch left HEAD on an older release, whose scripts steps 5 and 6 then ran
  as root. Root's `ls-remote` now reads the release tags with main, and its `python3 -I` keeps those
  main holds (by its hashed walk; where that walk meets a missing commit, every tag must be on it)
  with their notes on main (the trees down to `docs/releases/`, hashed too), newest first. Of those,
  install_target's rule (the first whose release is published, else the newest) gives the release
  meant, and HEAD must be it or a commit after it on main, as an installation that followed main
  stays on; without a release, main itself. A run that could not read the tags stops
  (`tests/test_install_anchor_is_the_release_root_reads.py`).
- **The prebuilt bundle's tree check runs no git configuration of the tree's (#2233).**
  `scripts/install_prebuilt_bundle.sh --match-tree`, which step 5 runs as root, diffed the bundle's
  commit with HEAD in the installation, whose `.git` the service user wrote: a commit missing there
  was fetched from a promisor remote through a transport that configuration named. The diff now runs
  from `/` in an empty repository of the helper's own, with no system or global configuration, which
  borrows the installation's objects and copies its HEAD and refs; the verdict is the same
  (`tests/test_install_prebuilt_bundle_match_tree_runs_no_git_config.py`).
- **Nothing in the service user's `.git` holds root's run up (#2261), and every git read there has a
  bound (#2731).** git opens what `.git` holds as whichever user runs it: a FIFO named `HEAD` or
  `config` held root's run until someone wrote to it, a link sent the read anywhere, an alternates
  file to another object store. `git_dir_odd` runs once in step 1, before root's first read of
  `.git/config`, and before every `repo_git` call; it refuses a `.git` that is not a folder, any entry
  in it that is neither a file nor a folder (`hooks/` left out: no read runs a hook) and
  `objects/info/alternates` or `http-alternates`. It lists and opens nothing, and a folder it cannot
  list counts as found (`tests/test_install_git_dir_holds_nothing_that_waits.py`). The prebuilt
  helper's `--match-tree` measures the same before its copy, and its refusal names what it found (a
  `.git` that is a file or keeps its refs in a reftable, an entry that is neither a file nor a
  folder, an alternate object store) instead of blaming the bundle
  (`tests/test_install_prebuilt_bundle_names_why_it_cannot_compare.py`). A check measures before
  git reads, and the service user can act after it: a FIFO made between the check and the read, an
  `include.path` to a FIFO outside `.git`, a `core.fsmonitor` or `core.sshCommand` command that never
  ends. So every `repo_git` call runs under root's `timeout`, around `runuser` (a bound that ran as
  the service user, that user could stop with `kill -STOP`), which ends the call and its process
  group at the bound, says that the call did not end and fails: 120 seconds for a call that stays on
  the box, 600 for a fetch, the one call that reaches the network. git's output goes to a file of
  root's, read after the call, so a process of that user's that left the group (`setsid`) and kept
  git's output open holds no pipe root reads. As the service user a local call reads no system or
  global configuration and runs with `core.fsmonitor` and `core.sshCommand` emptied; a fetch keeps
  `core.sshCommand`, which is how the deploy key of `docs/self-hosting/updating.md` is set up, and
  has its bound alone (an ssh that would ask on a terminal finds none, below; the deploy key's
  set-up asks nothing). Root's own git on a first install keeps its configuration, where a git
  before 2.38 finds `safe.directory`. A status that failed or overran counts as local changes, so
  the run does not reset over them. A repository configuration (`.git/config`, `.git/config.worktree`) that
  names an `include.path` or `includeIf.*.path` is refused before git starts: git reads an include
  at every start, whatever the command, and `--no-includes` does not stop that, so that file is read
  as data, with `git config --file` from `/` as the service user. Step 1's root read of the origin
  in `.git/config` and the helper's copy of `HEAD` and the refs and its diff end within 120 seconds
  too, and the helper's refusal names the overrun (`tests/test_install_git_reads_are_bounded.py`).
- **A command of the service user's never runs on root's terminal (#2733).** `runuser -u` keeps the
  caller's controlling terminal: a hook or a build script of the service user's tree, run by a root
  run, could push keystrokes into root's shell with it (`TIOCSTI`, where sudo has no `use_pty`). So
  every `runuser -u` of a root run starts behind `setsid -w`, in a session of its own with no
  controlling terminal (`-w` waits and hands back the exit status), and its input is never root's
  terminal (`/dev/null`, or what the call feeds it): the installer's `repo_git`, passkeys read,
  pre-upgrade copy, step 4's backend commands and step 5's builds; the updater's commands as the
  tree's owner and the database owner's count (after the hardening step the updater's own input is
  `/dev/null`); the hardening step's `as_service`; and the restore and off-site copy scripts'
  `as_owner`. Around `timeout`, `setsid` stands outside, so the bound's kill still reaches the new
  session's whole group (`tests/test_root_runs_service_user_commands_detached.py`).
- **Its output goes through root where root need not watch it live (#2736).** A terminal an
  interactive shell opened for reading and writing stays readable through a command's stdout and
  stderr: with `TIOCSTI` gone, a process of the service user's could still read what root types
  while such a command runs. So the git of a root run writes its stdout and its stderr into two
  files of root's, shown after the call on their own streams: the installer's `repo_git` (its
  stdout already went there), and the updater's `owner_output_via_root` for the rollback's git, the
  deploy tag, the smoke check and the removals as the tree's owner; a file root cannot make runs no
  command (`tests/test_root_runs_service_user_output_through_root.py`). The short commands followed
  (#2738), the same way and failing closed the same way: the installer's passkeys read and
  pre-upgrade copy (its own `owner_output_via_root`), the updater's status writes, its record of the
  database copy, its rollback's put-back of the bundle and the landing page and the database owner's
  count in `cleanup_legacy_write_targets`, and the restore and off-site scripts' `as_owner`; the
  off-site status stamp, whose stdout carries nothing, writes it to `/dev/null` (the same test
  file). The last two groups followed (#2744): the installer's step 4 `backend_run` as the service
  user (the key heal, the seal of the database's copies, the `.env` heal, the migrations, the
  removal of a failed update's record, the database's init and the categorisation reset), and the
  hardening step's `as_service` (its `test`, `find` and `chmod`). Every one of these routes,
  `repo_git`'s reads of the configuration, the off-site status stamp and the rollback's read of the
  database's revision also close fd 3 and 4 for the command, and for the command alone (a trap of
  the installer's still writes there): the installer's and the updater's progress display keep
  root's terminal there, open for reading and writing (#2744). Accepted, and kept that way until
  Ubuntu 22.04 leaves the supported list (its util-linux 2.37 has no `runuser --pty`): only the
  builds and installs, whose progress root wants to see as it happens, keep root's terminal as their
  output: `uv sync` (step 4's `backend_build`, and the hardening step's venv build through
  `as_service_live`), `npm ci`, `next build` and the PDF renderer's browser. The commands the documentation and the refusals give root to type carry the same `setsid -w`,
  `sudo setsid -w runuser -u balance -- …` (newer sudo's default `use_pty` gives the command a
  pseudo-terminal of its own as well), since #2738 the hints that read `sudo -u` too (where sudo has
  no `use_pty` that form shares root's terminal as well), and so does the preflight's backend sync
  (`scripts/lib/sync_backend_env.sh`), with `tests/test_docs_hints_run_the_service_user_off_roots_terminal.py`
  holding every hint to it; the one `sudo -u` left is the sync's hint where `runuser` or `setsid` is
  missing. An interactive prompt (the 2FA reset, the recovery key, an editor) works there: its input
  is still root's terminal, read without a controlling one. Ctrl-C does not stop such a command:
  depending on sudo it does nothing, or it gives the prompt back while the command runs on without a
  terminal and fails at its next write (docs/self-hosting/updating.md says not to interrupt the
  update).
- **Root's forward path past the hardening step is the tree's owner's too (#2735).** After the
  hardening step gives a legacy install's tree to the service user, root's update ran that user's
  `scripts/smoke_check.sh`, removed `backend/storage/` and `backend/certs/` and, after a healthy
  smoke check, the two rollback copies and `last-failed-update`, all as root in that user's tree. Each
  now runs as the owner (`owner_output_via_root`), the checks before the removals still root's, and
  none falls back to root: a smoke check the owner's command cannot run fails and rolls back, a
  removal it cannot make leaves the files for a later update. The stage writes of the forward path
  go through the owner's command since #2262, so a `runuser` that fails there rolls a healthy update
  back, the same fail-closed choice as #2220's git (`tests/test_update_forward_path_as_the_tree_owner.py`).
- **Root's refusals name what it measured, and the release is root's own read (#2261).**
  `anchor_read` keeps root's first `ls-remote` read of the tags (`tags.first`): a release that read
  did not hold was tagged while the run was fetching, so the refusal says that and asks for a
  re-run, instead of blaming the service user's git configuration. Where root took an anchor,
  `release_at_head` names the release from root's own read, the first of the releases it read
  (newest first) whose commit is HEAD; the service user's local tags no longer count
  (`tests/test_install_anchor_names_what_root_read.py`). Without curl, `release_published` asks
  `wget`, bounded to the same minute, so the header still names the release
  (`tests/test_install_header_names_the_release_without_curl.py`). A bundle named for step 5 that
  is one of this repository's releases, on a box whose GitHub CLI cannot check its provenance, stops
  the run in step 1, before the clone: `named_bundle_unverifiable` follows the helper's
  `--verifiable` rule, which step 1 cannot ask, as the helper in an installation is the service
  user's file (`tests/test_install_asks_the_named_bundle_first.py` holds the two to one answer).
- **The installer runs from a copy of its own (#2220).** bash reads a script while it runs it, and
  `/opt/balance/install.sh` is the service user's between runs: step 3's reset rewrote it during
  the run, as a process of that user's could, and bash ran whatever then stood at its offset. Run
  from a file, `install.sh` copies itself into a folder of its own (`mktemp -d`, 0700, in `/run` as
  root), runs that copy with the folder it was started from still its own, and removes the copy at
  once. A file the service user owns may be rewritten before root even starts it, so the docs and
  `apply_update.sh`'s refusal name the one-liner for a re-run
  (`tests/test_install_runs_from_a_copy_of_its_own.py`).
- **Step 5's builds read no file of the service user's as root (#2220).** `npm ci`, `next build`
  and the landing's build ran as root in `frontend/` and `landing/`, that user's between runs, and
  read what nobody tracks there: npm its `.npmrc`, Next every `.env*` file, whose lines it puts in
  the environment of the build and its workers (Node's options and a library to preload
  included), vite the landing's. Once the service user exists, the folders a build from source reads are lent to it, as step 4
  lends `backend/`'s, with `frontend/.env.local` written by root first; the packages, the PDF
  renderer's browser and both builds run as that user, its npm cache in the first lent folder. Root
  runs nothing such a build left, so the renderer's system libraries (root's to install) are then
  left to its own warning; a deployed bundle's renderer is still root's, as the bundle was checked.
  At the end of the step the user's processes end, the folders are root's and closed to others
  again, and the tracked files are compared with step 3's anchor once more, since step 6 installs
  `frontend/balance-frontend.service` as root (`tests/test_install_builds_as_the_service_user.py`).
  The landing's build stamps the commit it was built from, and the service user's git refuses the
  tree root owns ("dubious ownership"), so root hands it the commit of its anchor in
  `BALANCE_LANDING_COMMIT` (#2284): no safe.directory is added for it, and the build takes only a
  full commit id from there.
- **The hardening step is read whole before it hands the tree over (#2220).** `install.sh` runs
  `scripts/migrate_to_hardened_service.sh` as root from the tree, and bash reads a script while it
  runs it: after `do_chown` the rest of its main flow (the venv, the frontend's settings file, the
  sudoers file) was read from a file the service user owned by then. The flow is one function,
  called with `exit` on the file's last line
  (`tests/test_hardening_reads_its_main_flow_before_the_hand_over.py`).
- **The installer writes no `.env` line through a link (#2190).** Its one writer (`env_write`, behind
  `set_or_append_env`, `set_env_if_missing` and `env_after_hardening`) resolved the file and wrote
  through a link; step 6 writes `backend/.env` (the TLS lines, `WEBAUTHN_RP_ID`) after the hardening
  step has given `backend/` back to the service user, and step 5 writes the untracked
  `frontend/.env.local`. It now opens the file without following a link and refuses one, or a file
  with a second name, and the step stops (`tests/test_install_env_write_refuses_a_link.py`). Since
  #2223 it walks every folder on the way the same way, and makes its copy and renames it relative
  to the folder it holds: the service user could swap `backend/` itself for a link, and root then
  wrote into the `.env` of any folder it named. Only a link in a folder root alone can change (an
  `/opt` on a larger disk) is followed. Root's
  `python3` in the installer runs isolated (`-I`), `generate_secret` too since #2190: the working
  directory is otherwise first on `sys.path`, and a `secrets.py` in a checkout the service user owns
  was root's import (`tests/test_install_generate_secret_is_isolated.py`).
- **The installer writes `.env` as the app reads it (#2261).** `env_write` finds a key's lines with
  a step-by-step port of python-dotenv 1.2.4's `parse_binding`: a `KEY=…` line inside another key's
  quoted value is left alone, and a value of the key that runs over lines is replaced whole. It
  refuses, writing nothing, unless the app would read the line it wrote and every other setting as
  before. Its mode `last` rewrites only the line the app reads (a later line of the key wins), which
  the migration of the `:8000` bank callback uses (`tests/test_install_env_write_parses_as_the_app.py`).
- **The hardening step makes its folders at their names, and the service user its venv (#2190).**
  Its `mkdir -p` of `backend/data`, `frontend/.next/cache`, `frontend/.playwright-browsers` and
  `backend/.uv-python` went through a link on the way (step 4 lends that user `backend/data` and the
  uv folders), and its venv rebuild ran root's `uv` against an interpreter that user could have put
  in `backend/.uv-python`, with `--clear` through a link at `backend/.venv`. Each folder is now made
  one name at a time and a link stops the step; root only copies its cached CPython in where the
  name is free, and the service user rebuilds the venv after `do_chown`, with its cache and the
  managed Python in `backend/` (`tests/test_hardening_walks_no_link_of_the_service_user.py`).
- **No root `chown -R` over the tree without hard-link protection (#2190).** A chown changes a file
  under every name it has, and with `fs.protected_hardlinks` at 0 the service user may give any root
  file a name in its tree, which the hardening step's `do_chown`, step 4's hand-over, the hand-back of
  the repository or the header's chown of `.git` then handed to it. The installer stops at step 1
  unless the setting reads 1, and `do_chown` before it changes anything; both name the setting and
  the `sysctl` that turns it on (`tests/test_install_refuses_unprotected_hardlinks.py`).
- The units invoke the project venv directly (`.venv/bin/uvicorn`, `node server.mjs`) — not
  `uv run`/`npm start` — so no home-directory tooling is needed. The uv-managed CPython is
  relocated to `backend/.uv-python` (out of `/root`, which mode `700` hides from `balance`).
- **Migration is automatic + idempotent** via `scripts/migrate_to_hardened_service.sh` (called
  by `install.sh` and `scripts/apply_update.sh`): creates the user, relocates the interpreter,
  chowns `/opt/balance`, installs a **narrowly-scoped `/etc/sudoers.d/balance`** (only
  `systemctl restart`/`reset-failed`/`daemon-reload` on the two units — no file writes, no path
  back to root; `reset-failed` lets the update's restart clear a used-up start limit, #1649),
  and installs the units. A legacy root install is migrated on the next update; a failed migrate
  rolls back with the existing smoke-check safety net. Once hardened, `scripts/apply_update.sh`
  refuses to run as root, before its first step (#1523): every step would leave root-owned files in
  the service user's tree, so it names `sudo setsid -w runuser -u balance -- bash /opt/balance/scripts/apply_update.sh`
  instead, and new unit files come only from re-running the installer as root. Its pull then runs
  as `balance` as well, so a private repository is read with a read-only deploy key that user can
  read (`/etc/balance/deploy-key/`, set up by hand as `docs/self-hosting/updating.md` describes).
  Anything running as `balance` can read that key, the backend included, which is why it may read
  one repository and nothing more. Regression is guarded by
  `scripts/check_systemd_hardening.py` (in `release_preflight.sh` + `tests/test_systemd_hardening.py`).
- **The installer's log holds no secret (#1894).** What its steps print goes to
  `/var/log/balance/{install,update}-<YYYYMMDD-HHMMSS>.log` (directory 0700, file 0600, root's; the
  newest ten of each kind kept), not to the screen. Every line passes `strip_url_credentials` on its
  way in, so a token in a clone or fetch URL never reaches the file, and nothing in the installer
  prints `backend/.env`; that is what lets its error box say the log may be attached to a request
  for help. A token passed as the argument is on neither the screen nor the log
  (`tests/test_installer_screen.py`, against a git that prints it).
- **Auth architecture**: all `/api/v1/*` is under `enforce_auth` (session cookie, machine
  `API_TOKEN`, or a named scoped API key; CSRF on cookie-authenticated writes). The
  `_require_bearer_token` middleware guards
  **only `/metrics`** with the machine token, compared with `security.constant_time_equals` like
  every other credential here (#1379) — NOT `/api/*` (otherwise a set `API_TOKEN`
  would block the cookie-based browser SPA). Both cookie auth and machine token are
  valid on `/api/v1/*`.
- **A credential that is not ASCII is refused, not a 500 (#1379).** `security.constant_time_equals`
  compares UTF-8 bytes: `hmac.compare_digest` raises on a `str` that is not ASCII, and its callers
  compare what a request sent — `Authorization`, `X-CSRF-Token`, the login challenge, the pending
  authenticator token. The waitlist's unsubscribe token compares bytes too, and takes only an id of
  one to eighteen ASCII digits (`isdigit()` passed a superscript that `int()` refused, and `int()`
  refuses a number past 4300 digits). `test_a_credential_that_is_not_ascii_is_refused.py`,
  `test_waitlist.py`.
- The extra `require_api_token` dependency on the `/system/*` router also accepts a
  valid session cookie (not only the bearer token): the logged-in SPA opens `/settings`
  with cookie auth. When `API_TOKEN` is empty (dev/tests) the gate is open. A 401 on
  any `/api/*` call sets the frontend globally to `authenticated:false` (back to login, and
  since #1379 with the sign-out purge — `dashboard-and-features.md`, PWA), so every router the SPA
  uses must allow cookie auth.
- **The operator's actions exist only where the operator is at the screen (#1120).** Seven
  `/system` routes reach the host — `POST /restart` (`sudo systemctl`), `POST /update/apply`
  (`systemd-run` of `apply_update.sh`), `POST /vacuum`, the journal readers `GET /logs` and
  `GET /logpack`, and the two update readers `GET /update/check` / `GET /update/status` (gated
  with the apply, so no screen shows an update button that 404s). Each carries
  `Depends(_operator_actions_only)`, which answers **404** — like `_block_in_demo`, and for the
  same reason — when `OPERATOR_ACTIONS` is false: a Balance Cloud container has no systemd, no
  sudoers grant and no shared tree, and before the gate those handlers failed silently (the
  restart swallows every error after its 202). `GET`/`PUT /config`, `POST /cert`, `POST /restore`
  and both backup downloads are the customer's and stay open whatever the flag says; the default
  `true` keeps a self-hosted box exactly as it was. `tests/test_system_operator_actions.py`.
  **A cloud tenant is told, not hidden from (#2208).** `BALANCE_DEPLOYMENT=cloud` is the one
  setting a Balance Cloud tenant is configured by (`core/config.py`): it turns `OPERATOR_ACTIONS`
  off itself (set true beside it, the start is refused), and `AUTO_BACKUP_ENABLED` the same way
  (the hosting side's nightly copy off the machine is the tenant's backup, and seven copies
  would outgrow its volume; the download stays), and refuses the start outside
  `ENVIRONMENT=production` (so with an `API_TOKEN` and no localhost CORS origin), with
  `DEMO_INSTANCE=true`, without a `CLOUD_STATUS_TOKEN` of 32 characters, and without
  `TRUSTED_PROXY_IPS` holding both loopback entries AND the proxy's network as an address or CIDR
  (the backend's direct peer is the dashboard's proxy on loopback: without it every visitor reads
  as 127.0.0.1). There `_operator_actions_only` answers **403** with the sentence "Balance Cloud
  runs this instance…", as does a `PUT /config` carrying `demo_mode` or `trusted_proxy_ips`;
  `GET /config` carries `deployment`, and the System page drops the restart, the update, the
  connection facts, the Trusted proxies topic and the diagnostics ZIP (the activity log stays: it
  is the tenant's own). Backup, restore and the export stay. `tests/test_cloud_system_routes.py`.
  Two modules of its own. `GET /api/cloud/background` (`endpoints/cloud_status.py`, the waker's "is
  the due work done", counted from the scheduler's own job events — submitted, executed, failed,
  missed — `services/background_work.py`) is mounted OUTSIDE `/api/v1` and its `enforce_auth`, and
  answers `CLOUD_STATUS_TOKEN` alone: that token opens no other route, so the waker never holds the
  `API_TOKEN` that opens every transaction; any other bearer gets 403, no token configured 404. On a
  cloud tenant an overdue sync runs a minute after the start without the fleet spread
  (`main._sync_first_run_from_ledger`), so it falls inside the status's window. And `GET`/`POST
  /api/v1/cloud/erase-request` (`endpoints/cloud.py`), cloud only, behind the backup's step-up (`erase_request_refused`
  and `erase_requested` in the login audit), which links `erase-requested.json` into place beside
  the database for the hosting side's erase procedure (`services/erase_request.py`).
  `tests/test_cloud_deployment.py`.
  **A test never reaches the host**, in two layers — measured on 14 September 2026, when an
  unmocked test restarted the live backend on the development box and launched a real
  `apply_update.sh` as root (it stopped at `git pull` only because the repository was private).
  Loud, per handler: `conftest.py` replaces `_do_restart` with a function that fails the test and
  moves the update script and the update-status file into the sandbox; a test that means to
  exercise one patches over it. Mechanical, for every process: `_install_host_net` in
  `conftest.py` judges the command line at `subprocess.Popen` (and `os.system`/`spawn`/`exec`),
  in the controller and every xdist worker, and refuses `sudo`, `systemd-run`, a `systemctl`
  verb that is not a reader's, `kill`/`pkill`, the deploy scripts by name, and the same names as
  commands inside a `bash -c` script — with a `BaseException`, so a handler's
  `except Exception:` cannot turn a blocked restart into a log line. The full suite's 311
  process starts (git, uv, python, journalctl, `systemctl show`, tesseract, the installer blocks
  in a tmp checkout) pass it; `tests/test_no_test_reaches_the_host.py` proves the refusals, the
  pass-throughs, and that `_run_update()` called directly without its mock is refused too.
- Enable Banking private key + cert must be `chmod 0600` (validated in `config.py`). The
  upload creates the file 0600 in the `os.open` call and never `chmod`s it after the write
  (#1100) — the order `local_files.py` refuses, for the reason it gives there. The key is RSA of
  at least 2048 bits: shorter is refused at upload and not used when loaded (#1791,
  [enable-banking.md](enable-banking.md)).
- Request-ID middleware: honours incoming `X-Request-ID` (regex `[A-Za-z0-9_-]{1,64}`),
  otherwise generates `req` followed by a uuid4's hex; sets `request.state.request_id`; adds
  response header. The unhandled-error handler answers outside it and sets the header on its own
  answer, the 500 and a wrapped integrity error's 409 (#2122). The log filter must keep a generated id whole, or a quoted id finds nothing
  (#2021). The plain hex fails one id in eighteen: it opens letter, letter, digit, digit and is
  masked as an IBAN. The dashed uuid4 fails about one in seven thousand: the dashes are word
  boundaries, so groups 1-3 or 4-5 can be sixteen Luhn-valid digits, masked as a card. `req` plus
  the hex is one run of letters and digits: no card can start inside it, and its one start, `req`,
  is not two letters and two digits. `tests/test_logs_keep_tokens_and_names_out.py` sends the ids
  each earlier format lost, and four thousand drawn to look like both, through the filter.
- Access log (`_AccessLogMiddleware`, outermost; it, the request id and the security headers are
  plain ASGI middlewares, not `@app.middleware("http")`, #2696): logs ONE structured WARNING per failed
  (`>=400`) or slow (`>= SLOW_REQUEST_MS`, default 3000ms) request — method, the route's
  template, status, duration, the client's address (`resolve_client_ip`, quoted as a security
  event quotes it), the subject and `request_id` — so a misbehaving endpoint is visible, and a
  refused request can be tied to an address and an account (#2113). The subject is `user:<id>`
  for a session, `key:<id>` for a named API key (`api_key:` would read as a credential to the
  redaction filter), `machine` for a request that carries the machine `API_TOKEN` (#2166:
  `_log_subject` asks `_machine_token_ok`, the check `enforce_auth` lets it in by, which sets no
  request state, so such a failure read `-`, as an anonymous one does) and `-` for none of them;
  no header, token or body is written. ASVS V16.2.1
  (#2096): `enforce_auth`, which the body gate runs too, names the session's account before it
  checks the CSRF token, and `/logout` before its own check, so a write refused for a missing or
  wrong CSRF token names its account, where it wrote `-`; a refused re-confirmation and a key
  refused for its scope name theirs. A refused sign-in and an ended session's cookie authenticate no one and write `-`:
  the name typed stays out, as a security event leaves it out
  (`tests/test_access_log_names_client_and_subject.py`). The template,
  never the path (#2021): `/api/v1/counterparties/{name}` carried the counterparty's name into
  every failed or slow line, and a path no route answers is written `(no route)`. The template is
  written without its convertor: the counterparty route takes a name with a slash in it
  (`{name:path}`, #1969), and the filter read `name:path` as a name. Healthy fast requests and
  `/health`,`/metrics` stay silent. A request that ends in an exception writes the status the
  client gets: 409 for an integrity error that arrived wrapped, else 500 (#2154,
  `backend/tests/test_the_access_log_writes_the_status_the_client_got.py`). Crashes are also logged with a traceback by the
  `@app.exception_handler(Exception)` handler; it, the integrity-conflict and the numeric-overflow
  handlers name the route's template the same way (#2105). uvicorn runs with `--no-access-log`, and so does
  the landing site's server (`main.start_landing`, #487, the owner's answer of 2 October 2026):
  uvicorn's default line per request, the address the request came from and the page, reached
  the journal past the redaction filter (`tests/test_landing_writes_no_access_log.py`). That
  address is the visitor's only with nothing or a proxy on the same machine in front: uvicorn
  believes forwarded headers from loopback alone, so behind an off-box proxy it was the proxy's.
  Nor is the line gone the only record of a visit: a proxy in front keeps its own log, and the
  analytics script receives the visitor's address in a build that switches it on.
- **Security events (#2029, ASVS V16.3.1 and V16.3.3, the owner's decision of 4 October 2026)**
  write one line each on the `app.security` logger (`auth._security_event`), beside the login
  audit row where there is one: `security event kind=<kind> client='<address>' user='<username>'`.
  The kinds: `account_locked` (the failed code, or the failed password change, that sets the lock; a refusal while
  locked writes none), `login_global_brake` (the installation's count of wrong names and passwords reaches the account's limit and the password checks start to take turns, `audit=engaged`, and each 429 of that brake, `audit=busy` or `busy_no_passkey`; no `user=`, SEC-AUTH-1), `login_brake` (the login's per-address brake answers 429, so every route
  that spends from it, and the sign-in or the setup wizard refusing an address at its share of
  wrong passwords, #2124, #2146),
  `sign_out` (`POST /logout` ending a live session, or
  `DELETE /sessions/{id}` signing one device out; its 404 writes none), `sign_out_everywhere`
  (`POST /logout-all`), `password_reset_check`, `password_reset_done` and `password_reset_refused`
  (the one-time reset links below; INFO, WARNING, WARNING), `sign_out_others` (`POST /logout-others`, #2123; no login-audit row, as
  signing one device out writes none), `setup_refused` (a wrong password on either setup step
  once an account exists, #2103), `setup_token_refused` (either setup step without the
  installation's `SETUP_TOKEN`, or with another, until setup is finished — no account yet, or one
  whose 2FA is not confirmed, #2467, #2628; the presented value is never written), `setup_token_expired` (the right token past `SETUP_TOKEN_EXPIRES_AT`,
  #2623; WARNING), `setup_token_checked` (`POST /setup/check` accepted the token, #2623; INFO; also written where
  no token is demanded, a self-hosted installation without `SETUP_TOKEN`, whose check accepts any
  call, #2625),
  `setup_token_not_configured` (either setup step on a cloud installation
  started without a `SETUP_TOKEN`, until setup is finished, #2230, #2628) and `step_up_refused` (`_require_step_up` and the step-ups that check by hand: a
  new passkey, deleting every passkey, recovery codes, a new authenticator's begin and confirm, a
  new API key, and a passkey unlock that fails, #2103), whose `audit=` names the login-audit event
  beside it; a failed unlock writes `passkey_unlock_refused` there, where it wrote nothing before
  #2103. `client` is what `resolve_client_ip` gives the brake; `user` is the signed-in account, so
  the brake names it on every route behind a session and leaves it out where no one is signed in
  (sign-in, passkey sign-in, setup), where a name is only what the caller typed; a lock and a
  refused setup name the account's own. WARNING, the three sign-out kinds INFO. The field is `user`, never `username`: the redaction filter masks every `*name=` field.
  The logger has no handler of its own, so the line reaches journald and `balance.jsonl` through
  the root handlers and their redaction filter, and the activity log's Technical kind shows it. No
  line holds the password, a code, a recovery code, the session or CSRF token or the login
  challenge.
  `test_security_events_are_logged.py`.
- **Logging is always on** and dual-sink: console (journald) + a rotating JSON file
  `backend/data/logs/balance.jsonl` (5 MB × 3, set in `configure_logging`; skipped under
  pytest). Every record passes the `SensitiveDataFilter` (`core/redaction.py`: emails, IBANs
  (one glued to an underscore too), bearer tokens, credentials as key/value pairs or URL query
  parameters (`apikey=`, `access_token=`, `client_secret=`, `password=`), a session's id but its
  first eight characters (in a sentence, a key/value pair or a `/sessions/<id>` path), SQLAlchemy's
  `[parameters: (…)]`, name/amount fields — prefix-tolerant (`new_balance=`, `rolled_over=`,
  `breakdown=`) and in JSON, Python-repr, `key=value` or `key value` form (`amount -45.00`) —,
  an amount beside a currency code, sign or abbreviation, before or after it (`EUR 12.50`,
  `(€12.50)`, `12.50 EUR`; the codes the app holds a rate for, upper case, #1722; `kr 1.234,56`,
  `12,34 zł`, `₹1,234`: the signs Intl writes for those currencies in the app's languages and
  their own countries, plus `TL` and `Rs`, case-sensitive, a lone `R` or `L` only with a space
  beside it or a plus or minus after it, #1916; `Kr` and `R-12.50` since #2105), URL credentials, payment
  cards (Luhn-gated) and E.164 phone numbers). An amount goes whole, its minus (ASCII or Unicode,
  `−12,50`) and its thousands grouped by a space, a no-break space or an apostrophe between digits
  (`1 234,56 kr`, `CHF 1'234.56`) included (#2105), and so does a plus or minus on either side of
  the currency (`-€1,234.56`, `€ +1.234,56`, `CHF+1'234.56`, `+1.234,56 €`) and a rand after a
  right-to-left mark (#2154). A currency between two numbers masks both (`3 Kč 120`,
  `1.234,56 kr 3`): either may be the amount, so a count beside one goes with it.
  A second pass over redacted text changes nothing. A long line reads in linear time: an e-mail's
  local part is read to 64 characters, a URL's scheme to 32 (#2171); unbounded, a run of 50,000
  letters, which the filter reads with no length cap, took seconds. Both formatters redact
  the traceback and stack as well (the text one after formatting, line by line). A capped call
  (`max_length`) reads 256 characters past the cap and cuts after, so a value across the cap is
  still whole when the patterns run; a quoted credential cut by that window is masked to its end
  (#1616). uvicorn's own `uvicorn` and `uvicorn.error` loggers are handed to these root handlers
  (`configure_logging`, #1616): its CLI gives them an unfiltered stderr handler before it imports
  the app, and "Exception in ASGI application" reached journald that way. `uvicorn.access` is
  left as uvicorn sets it — any handler it can reach switches the access log back on. So is
  `sqlalchemy.engine.Engine` (#1777): with `DEBUG=true` the engine's `echo=True` gives it an
  unfiltered stdout handler of its own, and each statement reached journald that way and a second
  time through the root handlers; the engine is imported before `configure_logging` runs. `httpx`
  and `httpcore` log from WARNING up (`configure_logging`, #1722): httpx writes every request's
  full URL at INFO, and a crypto sync's URL carries the wallet's whole address. So do `apprise`,
  `urllib3` and `requests` (#2021): with `DEBUG=true` apprise writes a channel's URL, its bot
  token, and the message, and urllib3 each request line, a web push endpoint and its token
  included. So do `oauthlib` and `requests_oauthlib` (#2105), which apprise brings in and which
  write a token at DEBUG. A failed web push logs the kind of error and the push service's status, never the
  error's text, which for a network error is that endpoint; the status, read off the response
  and not out of the text, is what retires a subscription (403, 404, 410). `aiosqlite`
  logs from WARNING up as well (#1777): with `DEBUG=true` it writes every call at DEBUG with the
  statement's tuple of bound values, a shape the filter has no key for. The engine
  runs with `hide_parameters=True` (`core/database.py`), so bound values stay out of SQL errors
  and the echo log. Every stored `last_error` (crypto wallets, notification channels, report
  schedules) goes through `redact_sensitive_text` too — the wallet's with its address shortened —
  and INFO lines carry no amounts or wallet labels; nor do the four WARNING/DEBUG lines that did
  (#1722: the buffer and cashflow trace warnings, the orphan monitor, the matcher's pair line),
  which now name counts and ids only. The crypto rate refresh names its coins and how many rates
  came in, not the rates (#1777): public figures, but beside a euro sign the amount pattern hid
  them, and a line with no figure needs no exception in the filter. The orphan monitor's
  log line names the account and the count, not the residual (#1777). Startup logs a diagnostics line
  (version/env/db/eb_configured/provider/log_format/slow_request_ms) + migration revision + WAL.
- **alembic `env.py` MUST NOT call `fileConfig()` when the app already configured logging**
  (guarded by `not logging.getLogger().handlers`). In-process startup migrations would otherwise
  tear down the app's JSON handler, redaction filter and file handler (and `disable_existing_loggers`
  silences app loggers) — logs and redaction would silently die after the first migration.
- **Diagnostics logpack** `GET /system/logpack` (ZIP): sanitized `logs/backend.jsonl` — from the
  durable file, and from journald only when the file is missing or empty (#1616: every line in the
  file passed the filter as one whole record, while journald also holds stderr output and can split
  a record into lines the sanitizer sees one at a time; `manifest.json` `backend_log_source` says
  which, and a file row carries its traceback's last line as a journal row does) — and
  `logs/frontend.jsonl`, plus `system/{config,sync-status,services,storage,migrations,version,
  ocr-health}.json` and a `manifest.json` error summary. Every message passes
  `_sanitize_log_message`, which ends in `redact_sensitive_text`. Config carries only flags/names
  (never keys).
- `POST /sync/trigger` and the forced resync of one account share a rate limit per client (5 calls
  / 60s, sliding window in-memory), keyed on `resolve_client_ip`: the address the trusted frontend
  proxy names. It keyed on the direct peer until #2021, which behind that proxy is the proxy
  itself, so every device shared one bucket.
- `LIKE`/`ILIKE` filters escape user input to prevent wildcard injection: `escape=` beside a term
  escaped first, or `contains(…, autoescape=True)`. The activity log's search and the report
  archive's did not until #2022, so "50%" found "5000" (`test_activity_log.py`,
  `test_report_archives_api.py`).
- **SQL text interpolates no value (#1755).** A value reaches a `text()` statement as a bound
  parameter (`text("… WHERE id = :id")` with `{"id": …}` beside it). Only a module constant (its
  name in capitals, such as the lock budget in a `PRAGMA busy_timeout`) or a literal fragment may
  be written into the SQL itself. The Semgrep rule `balance-sql-text-interpolates-a-value` fails CI on an f-string, `%`,
  `.format()` or `+` that writes anything else into `text()` in `backend/app`, written in the call
  or built into a name first and handed to `text()` after (#1995). Ruff's `S608` still
  asks for a suppression with its reason on any SELECT, INSERT, UPDATE or DELETE built from a string.
- Export endpoints have a hard row limit.
- **API docs are auth-gated in production, not public.** `/api/scalar` requires `enforce_auth`
  (was a hard 404 in prod) and a prod-only `/api/openapi.json` route serves `app.openapi()`
  behind the same gate; FastAPI's public `docs_url`/`openapi_url` stay `None` in prod. Public
  callers get 401, the logged-in owner gets the Scalar reference. Dev/test keep the public auto
  routes (so `test_security_headers` + the `app.openapi()`-based snapshot gate are unaffected).
  Don't re-add a public openapi route or a prod-404 — it either leaks the API surface or breaks
  the settings "API" link.
- **"No telemetry" holds for the build and the fonts too (#1961).** Every frontend build the box
  or the release workflow runs (`install.sh`, `scripts/apply_update.sh`, `release.yml`) switches
  Next.js's anonymous usage reporting off with its own environment variable; the app's four faces
  are served from `frontend/public/fonts/` (`frontend/src/app/fonts.css`), so no build fetches
  from Google; and the Scalar page asks for no default fonts (`withDefaultFonts: false`), so it
  loads none from fonts.scalar.com (`tests/test_no_telemetry_and_no_outside_fonts.py`).
- Security headers middleware (`_SecurityHeadersMiddleware` in `main.py`): sets
  `X-Content-Type-Options`, `X-Frame-Options: DENY`, `Referrer-Policy: no-referrer`,
  `Permissions-Policy`, a strict `Content-Security-Policy` and `Strict-Transport-Security`
  (production only). The three docs pages (`/api/docs`, `/api/scalar`, `/api/openapi.json`) are
  exempt from the strict policy, which would stop the Swagger and Scalar UI, and get
  `frame-ancestors 'none'` alone (#2031): it loads nothing, and no other site can frame them
  (`backend/tests/test_security_headers.py`). They are matched by their exact path (#2113): by
  prefix, `/api/scalar.js`, `/api/docsX` and anything under them got the loose policy too
  (`backend/tests/test_csp_exemption_is_exact.py`). The unhandled-error handler answers outside
  every middleware, so it sets the same headers on its 500 and its wrapped integrity error's 409
  through the one helper, `_set_security_headers` (#2154,
  `backend/tests/test_an_error_answer_carries_the_security_headers.py`).
- **Frontend headers**: the static headers (`X-Frame-Options: DENY`, `X-Content-Type-Options:
  nosniff`, `Referrer-Policy: no-referrer`, the backend's own `Permissions-Policy` word for word
  (G18, #1808; a test reads it from `app/main.py`), production-only HSTS; `poweredByHeader` off) come from
  `frontend/next.config.js` `headers()`, on every path Next answers (`/(.*)`): `server.mjs` proxies
  `/api/*` before Next sees it, so the backend's stricter `/api` headers are not doubled. The rule
  used to leave out `api/`, and Next matches a header's source without regard to case, so `/API/…`
  got Next's not-found page without these headers (#2113, `security-headers.test.ts`). The app-document CSP is **nonce-based and set per-request in
  `src/proxy.ts`** (built by `src/lib/csp.ts`): `script-src 'self' 'nonce-…'
  'strict-dynamic'` (dev adds `'unsafe-eval'` to script-src and `ws:` to connect-src for Fast
  Refresh), `connect-src 'self'` (every client call is same-origin via the `/api/*` proxy), `frame-ancestors 'none'`,
  `base-uri 'none'` (#2031: no page sets a `<base>`; the `/connected` page and the landing say the
  same), `object-src 'none'`, `worker-src 'self' blob:` (same-origin SW + the blob
  worker from receipt image compression), `form-action 'self'` (G16, #1806: sign-in, 2FA and passkeys
  post through `/api`, the bank link is a navigation; the `/connected` page and the landing carry
  it too). `security-headers.test.ts` reads both from the answer `src/proxy.ts` gives a page.
  The proxy's matcher skips the files `public/` serves BY NAME, not every path with a dot:
  any other dotted path is the not-found page and gets the CSP (G15, #1805; the test holds the
  list to `public/`). Each name is anchored, `api/` and `connected` included (#2019): `/apiary`,
  `/connectedness` and `/favicon-foo` were skipped as well; the test compiles the matcher with
  Next's own parser. Cross-origin headers, one decision each (G17, #1807):
  `Cross-Origin-Resource-Policy: same-origin`; `Cross-Origin-Opener-Policy: same-origin-allow-popups`,
  not `same-origin`, because the bank link opens a tab, sets its address and the callback page in it
  closes itself; `Cross-Origin-Embedder-Policy` deliberately unset, because `require-corp` blocks
  the map tiles and bank logos that load as cross-origin `<img>` without a resource policy of their
  own. `default-src`/`style-src`/`img-src` are deliberately
  unset — inline `style={{…}}` is pervasive and map tiles/bank logos load as `<img>`. One
  carve-out: the static `/connected` OAuth-callback page is skipped by the middleware matcher and
  keeps `script-src 'self' 'unsafe-inline'` via `next.config.js` (its pre-paint inline scripts
  cannot take a nonce; the page makes no network calls). Client-side trust for the login
  rate-limit/audit uses `TRUSTED_PROXY_IPS` through `client_ip.resolve_client_ip` (`_client_ip` in the
  auth endpoints kept its own copy of the parser until #1379, and the copy did not skip a `/0`).
- **The public landing sends the same set (#1379).** `app/landing_static.py` (the `LANDING_PAGE`
  site on :3100) served its pages with no security header at all. It now sends
  `X-Frame-Options: DENY`, `nosniff`, `Referrer-Policy: no-referrer` and the app's CSP directive
  for directive, but for one: a static page cannot mint a nonce, so `script-src` is `'self'` plus
  the sha256 of each inline script in the pages it serves — today one, the language redirect in
  `landing/index.html` — computed when the server starts, which every deploy's restart does after
  a rebuild. `worker-src` drops the app's `blob:` (nothing there starts a worker) and `style-src`
  stays unset, as in the app. In production it sends HSTS as the app does, `max-age=63072000`,
  but without `includeSubDomains`: the landing is the public origin, and from there that flag would
  hold every host under the domain to https, a box read over plain http on the LAN included. A
  relayed waitlist or founding answer keeps the backend's own headers but for its HSTS, which
  carries `includeSubDomains` and went out from the public origin until the relay dropped it, so
  the landing's own applies (#2019). The landing forwards `X-Forwarded-Host` and `-Proto` as it
  observed them (the `Host` it was asked for, plain http) unless its peer is in
  `TRUSTED_PROXY_IPS`, the frontend proxy's rule: a visitor's copy went to the backend verbatim,
  and the backend believes the landing, a loopback peer (`tests/test_landing_proxy.py`).
  `tests/test_landing_security_headers.py` reads `frontend/src/lib/csp.ts` and goes red
  when the landing allows anything the app does not on a directive the app sets. Its 500 carries them
  too (#2171): Starlette answers an unhandled error outside every middleware, so the landing's own
  handler for it sets them, as the app's does since #2154. A proxy in front
  has to pass the header through (`docs/self-hosting/expose.md`); one that replaces it drops all
  of this. Every file outside `assets/` goes out with `Cache-Control: no-cache`: a page names the
  build's assets by their content hash, so a browser that kept an old page kept the old build, and
  an update of the site went unseen until a hard refresh. The hashed assets stay cacheable.
  Pages and assets of 500 bytes or more go out gzipped to a client that asks for it, but for a
  Range request, whose 206 would count plain bytes over a gzip body; a relayed waitlist or founding
  answer never does, since a compressed answer that echoes a visitor's input beside a secret is
  how BREACH reads the secret (`tests/test_landing_gzip.py`).
- **The landing listens on all interfaces by default, on a port of its own (#1596).** It bound
  `0.0.0.0:3100` and, before every start, killed whatever listened on :3100, so a second instance
  on the same host took the first one's landing down and served its own in its place.
  `LANDING_HOST` (default `0.0.0.0`) and `LANDING_PORT` (default `3100`) are per instance now.
  The default stays a wildcard for a reverse proxy on another machine, which is where the public
  landing's own proxy runs: a loopback default would answer that site with a 502 after the next
  update, and the post-update smoke check, which probes loopback, would not notice. A host whose
  proxy runs on the same machine sets `LANDING_HOST=127.0.0.1`. A start stops one process at
  most: the pid it wrote to `landing.pid` in its data directory, and only while that pid is still
  a landing server on its port (`main.start_landing`). `scripts/smoke_check.sh` probes the
  instance's own address, on loopback for a wildcard bind;
  `backend/tests/test_landing_on_its_own_port.py` starts two side by side.
- **The landing's `security.txt` is renewed before it expires (#1794).** RFC 9116 makes `Expires`
  required and a reader treats a file past it as stale, so the reporting route it names would stop
  counting on that day unannounced. `backend/tests/test_landing_security_txt_expires.py` reads
  the file the landing publishes as `.well-known/security.txt` and goes red 60 days before its
  `Expires` (it skips in a tree without the file): move the line on, at most a year ahead, and
  publish the landing.
- **The security contact names GitHub's private form first, then the mail address (#1991).** Both
  stand in `SECURITY.md` and in the landing's `security.txt`, which also names the policy. They
  answer only while the repository is public and its private vulnerability reporting is on. Should it
  go private again, turn the repository-public switch off (`landing/src/config.ts`):
  `scripts/check_landing_claims.mjs` then refuses a GitHub address in `security.txt`, source or
  built, and a `SECURITY.md` that names the form first.
- **meetbalance.app is files on GitHub Pages, so its pages carry their own policy.** GitHub sends no
  header of ours. `.github/workflows/landing-page.yml` builds the landing on every push to `main`
  that changes it, and `scripts/landing_page_csp.py` writes the policy of `landing_static.py` into
  each page as a `<meta>`, with the hash of each inline script. A `<meta>` cannot carry
  `frame-ancestors`, and `X-Frame-Options`, `nosniff` and HSTS are headers too, so that site does
  without them: it has no sign-in, no form and no backend, and browsers reach every `.app` domain
  over https only. `landing_static.py` still serves the page where `LANDING_PAGE=true`.
- **Forwarded headers are believed only from a trusted proxy — one list, three readers (#1116).**
  `X-Forwarded-Host` and `X-Forwarded-Proto` decide the passkey RP ID and origin
  (`auth.py::_request_rp_id`, `_request_origin` — of the origin only the port since #2020, below)
  and the `Secure` flag on the session cookie
  (`deps.py::_request_is_https`); they used to be read whatever the peer. Now the same test
  `resolve_client_ip` applies to `X-Forwarded-For` applies to them
  (`core/client_ip.py::forwarded_headers_trusted`): a peer outside `TRUSTED_PROXY_IPS` gets the
  request line and the `Host` header. **That alone closes nothing on the default install**, and it
  was measured before it was built: the backend is loopback-only, its one peer is the bundled
  frontend proxy — trusted, by default, as it must be — and that proxy passed a visitor's header
  through verbatim. So the proxy (`frontend/lib/proxy-headers.mjs`) now states what IT observed
  (the `Host` it was given, plain http) unless its own peer is on the same list, which it reads
  from `backend/.env.frontend`, the backend's copy of that line (#1765). An on-box reverse proxy is loopback and covered; a
  proxy elsewhere is listed there once. Which source of the line wins depends on where the proxy runs (#2264). On an installed box it
  reads in the backend's order: the unit's `EnvironmentFile=` loads that same copy into the proxy's
  environment at start, and the proxy reads the file first so a save reaches it without a restart;
  since #2637 the copy holds no trust line when the backend's own environment sets one, so the proxy
  then reads its environment, as the backend does. The proxy's direct read of `backend/.env`, file
  first and its environment after, is for a dev checkout and the E2E harness only, where no frontend
  copy exists; the harness relies on it (it gives the proxy alone an empty `TRUSTED_PROXY_IPS`, and
  `proxy-trust.spec.ts` later sets the list through the file). It logs one line per peer when it replaces a forwarded
  header, naming the setting. Measured red first on the old code: through the real stack a forged
  `X-Forwarded-Host: evil.example` answered `rp.id = "evil.example"`
  (`frontend/e2e/proxy-trust.spec.ts`, step 1); on the wire (`lib/proxy-headers.test.mjs`); and on the
  backend port directly (`tests/test_forwarded_header_trust.py`).
  **The peer is the connection's, not uvicorn's (#2166).** The unit runs uvicorn with its own proxy
  headers on, trusting 127.0.0.1: before the app sees a request, uvicorn puts the visitor the
  bundled proxy appended to `X-Forwarded-For` in the client's place. The check then judged a LAN
  visitor, outside the list, and ignored the proxy's `X-Forwarded-Host`: Settings → System read
  the passkey name as `127.0.0.1` on every direct LAN visit, a configured name never fit, and the
  derived RP ID was the loopback address. `forwarded_headers_trusted` now takes a connection that
  arrived on a loopback address (the ASGI `server`, which uvicorn leaves alone) as from a loopback
  peer, judged against the list like any other: only this box reaches that address, and loopback
  is on the list unless removed from `.env` by hand (a save keeps it). A backend
  listening on another address still judges the client it names
  (`tests/test_the_visit_name_under_uvicorn.py`, through uvicorn's own middleware).
  **What this does to an existing passkey.** A passkey is bound to the RP ID at registration, the
  server stores no RP ID per credential, and the browser refuses an `rpId` that does not match the
  page before any prompt (a `SecurityError`, which simplewebauthn reports as its invalid-RP-ID code), which the login screen now
  reports as its own sentence naming `WEBAUTHN_RP_ID` (`auth.passkeyRpIdMismatch`) — password +
  TOTP keep working, nothing is lost, and the passkey works again once the value is set. Who is
  affected by the derived value moving: nobody with `WEBAUTHN_RP_ID` set (the setting wins before a
  header is read; behind a proxy `docs/self-hosting/expose.md` leaves it empty, the owner's decision
  of 5 October 2026 — and it is read lower-cased, without the spaces around it, since a browser sends
  its origin in lower case and a name with capitals failed every ceremony, #2114); nobody on
  the LAN over plain http (no secure context, so no passkeys; on `http://localhost:3000` they now
  work where the derived `127.0.0.1` used to be refused); a TLS proxy that preserves `Host`
  (Caddy, Traefik, nginx per expose.md) keeps its RP ID — **but unless its IP is in
  `TRUSTED_PROXY_IPS`, the proxy now sees plain http and the session cookie is set without
  `Secure`**; and a TLS proxy that REWRITES `Host` to the upstream and relied on sending
  `X-Forwarded-Host`, with no `WEBAUTHN_RP_ID`, has its passkeys refused until that IP is listed or
  the setting is set. The journal line is how that install finds out.
  **No passkey past the proxy (#2083, the owner's decision of 5 October 2026).** On a box whose
  `TRUSTED_PROXY_IPS` names a proxy outside it, `POST /webauthn/register/options` answers 403 ("Passkeys
  work through your own domain, not through this address.") before the step-up, so no code is spent,
  to a request that did not come through that proxy: with the name empty it would be bound to the
  box's own address and not sign in through the domain. `connection_status.visit_bypasses_the_proxy`
  decides it, through `client_ip.bypassed`: the hops `resolve_client_ip` walks (the peer, then
  `X-Forwarded-For` from the right while each is trusted) must hold one of the proxies outside the
  box; an entry that is no address or range is no proxy to go past. A visit on the name a passkey
  gets through the proxy is not past it (#2166), so a LAN visit on the domain over split-horizon DNS
  may add one: the configured `WEBAUTHN_RP_ID` itself (it fits, `name_fits`), every passkey being
  that name's whatever hop the visit took; with no name configured, a DNS name on the certificate
  `TLS_CERT_FILE` names when the box's own authority did not issue it (`TLS_CA_FILE`, or the `ca.crt`
  `local_tls.sh` keeps beside it; one named there that cannot be read counts as the box's own). The
  box's own certificate names its `.local` name and addresses, which no proxy answers on, so a visit
  there stays refused. With `WEBAUTHN_ORIGIN` set the visit's origin must also be that one, scheme,
  host and port: the verify holds the browser to it, and a LAN visit on the domain's port 3000
  against `https://<domain>` would pass the start and fail there. Under uvicorn the peer is already the hop the bundled proxy saw (uvicorn's own proxy headers
  trust loopback); without it the bundled proxy's appended hop is the last entry. A visitor's own
  copy of the proxy's address stands left of its own untrusted hop and is never reached. The same
  predicate is `passkey_notice: "past_the_proxy"` on `GET /system/connection`, which App lock (both
  shells) and the dashboard's invitation read to offer no passkey there. App lock offers none on
  `cannot_add` either, with that notice's sentence, nor while the answer is still loading (#2166,
  `passkeyRefusedHere`): a click there met the 403 or the browser's refusal and read *Could not
  enable app lock*; no answer at all still offers it. Tests:
  `tests/test_passkey_past_the_proxy.py`, `app-lock-past-the-proxy.test.tsx`,
  `mobile-settings.test.tsx`.
  **Editable from the dashboard** (Settings → System → *Reverse proxy*): the server normalises
  every save — loopback first, always; additions only; a range of every address and any range
  holding the saver's resolved address refused (`client_ip.normalise_trusted_proxies`); the write
  is behind `OPERATOR_ACTIONS` (#1120's name and default, introduced here). A range of every
  address written into `.env` by hand never meets that check, so the settings refuse the start
  with a line that names it (`config.Settings.validate_trusted_proxy_ips`, #1383), and both
  readers still skip one with a warning — `client_ip._parse_trusted_proxies` and the proxy's
  `parseTrustedProxies` — for a line edited while the service runs. **A range is judged by what it
  trusts (#2019),** in all four places, through `client_ip.trusts_every_address` and its mirror in
  the proxy: a `/0`, or an IPv6 range holding `::ffff:0:0/96`. The proxy reads an IPv4 address and
  its IPv4-mapped form as one, so that block trusted every IPv4 visitor there and passed all four
  checks; a save likewise tests the saver's address in both forms, and the backend's peer test
  (`client_ip._is_trusted_proxy`) reads a mapped peer or hop as its IPv4 address too, so a trusted
  IPv4 proxy reaching a dual-stack listener as `::ffff:a.b.c.d` is still trusted (#2122), and an
  IPv4 peer or hop in its mapped form too, so an entry written `::ffff:a.b.c.d` trusts the IPv4
  peer the proxy trusts by it (#2154). **The two readers read one
  grammar:** the proxy took any prefix `Number()` reads (`/8.0`, `/0x8`, `/1e1`, `12.0.0.0/8/9` as
  `/8`), which the backend refuses; it now takes what Python's `ipaddress` takes — ASCII digits, or
  for IPv4 a dotted netmask or hostmask — and both test suites walk one list of cases,
  `backend/tests/fixtures/trusted_proxy_entries.json`. They find the line one way too (#2241): the
  proxy took only `^TRUSTED_PROXY_IPS=` and the first such line; it now reads the file as
  python-dotenv and pydantic-settings do — an optional `export`, the name in any case or in single
  quotes, blanks around `=`, a quoted value or an unquoted one with a comment after a blank cut, the last
  line winning — over one list, `backend/tests/fixtures/trusted_proxy_env_lines.json`, and the E2E
  and fuzz harnesses (`scripts/e2e_local.sh`, `scripts/api_fuzz.sh`) drop each of those spellings
  from the `.env` copy they start the stack on. Both readers follow a save
  without a restart — the backend clears its settings cache, the frontend proxy re-reads the line
  when the file's inode, size, mtime or ctime changes and keeps no read without a trust line; a
  file emptied by an in-place save keeps the last list for two seconds on a monotonic clock, then
  trusts nobody until it holds a list again, with one warning (`[proxy] backend env file stayed
  empty; trusting no proxy for now`); the third reader, the public landing (`landing_static._forward_headers`,
  a process the backend starts, judging by the backend's own `client_ip`), keeps its own cached
  settings and follows at the next backend restart — and the proxy reports the list it applies on every request
  (`x-balance-trusted-proxies`), which `GET /system/config` returns as `trusted_proxy_ips_proxy` /
  `_in_sync`, so a save that reached one reader and not the other is visible. Measured through the
  real stack in `frontend/e2e/proxy-trust.spec.ts`. Every reader and writer of `.env` resolves the
  path through `config.env_file_path()` (`BALANCE_ENV_FILE`), which is what lets the E2E harness
  write the config path against a copy: no spec had ever done a `PUT /system/config`, and one
  would have rewritten the real file.
- **`.env` is read as written — no `${…}` expansion (#1613).** The settings read `backend/.env`
  through python-dotenv, whose default expands `${NAME}` and `${NAME:-default}` against the file
  and the process environment, in every quoting form. `PUT /system/config` writes values into that
  file and `GET /system/config` shows the bank redirect address in clear, so a signed-in session
  could save `http://x${SECRET_KEY}/api/v1/sync/callback` — the address check passes it — and read
  `SECRET_KEY` back: the key a session must never read, since it signs the login challenge and
  derives the TOTP, channel and backup keys. `API_TOKEN` went the same way, and so did whatever
  only the process environment holds, while a stored `SMTP_PASS`
  would have carried a secret to whichever mail host the settings name. `config.Settings` now
  swaps the stock dotenv source for `_LiteralDotEnvSettingsSource`, which reads with
  `interpolate=False`; `settings_customise_sources` rebuilds it from the stock source's own
  options, so `Settings(_env_file=…)` still reads the file it names. Nothing shipped used
  expansion (`.env.example` holds none); a hand-written `${…}` is now that text. The other
  free-text values the screen shows in clear — the mail settings, the Ollama address, the model —
  are database-managed and reach `Settings` as init values, which were never expanded. The writer
  does not refuse `$`: with no expanding reader left it is a character, and an SMTP password may
  carry one. The file's other readers never answered a session: the frontend unit loaded it whole
  with `EnvironmentFile=` (since #1765 it loads only `backend/.env.frontend`), and `proxy-headers.mjs`,
  `apply_update.sh` and the rotation script match lines as text. `tests/test_env_is_read_literally.py`
  sends the four reference forms through the route and reads them back, checks the values the
  route stores without showing, and reads a file of them through `Settings` alone. The override
  sits on pydantic-settings' private per-file hook (`_read_env_file`): a release that renames it
  turns that test red instead of switching the protection off unseen.
- **A value written to `.env` is one line (#1739).** `_format_env_value` refuses (422) a value with
  any control character but tab — C0, DEL, C1 — or U+2028/U+2029, not only `\n` and `\r`:
  `str.splitlines()` breaks on eight of them, and `_upsert_env` read the file back with it, so such
  a character came out of the next save as a line of its own. `_upsert_env` now splits on `\n`
  alone, as the reader does, so a character already in the file stays inside its line. A quoted
  value has its backslashes escaped, because the reader un-escapes `\\`, `\"` and `\n` inside
  double quotes. `tests/test_env_write_under_sandbox.py` holds the eight characters, one already in
  the file, and the round trip of a quoted value. Since #1998 the rule is one module,
  `app/core/env_lines.py` (a STOP path like the route since #2106), and every writer of `.env`
  goes through it: the route, the heal
  (`heal_env_defaults.py`) and the rotation (`rotate_secret.py`), which split the file with
  `splitlines()` and so turned a U+2028 inside a value into a setting of its own. `install.sh`
  wrote with `sed`, which took `&` and `|` in a value for its own syntax, and appended whatever
  came; its `env_write`, run by root's own `python3 -I` because root may not import from the
  service user's tree, carries the same rule, an empty value excepted (it stays `KEY=`), and
  `tests/test_env_writers_keep_one_line.py` holds the two together. As `printf >>` and `sed -i`
  did, it appends a new line in place and writes a changed one to a copy beside the file, with its
  owner and mode, that replaces it whole. A first version opened `.env` for writing before it
  encoded the text, so a value that was not UTF-8 left the file empty, its keys with it. The
  route's `_write_env_in_place` did the same until #2102: `format_env_value` now refuses (422) a
  value that cannot be written as UTF-8 — a lone surrogate, the form a byte that is not UTF-8 takes
  in a path read from the environment — before the file is opened. A JSON body carrying one is
  refused by its schema, and that 422 echoes the input: `main._json_safe` writes the surrogate as
  its escape, where the response failed to encode it and answered 500.
  **A key on two lines takes a save on both (#2114).** The reader keeps a key's last line;
  `_upsert_env` rewrote only the first, so a save that said it had landed left the old value in
  force. It now sets every line the key has, as `env_write` and the rotation's writer already did
  (`test_env_write_under_sandbox.py`). The rotation's reader (`rotate_secret._read_env_value`)
  took the first `SECRET_KEY` line, decrypted with a key the app did not use and aborted; it takes
  the last now, as the app does (`test_rotate_secret_cli.py`). Since #2155 it reads through the
  app's own reader, python-dotenv without expansion: it skipped `export DATABASE_URL=…` and
  re-encrypted the default database instead, and kept the backslashes `format_env_value` escapes
  inside double quotes. Its writer replaces every line that reader takes `SECRET_KEY` from
  (an `export` prefix, spaces around `=`), or the app would stay on the old key over a re-encrypted
  database. Since #2170 both read a name in any case, as the app does (`case_sensitive=False`):
  a hand-written `database_url=` was the app's database while the rotation re-encrypted the
  default one, and a later `secret_key=` line kept the app on the old key. The heal
  (`heal_env_defaults.dead_lines`) reads a line's name the same way, `export` and case included.
  **An `export` line is a line of its key (#2170).** The route's writer (`_upsert_env`)
  and the frontend file's copier (`app/core/frontend_env.py`) matched `KEY=` only, so a save
  rewrote `KEY=a` and left a later `export KEY=b` in force, and `.env.frontend` never carried an
  exported key. Both take an optional `export` before the name now, as python-dotenv does; a save
  writes the line back without it, and so does the copy (`test_env_export_lines.py`).
  **A name in any case is its key (#2226).** `_upsert_env` matched upper-case names only, so a
  save rewrote `KEY=a` and left a later `key=b`, which the app reads, in force. It matches a name
  in any case now and writes every line of the key back in capitals (`test_env_lower_case_keys.py`).
  The frontend file's copier did the same, so a hand-written `api_token=` never reached the
  frontend's render routes. It reads a name in any case and takes the line the app takes — python-dotenv
  keeps a spelling where it first came, so of `KEY=a`, `key=b`, `KEY=c` the app reads b — and
  writes the name in capitals, as the unit's `EnvironmentFile=` and the frontend read it.
  **The copy holds the app's value, or a line that refuses (#2260).** The copier matched lines with
  a regex of its own and copied the value as written, so a quoted name, a first line behind a BOM
  and a quote left open reached the frontend as a value the app does not read. It now takes the
  values from python-dotenv as the app reads the file (`app/core/frontend_env_copy.py`) and writes
  each bare when that is safe, else in double quotes escaped as systemd reads them back.
  `TRUSTED_PROXY_IPS`, which `proxy-headers.mjs` also parses, is written only bare (printable ASCII
  without a quote, a backslash or a `$`, no blank before a `#`), and has a line whenever the
  backend's process environment does not set it, the app's default when `.env` sets none, because
  without one the proxy kept the list its process started with. A value the process environment
  sets wins over `.env`, as in `Settings`; for the trust list that means no line at all, so the
  proxy reads its own environment as the backend does (a cloud tenant sets it in the stack, for
  both processes). A value no line carries (a control character, a
  BOM, a noncharacter, or a trust list outside the bare form) is never replaced by a laxer one: the
  trust list is written empty, a TLS path becomes one that cannot exist and the bind host the
  TEST-NET address `192.0.2.1`, so the frontend refuses to start, and `API_TOKEN` and
  `DEMO_INSTANCE` are left out. The warning names the key, never the value
  (`test_the_harness_env_copy_drops_the_trust_line_as_the_app_reads_it.py`, which also asks node).
  **The scripts read it the same way (#2221).** `scripts/database_path.sh` (the database the
  pre-update copy takes), `apply_update.sh` (the recorded bundle, the landing switch, the update
  channel, the bank certificate's path), `smoke_check.sh` (the token) and `install.sh` (`env_last`,
  `app_database`, the channel, the proxies, the key and token it fills in) matched `^NAME=` with sed
  or grep, so an `export DATABASE_URL=` or `database_url=` line had the update copy balance.db in the
  default folder, and an `export SECRET_KEY=` line got a new key written after it, which the app then
  read. Each carries one reader now, `env_value`, the app's rule (an optional `export`, the name in
  any case, spaces around `=`, the last line, a quoted value as quoted, else up to a `#` after a space),
  and since #2238 reads the file as one text, as python-dotenv does: a quoted value runs over lines
  and the lines it holds are not settings, the escapes in quotes are decoded (`\n`, `\t`, `\"` and
  the rest in double quotes, `\'` and `\\` in single), a bare name without `=` unsets it, and of
  `KEY=a`, `key=b`, `KEY=c` it reads b. The installer's writer (`env_write`) finds a key's lines by
  the line rule, still one line at a time; `backup_copy._setting` reads the name in any case.
  `test_env_readers_read_as_the_app.py` runs each over every line shape, and each copy over six
  hundred random files, against the app's own reader.
- **Outgoing mail verifies the mail server before it logs in (#1761).** `email_alerts.py` and
  `report_mailer.py` upgrade with `starttls(context=ssl.create_default_context())`: the server's
  certificate must chain to an authority the machine trusts and name `SMTP_HOST`, or the handshake
  fails and `SMTP_PASS` is never sent. Neither mailer has an implicit-TLS (port 465) path. The
  Apprise email channels (`mailtos://`) do the same inside Apprise, unless the channel URL carries
  `verify=no`. `tests/test_outgoing_mail_verifies_the_server.py` runs a STARTTLS server on loopback
  with a self-signed certificate, one for another name, and a trusted one as the control.
- **A mail's HTML quotes data as text (#1762).** `email_alerts._build_html` escapes an alert's
  label and detail with `html.escape`, and `report_mailer._escape` (the same function) covers the
  report's name and heading, the one-line body, the sender's message and the unsubscribe note: `<`, `>`, `&` and both quotes arrive as entities, and the only tags in a body
  are the template's own. The plain-text parts stay as written. Apprise channels get their body
  declared as text (`body_format=NotifyFormat.TEXT` in `notification_channels._send_to_apprise_url`),
  so the daily alert digest and the copilot digest are escaped for a channel that renders HTML (an
  email) and unchanged for a text one. `tests/test_alert_mail_escapes_what_it_quotes.py`.
- **A saved destination is judged before it is stored (#1768, #1730).** An Apprise channel URL and
  the Ollama address are typed by the owner and fetched by the server later.
  `services/outbound_destination.check_destination` resolves the host (`getaddrinfo`, so numeric
  spellings count) and refuses, with a `ValueError` the routes turn into 422, any address in
  169.254.0.0/16 or fe80::/10 (IPv4-mapped included; the other wrapped forms and two more
  metadata addresses since #1993, below), and a loopback or unspecified address on
  this app's own port: 8000, 3000, and the ports `REPORT_PDF_RENDER_URL` and
  `ENABLE_BANKING_REDIRECT_URL` name. A name that does not resolve passes (the sender cannot reach
  it either); Ollama on `127.0.0.1:11434` or the LAN passes. It runs in `validate_target_url`
  (channel create and change), `PUT /system/config` for `assistant_ollama_url`, and
  `POST /assistant/models` for Ollama before the server is asked, each through `asyncio.to_thread`
  because the lookup blocks. `llm_providers._ollama_base` raises on a `?` or `#` in the address,
  and `active_config` then treats Ollama as not configured; the connection test names that reason
  instead of "no provider" (#2069), and the settings screen has a sentence of its own for a 422 on
  an address with a `?` or `#`, apart from the one for this app or a link-local network.
  `tests/test_outbound_destinations.py` holds the table.
- **A destination is judged again when it is used, and every address of this machine counts
  (#1779).** A channel stored before the rule, and an address written to `.env` by hand, never
  met the save-time check, so the same check runs before every send:
  `notification_channels._send_to_apprise_url` (dispatch and the test button — a refusal becomes
  the channel's `last_error`, which the settings screen shows), `llm_providers` for Ollama
  (`_judged_ollama_base`, before `chat_completion`, `list_models` and `stream_completion` ask;
  the connection test and the copilot's provider error show the reason through
  `assistant_agent._short_error`), both mailers for `SMTP_HOST`/`SMTP_PORT`
  (`outbound_destination.check_address` in `email_alerts.send_alert_email` and
  `report_mailer._send_via_smtp`; a report share answers 502 with the reason, a scheduled one
  records it), and a web push
  endpoint in `push_notifications.send_push` (skipped with a log line that leaves the endpoint
  out, since it carries the subscription's token; the subscription stays active). `SMTP_HOST` is
  also judged on save in `PUT /system/config` (422), with the port it will be used on, and a push
  endpoint on `POST /notifications/subscribe` (422). Both judge a push endpoint as requests, which
  pywebpush posts with, prepares it (`push_notifications.check_endpoint`, #2165), as the fcm token
  address is judged: `https://169.254.169.254\@203.0.113.10/wpush/x` passed a check that saw
  203.0.113.10 while requests connected to 169.254.169.254, and an endpoint requests cannot read is
  refused without its text, which is the endpoint and its token. An Apprise URL can name the server its plugin
  connects to in its query instead of its host — `smtp=` on the mail schemes, `xmpp=` on
  xmpp/xmpps, in any case, which is every such parameter apprise 1.13 and 2.0 read — and
  `check_apprise_target` judges that server too, with the URL's port, on save and before each
  send. A refusal
  is a `RefusedDestination` (a `ValueError`) whose message names the rule and never the address,
  so the log line carries no credential or topic. "This app itself" is now any address of this
  machine — loopback, the unspecified address, or one an interface holds, which the kernel answers
  by letting a socket bind to it (port 0, nothing sent), asked when judging and never at import —
  on the port of one of its services: 8000, 3000, the demo's 8100, 8101 and 3001, `LANDING_PORT`, and
  the ports `REPORT_PDF_RENDER_URL` and `ENABLE_BANKING_REDIRECT_URL` name. A local mail server
  on 25 or 587, and Ollama on this machine's LAN address and its own port, pass.
  `tests/test_destinations_are_judged_when_sent.py` stores each kind past the save-time check and
  records what was contacted: nothing.
  A name was judged by what it resolved
  to at that moment, and the sender resolved it again to connect, so a name answering a public
  address to the check and this machine's to the sender (DNS rebinding) reached a refused address
  (#2221, item 1). A channel send (`_send_to_apprise_url`: every plugin, the Bluesky server a DID
  document names and a webhook included) and a web push (`push_notifications._post_push`) now run
  inside `outbound_destination.connections_judged`: a process audit hook judges each `socket.connect`
  (and UDP `sendto`) made in that thread or task on the address it is about to reach, with
  `check_address`, and refuses it before a byte leaves; the refusal is kept, so the channel's error
  names it although Apprise swallows the exception. Outside the context nothing is judged (the
  backend's own calls to this machine). Apprise 2.x sends a plugin on a worker of its own thread
  pool, under a copy of the caller's context, so that worker's connects are judged too (#2350).
  Not covered: a thread a plugin starts itself with no copy of the context, and a connect to a name
  rather than an address (Apprise's IRC socket, judged by what the name resolves to then). The alert, report and waitlist mail on
  `SMTP_HOST` (blocking `smtplib` in a thread) now connect inside it too (#2241, item 1), through
  `outbound_destination.judged_send`, which raises the kept refusal whatever the client made of it.
  The audit hook cannot judge the senders on httpx's async client: uvicorn runs on uvloop when it is
  installed (`uvicorn[standard]` installs it, and the unit names no loop), and uvloop resolves and
  connects in libuv, outside Python's sockets. So Ollama (`chat_completion`, `list_models`,
  `stream_completion`) and SimpleFIN's claim
  and `/accounts` (its destination-refused error) give their client
  `outbound_destination.judged_transport()`: it looks the name up once itself, judges every address
  it got with `check_address`, and connects only to those, by address, on either loop; TLS still
  checks the certificate against the name. Given a transport, httpx reads no proxy from the
  environment for that client.
  `tests/test_a_judged_address_is_the_one_connected_to.py` rebinds a name to a loopback server on
  a port of this app's: no channel, Bluesky login, push, Ollama prompt, SimpleFIN
  handshake or mail reaches it; the three on httpx are run on the asyncio loop and on uvloop.
- **Metadata addresses in every form, the host Apprise reaches, and no redirect after the check
  (#1993).** `check_address` also refuses the two metadata services outside link-local,
  100.100.100.200 and fd00:ec2::254 (only those: the CGNAT and ULA ranges around them hold
  Tailscale and LAN hosts a local Ollama or mail server lives on), and judges the IPv4 address an
  IPv6 form leads to beside the form itself: IPv4-mapped, IPv4-compatible (`::a.b.c.d`), NAT64
  (64:ff9b::/96, and since #2104 the local-use 64:ff9b:1::/48 on its low 32 bits), 6to4
  (2002::/16) and, since #2104, Teredo (2001::/32: the server and the client it carries), so
  169.254.169.254 wrapped in any of them is refused, as a
  literal or as what a name resolves to. Allowed by choice, as the module's docstring records: a
  name that does not resolve, and loopback or the LAN on any port that is not one of this app's.
  `check_apprise_target` also judges the host and port Apprise's own parser reads
  (`apprise.URLBase.parse_url`): Apprise takes the host after the first `@` and finds one after
  three slashes, where `urlsplit` takes the last `@` or finds none, so
  `json://a@127.0.0.1:8000@203.0.113.10/` reached the backend past both checks. Apprise's port is
  the query's `port` when there is one, which outranks the URL's and which the plugin reads with
  `int()` (`?port=8_000` is 8000), so `json://127.0.0.1/?port=8000` is refused too. A server its
  query names is judged on that port. A sender follows no redirect, since the address a 3xx names
  was never judged: `_send_to_apprise_url` turns `redirects` off on every loaded plugin (a URL's
  own `redirect=yes` outranks the asset's default), and `send_push` hands `pywebpush` a requests
  session whose `max_redirects` is 0, so the first 3xx raises and is logged like any failure.
  It gives a push service ten seconds (#1983): the library's default waits for ever. The post runs
  in a worker thread (#2113): pywebpush and requests block, and on the event loop a slow push
  service held every other request of the backend
  (`tests/test_a_web_push_does_not_hold_the_event_loop.py`).
  `tests/test_outbound_destinations.py` holds every form, and a loopback server that answers 307
  to the metadata address: the suite's network brake records no connection from either sender.
- **An Apprise target is one URL, and a key file it downloads is judged (#2104).** Apprise splits
  a target on commas, spaces and line breaks, sends to every URL it finds and skips text before
  one (`apprise.utils.parse.parse_urls`, which `Apprise.add` runs), while the check judged the
  target as one string: `json://203.0.113.10/,json://127.0.0.1:8000/` was saved and reached the
  backend. On save and before each send `check_apprise_target` refuses a target unless that split
  gives back the target itself, and `_send_to_apprise_url` refuses when Apprise loaded more than
  one plugin from it. Two destinations are two channels. A `keyfile=` in the query (fcm's
  service-account key) is a file Apprise downloads when it names a web address:
  `check_apprise_target` reads it as the plugin does (Apprise's own query parse, which splits on
  `;` too and lower-cases the key, then a second unquote) and judges an http or https one like a
  target, so `fcm://p/d?keyfile=http://169.254.169.254/latest/meta-data/key.json` is refused. A
  key file on this machine (a path or `file://`) is refused too since #2171 (below); any other
  scheme is refused. `tests/test_outbound_destinations.py` holds both tables, the targets of several URLs
  and the key files Apprise downloads.
- **Everything an Apprise URL makes the server fetch is judged (#2141).** Fcm's key was not the
  only file: Apprise 1.13 also downloads a `template=` (discord, slack, telegram, workflows),
  vapid's `keyfile=` and `subfile=`, and a mail's PGP key (`pgppub=`, `pgpkey=`, `pgpprv=`) when
  one names a web address (2.0 reads the same keys but `pgpkey=`, dropped with `use_pgp=`; the
  keys 2.0 added name no server and no file), and
  `discord://1234/abcd?template=http://169.254.169.254/t.json`
  reached the metadata address. `check_apprise_target` reads every one of these keys as it reads
  the key file (`_APPRISE_FILE_PARAMS`), on save and before each send. Nor does a download follow
  a redirect: the switch `_send_to_apprise_url` turns off on each plugin did not reach the files
  it downloads, and a key file on a loopback host that answered 307 to the metadata address made
  the fcm send connect there. The send now builds Apprise on an asset whose `http_redirects` is
  off, the default every such download takes, and `check_apprise_target` refuses a file whose own
  URL says `redirect=yes`, which would outrank that default. Fcm's signed token request goes to
  the `token_uri` written inside the key file, which no check read: `_send_to_apprise_url` judges
  that address with `check_destination` once the plugin has loaded the file and before the
  request (`_judging_the_token_address`, around the plugin's `oauth.load`), so a key naming
  `http://169.254.169.254/token` is refused with nothing sent and the refusal is the channel's
  error. It judges the URL as requests prepares it, not the raw string: requests ends a host at
  a backslash, where `urlsplit` reads past it, so `http://169.254.169.254\@203.0.113.10/token`
  passed a check that saw 203.0.113.10 and the signed request went to 169.254.169.254. That request follows no redirect either: it took the plugin's switch when the plugin was
  made, before the send turned the switch off, so the send turns it off on the request too. A
  server the query names (`smtp=`, `xmpp=`) is read from Apprise's own query parse as well, with
  the plugin's second unquote: the standard library's parse split only on '&', so
  `mailto://a@203.0.113.10?x=1;smtp=127.0.0.1&port=3000` passed and the mail went to
  127.0.0.1:3000, and a host quoted twice (`127%252E0%252E0%252E1`) resolved to nothing at the
  check and to 127.0.0.1 in the plugin. Three routes reached an address the URL does not name
  (#2188). A web push channel (`vapid://`) posts, on Apprise 2.x, to the endpoint written in its
  subscription file, a file on this machine or a download: `check_apprise_target` refuses a vapid
  target in any case, before Apprise makes the plugin, so neither its key nor that file is loaded
  (Balance's own web push is no Apprise channel). Matrix (`matrixs://`) asks the host's
  `.well-known/matrix/client` for its homeserver and logs in there, over http too in 1.13: the
  send turns that discovery off on every matrix plugin (`discovery = False`), so a channel reaches
  only the host and port its URL names, and a homeserver found only through delegation is named in
  the URL. Off rather than judged: the plugin asks the discovered address inside its own discovery
  and posts an encrypted upload to it with requests directly, past any one hook. Bluesky
  (`bsky://`) logs in, password and all, at the server its DID document names
  (`serviceEndpoint`), the document fetched from plc.directory or from a `did:web` DID's own host,
  and it has no switch: the send judges every request of the plugin before it goes, as requests
  prepares the URL (`_judging_each_request`, around the plugin's `_fetch`, the one door its
  requests take in 1.13 and 2.0), and a refusal is the channel's error with nothing sent. Apprise
  2.x itself refuses a `serviceEndpoint` that is not https or carries a user part (the backslash
  form requests would end the host at), before any login (#2350).
  `tests/test_a_channel_fetches_only_what_was_judged.py` holds each case.
- **A cloud tenant reaches only the public internet (#2244).** On a self-hosted box a destination
  on the owner's LAN is a feature (a local Ollama, a mail server in the house), and stays allowed.
  On a Balance Cloud tenant (`BALANCE_DEPLOYMENT=cloud`) the network behind it is the hosting
  side's, so `check_address` holds every destination to public addresses, as `public_only` does:
  no loopback (127.0.0.0/8, ::1), private (10/8, 172.16/12, 192.168/16), link-local
  (169.254.0.0/16, metadata included, fe80::/10), shared (100.64.0.0/10), unique-local
  (fc00::/7), unspecified or 0.0.0.0/8, multicast or reserved address, nor an IPv6 form that leads <!-- balance:allow-host -->
  to one (mapped, compatible, 6to4, Teredo, NAT64). It does so after resolving the name and again
  on every connect (`judged_transport`, `connections_judged`), so a name that rebinds after the
  check and a redirect a client follows are judged on the address actually connected to. That
  covers the mail server, every notification channel (the webhooks) and a web push endpoint, and
  stands behind the Ollama address, which a cloud tenant is refused outright before any address is
  judged (#2328: a 403 on save, `_ollama_base` raises, and the External services row names no Ollama server there); the refusal says "a cloud instance reaches only the public internet" and names no
  address. The one exception is `hosting_side`, for an address only the hosting side sets in the
  environment: the shared report renderer (`REPORT_RENDERER_URL`), which sits on the tenant's own
  network, and the mail server when the hosting side sets `SMTP_HOST_HOSTING_SIDE=true` in the
  environment (a relay on that network; `hosting_side_mail_server`, on the check and on every
  connect of the send, and only to `SMTP_HOST` on `SMTP_PORT`). Both stay held to the other rules.
  Without the setting, and on a self-hosted box, the mail server is judged as before. The limit is the audit hook's: a thread a sender
  starts is outside `connections_judged`. `tests/test_cloud_outbound_destinations.py` holds every
  range, the split, the rebinding, the redirect and each destination kind.
- **Behind the egress proxy, and only the allow-listed services (cloud #849).** A cloud tenant's
  network reaches the internet only through the hosting side's forward proxy,
  `BALANCE_EGRESS_PROXY` (`http://host:port`, empty on a self-hosted box: nothing changes). The app
  exports it as the proxy variables (loopback and the report renderer bypass it), and
  `judged_transport` takes it explicitly. The proxy's own address is the hosting side's: a connect
  to it is judged with `hosting_side`. As the connect then goes to the proxy, the destination is
  judged on its name before each request instead: `judged_transport` before every request, and in
  a send every request `requests` sends (each hop of a redirect too, wrapped in `HTTPAdapter.send`).
  A name that resolves here is judged on every address it gives (a literal as written) before it
  reaches the proxy (`judge_behind_proxy`); a name that does not resolve here goes to the proxy,
  which resolves it and refuses non-public, metadata and rebinding targets itself (the tenant's
  network may resolve no public name). On a cloud tenant the host must be on `cloud_egress_hosts`
  either way. On cloud the address is read from the process environment only, as
  `REPORT_RENDERER_URL` is: a line in `/data/.env` or a saved setting never sets it.
  On a cloud tenant a notification channel must be one of the Apprise presets in
  `notification_channels` (Discord, Telegram, Slack, Pushover, by the plugin the URL parses to,
  on save and before every send), and a web push endpoint one of the browsers' push services in
  `push_notifications`; SimpleFIN is held to SimpleFIN Bridge's hosts everywhere, and a refused
  host logs a line naming neither host nor token.
  Mail (SMTP) is no HTTP and does not go through the proxy. `tests/test_egress_proxy.py` holds it.
- **A file on this machine is never read for a channel (#2171, item 12).** Those keys named a
  local file as well (a path, relative to the service's directory too, or `file://`), which
  Apprise read as `balance` and sent on: `discord://1/abc?template=/opt/balance/backend/data/a.json`
  posted the file's text to the webhook, so whoever could write a channel could send any readable
  JSON off the box. `check_apprise_target` now refuses such a value of every one of those keys on
  any scheme, on save and before each send, before Apprise makes the plugin, with the reason in
  words. The one exception is `template=` on the schemes that send it as the provider's own
  template name and read no file (`_APPRISE_TEMPLATE_NAMES`: sendgrid, onesignal, whatsapp,
  notifyre, sendpulse). An fcm key or a template is now hosted at a web address, judged as above.
  The same test file holds the cases, one per key.
- **SimpleFIN Bridge is an outbound destination the reader's token names (#1795).** The setup
  token is the base64 of a claim URL. Since #1993 its host is a fixed list, the client's bridge
  hosts (beta-bridge.simplefin.org and bridge.simplefin.org, the integrations catalogue's row,
  which a test holds equal): `services/simplefin.py` speaks to those alone, only
  over `https` (certificates verified, 30 s timeout on every call, no redirect followed, and since
  #1998 no answer read past 32 MiB, the client's answer bound: a longer one is refused unread, by its
  declared length or its streamed bytes, as `simplefin.provider_error`), and
  judges the host with `check_destination` too: before the claim, the access URL's after it, and
  before every `/accounts` call. Another host, a link-local or a this-app address is refused
  (`simplefin.destination_refused`) with nothing sent. Since #2344 (CodeQL `py/full-ssrf`) every
  address a bridge host resolves to must be public as well (`check_destination(..., public_only=True)`):
  no loopback, private, shared (100.64.0.0/10), link-local, multicast, reserved or unspecified
  address, an IPv6 unique-local or IPv4-mapped form included (the NAT64 well-known prefix is
  allowed, provided its embedded IPv4 address is public); pinned to port 443; judged before each call and again on
  each connect (`judged_transport(public_only=True)`, which connects only to an address it judged:
  DNS rebinding). The URL a request goes to is rebuilt on an origin from the two-host bridge
  allowlist in `simplefin.py`, never the host the token or the stored access URL names. Connecting
  and disconnecting want a named
  key's `admin` scope (Named API keys, below). Two connects at once claim one token: the check that
  none is stored, the claim and the write hold one lock (`simplefin_sync._connect_lock`, #1998), so
  the second answers `simplefin.already_connected` before its token is spent; it used to claim too,
  and its insert failed on the settings row, leaving an access nobody holds
  (`tests/test_two_simplefin_connects_at_once.py`).
  The access URL's user and password travel as the Basic auth header, never in a request's URL; the
  module logs no URL, quotes no HTTP library's error text (it carries the URL) and chains no
  exception that could; a failure is a `SimpleFinError` with a sentence written there. The
  bridge's `errlist` messages reach the reader through `redact_sensitive_text` with control
  characters removed and a 300-character cap, which also covers the URL-userinfo shape
  (`_URL_CREDS_RE`; `test_simplefin_client.py` holds it for the access URL). A 403 at the claim
  tells the reader the token may have leaked, as the protocol requires; a 403 at `/accounts` stores
  the refusal and stops the sync, job and button, until the reader connects again.
  `tests/test_simplefin_sync.py` runs connect, two syncs, the status routes, a refusal and a
  disconnect and finds none of the access URL, its password, the claim path or the setup token in
  any log record or response.

### Outbound clients the connect judge does not see (#2264)

An httpx client is judged at the connect only when it is given
`outbound_destination.judged_transport(…)` (above: the audit hook cannot see httpx's async client
under uvloop). Every other httpx client under `backend/app` is a row below, one row per client,
with where it goes and why it is not judged: a host fixed in the code (no redirect followed,
httpx's default), or an address only the operator's `.env` sets, which no route writes and no
request derives. `scripts/check_outbound_clients.py` reads this table and the code and fails on a
client that is neither judged nor listed, on a row that names no such client, on a judged transport
beside a `proxy=`, `mounts=` or `**` (httpx sends through those, past the transport), and on a
spelling it cannot follow (httpx's client handed on uncalled, a subclass, `getattr` on httpx, an
httpx submodule), which no row can list (`tests/test_check_outbound_clients.py` runs it on the tree
and on planted clients). It reads httpx only: another async client (aiohttp, websockets,
`asyncio.open_connection`) would be just as unseen by the audit hook under uvloop, and none is used
in `backend/app`. Apprise's IRC socket, which connects to a name rather than an address, is the
limit the audit hook states above.

**Outbound HTTP proxies are not supported (the owner, 12 October 2026, #2264).** A judged client
reads no `HTTP_PROXY`, `HTTPS_PROXY` or `ALL_PROXY` (given a transport, httpx reads no proxy from
the environment), because the judge must see the real destination: through a proxy it would judge
the proxy's address and never the host behind it. The listed clients below still read those
variables, so behind a proxy some calls would go through it and the judged ones would not: a
setup that half works, which is why it is not supported rather than partly. The one proxy a judged client takes is
`BALANCE_EGRESS_PROXY`, explicitly, with each destination judged on its name before the request
(above). `docs/self-hosting/install.md` tells an operator so before the install.

| Client | Destination | Why it is not judged |
|---|---|---|
| `backend/app/landing_static.py::_lifespan` | this machine's backend, `_BACKEND_ORIGIN` (loopback, port 8000) | the landing's proxy to its own backend: a fixed loopback address on a port of this app's, which the judge refuses by design |
| `backend/app/services/crypto_service.py::_fetch_coingecko_rates` | `_COINGECKO_URL` (api.coingecko.com) | fixed host |
| `backend/app/services/crypto_service.py::_get_btc_quantity` | `_BLOCKSTREAM_URL` (blockstream.info) | fixed host; the wallet address is a path part, never the host |
| `backend/app/services/crypto_service.py::_get_eth_quantity` | `_ETHERSCAN_URL` (api.etherscan.io) | fixed host; the wallet address is a query parameter |
| `backend/app/services/enable_banking.py::EnableBankingClient.__aenter__` | `ENABLE_BANKING_BASE_URL` (default api.enablebanking.com) | the operator's `.env` only |
| `backend/app/services/fx.py::_backfill_history` | `_ECB_HIST_90D_URL` (www.ecb.europa.eu) | fixed host |
| `backend/app/services/fx.py::refresh_rates` | `_ECB_URL` (www.ecb.europa.eu) | fixed host |
| `backend/app/services/llm_providers.py::chat_completion` | api.anthropic.com or api.openai.com | fixed hosts; the Ollama branch beside it is judged |
| `backend/app/services/llm_providers.py::list_models` | api.anthropic.com or api.openai.com | fixed hosts; the Ollama branch beside it is judged |
| `backend/app/services/llm_providers.py::stream_completion` | api.anthropic.com or api.openai.com | fixed hosts; the Ollama branch beside it is judged |
| `backend/app/services/model_proposals.py::run` | `API_URL` (api.anthropic.com) | fixed host |
| `backend/app/services/report_pdf_renderer.py::generate_report_pdf_bytes` | `REPORT_PDF_RENDER_URL`, else this machine's frontend on loopback port 3000 | the operator's `.env` only, never a request header (`_resolve_render_url`); the default is a port of this app's, which the judge refuses by design. The hosted renderer is judged (`hosting_side`) |
| `backend/app/services/report_pdf_renderer.py::_fetch_finished_document` | as `generate_report_pdf_bytes` | as `generate_report_pdf_bytes` |
| `backend/app/services/report_pdf_renderer.py::fetch_period_words` | the origin of `REPORT_PDF_RENDER_URL`, as above | as `generate_report_pdf_bytes` |
| `backend/app/services/report_pdf_renderer.py::fetch_workbook_words` | the origin of `REPORT_PDF_RENDER_URL`, as above | as `generate_report_pdf_bytes` |
| `backend/app/services/report_pdf_renderer.py::generate_template_pdf_bytes` | the origin of `REPORT_PDF_RENDER_URL`, as above (`_resolve_template_render_url`) | as `generate_report_pdf_bytes` |

### The repository's secret and code-scanning gates (#1617)

Each of these could not fire on the case it exists for; each now shows that it can.

- **`scripts/scan_secret_patterns.py`** reports a non-placeholder `NAME=value` secret in a tracked
  config sample (`.env.example`, shell, workflow YAML). An empty string among its placeholder
  markers made every value a placeholder, and its name pattern could not match `SECRET_KEY`. It
  now proves the rule on a 64-hex `SECRET_KEY` before every scan and exits 2 when that is not
  reported. A Python keyword argument (`Settings(SECRET_KEY=...)` in a test) is not a config
  sample; gitleaks reads Python source. Its `risky_logger_call` rule read only the line a logging
  call opens on, so a message on the next line passed unread (#2626). In Python it now reads every
  argument of a `logger.*`, `logging.*` or `getLogger(...).*` call, whatever line it sits on, and
  proves that on a multi-line case before every scan. A call it reports is rephrased so its
  message names no secret setting, never allowlisted.
- **`.gitleaks.toml`** exempts no path under `backend/tests/`. The fixtures there are allowlisted
  by anchored value, so a real key pasted into a test is reported by the commit hook, the
  preflight and CI's full-history scan. `scripts/check_secret_shapes.sh` stages a PEM and an
  Anthropic key under `backend/tests/` and requires both to be found; in CI it runs in the
  gitleaks job, the one job that installs gitleaks.
- **The scanners CI downloads are pinned by sha256 and cached** (#2707). gitleaks (the secret scans
  in `fast.yml`, `main.yml` and `ci.yml`), osv-scanner (`dependency-audit.yml`) and lychee (the link
  checks in `docs.yml`, which lychee-action downloaded with no sha256 check until #2711) come through
  `scripts/pinned_tool.sh`: from a cache under the checkout's `.git` that actions/cache restores
  and saves by the sha256 (`pinned-<sha256>`), else from the release host. The sha256 is checked on
  every use, a cache entry with other bytes is refused and fetched again, and a download that fails
  or does not match fails the job; there is no fallback to another version. The restore and the
  save are bounded (one minute in the five-minute secret scans, two elsewhere) and never fail a
  job, and the save runs only when the script offers it (#2711): after a restore that finished and
  missed within 10 s of its start (actions/cache reports a cache service that answers with errors as
  a miss, after 24 s or more of retries) and a fetch that wrote a new entry within 60 s of it, so a
  sick cache costs the job one bound, not two, and an outage of GitHub's
  release host (8 November 2026, over an hour of 503/504) no longer reddens a required check while
  the cache is warm. osv-scanner's job runs weekly and GitHub evicts an entry unused for seven days,
  so its entry is often cold; that check is no pull request's. **What the sha256 guards is the
  entry's bytes, not the restore:** actions/cache unpacks its archive before the script runs, so
  the restore trusts every job that can save to the scope it reads. A pull request's runs read their
  own scope and main's, and the merge queue's run its own and main's; only a job on main can write
  main's. A refused entry is never overwritten (a cache key is immutable): the script says so as an
  error, every run downloads until then, and a new key prefix is the way out. A new pinned download
  goes the same way: `backend/tests/test_pinned_tool.py`, in the backend suite, refuses a workflow
  `run:` that fetches a release itself, its URL written in the line or read from the workflow's, the
  job's or the step's `env` (as `$X`, `${X}` or `${{ env.X }}`), and an action known to fetch its
  tool unpinned (lychee-action).
- **CodeQL**: the required `Analyze (…)` checks prove that the analysis ran and reached code
  scanning, because the job succeeds whatever it finds. The scan (`CodeQL scan (…)`) runs on a
  self-hosted slot with the read-only token (since 15 October 2026; in the merge queue on
  GitHub's runner, so no shared slot analyses the commit that lands) and hands its SARIF to
  `Analyze (…)` on GitHub's runner, the one job with `security-events: write`, which runs nothing
  but the download, the upload and a check of the scan's result, and fails when the scan or the
  upload failed. Both run on a pull request (unless its scope finds no code to analyse), on every
  merge-queue entry (the owner, 16 October 2026: the commit that lands is the commit analysed) and
  on `main` every night. `scripts/check_ci_health.py` reads the open high and critical code-scanning alerts
  on `main`: a warning on a local push, a failed daily sweep
  (`ci-health.yml` holds `security-events: read` for it). A finding blocks a merge only through a
  `code_scanning` rule in the branch ruleset, which is a repository setting.
- **Semgrep** runs beside CodeQL with the project's own rules only (`.semgrep/balance.yml`,
  #1755): CodeQL follows data from input to a dangerous call, and Semgrep holds conventions these
  docs state, such as the SQL one above. Its job fails on any finding and uploads nothing. How it is
  pinned and run: `config-and-conventions.md` §4.

### The ZAP baseline scan of the dashboard (#1753)

- **What it measures.** `.github/workflows/zap-baseline.yml` runs OWASP ZAP's baseline scan
  (`zaproxy/action-baseline`, pinned by commit, and ZAP's image pinned by digest) against a stack
  the job starts itself, the E2E job's: the production build served by `frontend/server.mjs` on
  :3000 and the backend on loopback :8000, with the demo data seeded. It scans `https://`, with a
  certificate the job makes for 127.0.0.1, because the LAN is served over TLS and loopback in plain
  HTTP: the scan read the plain-HTTP answer no reader on the LAN gets until #1995. ZAP spiders the frontend for
  a minute and then scans **passively**: it reads the answers a browser gets (security headers,
  CSP, cookie flags, caching, information leaks, known-vulnerable JavaScript libraries) and sends
  no attack. What it adds to `backend/tests/test_security_headers.py` and
  `frontend/src/lib/security-headers.test.ts` is the headers the frontend proxy, Next and the
  backend send together, on the port the LAN talks to. It runs in the merge queue when the group
  changes what the headers, cookies, proxy or network answer come from (`.zap/`, the workflow,
  `deploy/`, a manifest or lockfile, the frontend's top-level files, `lib/`, root layout and route
  handlers, the backend's entry point, settings and landing proxy, the E2E host shim and seed
  scripts, code that names auth, a session, a header, a proxy, a cookie, the API's dependencies,
  the client's address, the CSP, CORS, TLS, a host, a cache, a report or the waitlist) or a path outside the
  trees it can place (`zap` in `scripts/ci_scope.py`), every night, and by hand. Its spider does
  not run the app's JavaScript, so it reaches the pages the server renders; the AJAX spider, which
  needs a browser, is a later step.
- **The rules are in `.zap/rules.tsv`**, in the form `zap-baseline.py -c` reads (rule id, level,
  name; tab-separated). **FAIL** turns the run red: the anti-clickjacking rule (10020) and
  `X-Content-Type-Options: nosniff` (10021). **WARN**, which is every rule the file does not name,
  is reported in the log and in the report and does not fail the run (`-I`). A choice this document
  records is taken out in the file, with the place it is recorded beside it: **IGNORE** for a whole
  rule, or **OUTOFSCOPE** with the alert reference for one alert of a rule that raises several (ZAP
  turns that into an alert filter). Today that is the CSP without `default-src`, `style-src` and
  `img-src` under *Frontend headers* above: alerts 10055-4 and 10055-6; every other alert of the
  CSP rule stays WARN. ZAP's clickjacking rule stands down on a page whose CSP has
  `frame-ancestors`, so on the app's pages 10020 goes red only when both are gone.
- **No issue, and a token that only reads.** The action opens a GitHub issue with the findings by
  default; `allow_issue_writing: false` turns that off, and the workflow's token has
  `contents: read` only. The report (Markdown, JSON and HTML) is the run's `zap-baseline-report`
  artifact.

### Login / sessions / 2FA (Sprint 6)

- **Single-user**: at most one row in `auth_users`. Crypto primitives in
  `app/core/security.py` (Argon2id password hash, SHA-256 session token hash,
  pyotp TOTP, Fernet-encrypted TOTP secret via HKDF-SHA256 from `SECRET_KEY`,
  Argon2 recovery codes, HMAC login challenge between password and 2FA step).
- **Auth service** (`app/services/auth_service.py`): user management, TOTP enrollment,
  lockout (`LOGIN_MAX_FAILED_ATTEMPTS`/`LOGIN_LOCKOUT_MINUTES`; once a lock has passed, the next
  failure counts as the first of a new run, so one wrong attempt after the wait does not lock
  again — #1760, `test_lock_counter_starts_again_after_the_wait.py`; the count is raised, and the
  lock set, by one UPDATE on the stored row, so wrong passwords at once each count and one that
  loaded the row before a sign-in cleared it counts one rather than writing the old count back —
  #2142; a sign-in clears the count, the lock and stamps `last_login_at` by one UPDATE too, since
  a write through the loaded row left out a column whose loaded value matched, so a count or a
  lock another connection wrote after the load survived it — #2166,
  `test_every_wrong_password_counts_toward_the_lock.py`), server-side sessions
  (absolute + idle timeout, per-session CSRF token, idle window slides on activity; a slide that
  would move its end by less than a step — a minute, or a tenth of the idle timeout where that is
  shorter — is not written, so the window ends at most one step early and never late (one ending
  past now + idle, after a shorter timeout, is written at once), and every
  check still runs on every request, #2696, `test_the_first_load_reads_less.py`),
  recovery code consumption, audit log (`login_audit`).
  **Recovery codes from the app (#1068):** `GET /auth/recovery-codes` answers the count of unused
  codes (never the codes); `POST /auth/recovery-codes/regenerate` replaces the set after the
  password AND the current TOTP code are both verified, returns the new codes once and writes an
  audit row (`recovery_codes_regenerated`, or `…_refused` on a wrong factor). The panel sits
  behind the account menu beside Change password.
  **A new authenticator from the app (#1235):** `POST /auth/totp/re-enroll/begin` issues a new
  secret (QR, text) after the password AND either the current TOTP code or a recovery code (spent
  by the use) are verified; nothing is written — the pending secret rides back to the browser
  encrypted inside an HMAC-signed token with a ten-minute life (`app/core/pending_totp.py`, the
  login challenge's shape, so no column and no migration), and `POST /auth/totp/re-enroll/confirm`
  replaces `totp_secret` only when the first code from the new app verifies against the token's
  secret and the token is the caller's own: its user, the CSRF token of the session that began it
  and the secret it replaces (#2015, below). The old app keeps working until then; passkeys and
  recovery codes are untouched. Audit rows `totp_reenroll_begun` / `totp_reenrolled` /
  `totp_reenroll_refused`. The panel sits behind the account menu beside Recovery codes.
- **Endpoints** (`app/api/v1/endpoints/auth.py`, prefix `/api/v1/auth`): `GET /status`
  (open), `POST /setup` + `POST /setup/confirm` (until setup is complete; once an account row
  exists, both ask for its current password — #1614, under the 2FA reset CLI below; until setup is
  finished (no account yet, or one whose 2FA is not confirmed, as after a 2FA reset, #2628) and
  `SETUP_TOKEN` is set, both answer 403 `setup.token_required` before any password is checked
  unless `X-Setup-Token` carries it, compared in constant time, each refusal counted toward the
  per-IP sign-in brake (429) — a hosted tenant's welcome link
  hands it over in its fragment, `/#setup=<token>`, which `lib/auth/setup-token.ts` takes out of
  the address bar and sends with these two calls only, #2467; with
  `BALANCE_DEPLOYMENT=cloud` and no `SETUP_TOKEN` it fails closed: both answer 403
  `setup.token_not_configured`, braked and logged the same way, until setup is finished, #2230;
  past `SETUP_TOKEN_EXPIRES_AT` the right token is refused as 403 `setup.token_expired`, and an
  end that is no ISO 8601 time counts as passed, the log saying so and never naming the value,
  #2623). `POST /setup/check` (open, no body, #2623) answers whether this tab's token still opens
  setup — 204, or the same 403 codes as the two setup routes — and opens nothing itself; 409
  `setup.already_complete` once setup is finished, and every call spends from the per-IP sign-in
  brake. `/status` says `setup_token_required` while setup is unfinished and the token is demanded,
  and the frontend then shows the wizard only after the check accepted the link's token
  (`components/auth/setup-token-gate.tsx`): without a token, or with one that does not work, it
  shows a message and, where `forgot_password_url` is set, the way to a new link. `/status` also
  says `hosted` (`BALANCE_DEPLOYMENT=cloud`, #2903), the one deployment fact a visitor without a
  session learns: the setup screen's texts follow it alone, so a hosted reader is never sent to
  `reset_2fa` or the server's `.env`, and a status without it reads as self-hosted. ONE CLAIM:
  `create_user` writes the one account under a fixed primary key (id 1, in `auth_service`), so a second
  row collides on it, and both setup steps re-read the user, fresh (`populate_existing`), under
  the setup's write lock (`auth_service.hold_the_write_lock`): SQLite's `BEGIN IMMEDIATE`, and on
  PostgreSQL a transaction-scoped advisory lock (`pg_advisory_xact_lock` on a
  fixed key in `auth_service`, #2625), since `SELECT … FOR UPDATE` has no row to lock on an empty
  database. Any other dialect fails closed: 503 `setup.database_unsupported`, setup never runs
  unlocked. On PostgreSQL the step's transaction runs under READ COMMITTED, which the fresh re-read
  needs, with `lock_timeout` at the constant `SETUP_LOCK_TIMEOUT_MS` in `services/auth_service.py`
  (15 s, SQLite's busy timeout; no setting), so a stuck holder of the lock gets the step 503
  `setup.busy` with `Retry-After` rather than hanging it
  (#2632). The reset link a step's token check found is read afresh under the lock too, so a
  revoke or a 2FA reset that lands during the wait ends the grant for that step (#2632). Of two first runs at once one makes the account and the other gets 409
  `setup.already_claimed`; of two confirms at once one enables 2FA and writes the recovery codes,
  and the other gets 409 and writes none
  (`test_setup_is_claimed_once_on_every_database.py`, on SQLite and on PostgreSQL, the latter case
  marked `postgres` and run where the test run is given a PostgreSQL database's URL, skipped
  cleanly without one; its control cases run the same race without the lock and see it lost).
  A braked address (the per-IP rate, or its share of wrong passwords) is refused with 429 before
  it takes the lock, so it cannot queue the owner behind it. (A unique index would be a
  contraction under `scripts/check_migration_expand_only.py` and pin a rollback floor; the key
  needs no migration.) `POST /login`
  → challenge, `POST /login/totp` → session cookie, `GET /me`, `POST /logout`,
  `POST /logout-all`, `POST /change-password`. **WebAuthn passkeys** — enrollment + re-auth
  ("app-lock") are session-gated (`POST /webauthn/register/options|verify`, the options behind
  the password and the current code too, #1353;
  `POST /webauthn/authenticate/options|verify`); **passwordless login** is two OPEN,
  rate-limited routes: `POST /webauthn/login/options` (discoverable-credential challenge, empty
  allowCredentials) and `POST /webauthn/login/verify` (verifies the assertion with user
  verification REQUIRED — a UV passkey is a full two-factor login — then issues a session via
  `create_session`). New credentials register with `resident_key=REQUIRED` (discoverable); the
  login challenge reuses `ceremony_type="authentication"` (DB CHECK constraint forbids new
  values; the unique challenge_id + required assertion keep the flows separate). Password+TOTP
  remains an equal fallback. Login/2FA/passkey-login rate-limited per IP (10/60s), and so is the
  passkey unlock's verify, whose every failure writes an audit row (#2146,
  `test_passkey_unlock_is_braked.py`), and setup: `POST /setup/confirm` always, `POST /setup` once an account row exists (#1614); the
  sign-in's second step also has per-account lockout (its password step brakes the address only,
  below). The setup's password checks do not count
  towards it any more (#2625; they did from #1978): they brake the calling address only (its share
  of wrong passwords, then 429), so whoever reaches an unfinished setup cannot lock its owner out
  before they finish (`test_setup_never_locks_its_owner_out.py`). Two things bound guessing spread
  over many addresses in that window (#2628, `test_setup_asks_the_token_and_brakes_the_account.py`):
  where setup asks a token (`SETUP_TOKEN` set, and every cloud installation) it is asked until setup
  is finished, before any password is checked; a spent `full` reset link's own token stands in for
  it for an hour (the one-time reset links below), and after an operator's `reset_2fa` the owner
  needs a `full` link or a fresh setup link from the hosting side; and the setup's wrong passwords
  count on the account from any address, a brake and never a lock (`register_failed_setup_attempt`
  in `auth_service`, under the setup lock, on the existing `failed_attempts`/`locked_until`
  columns): the sign-in's lockout limit of them is free, then each one makes the next setup password
  check wait, 30 seconds doubling up to `LOGIN_LOCKOUT_MINUTES` and never longer, the right password
  too (429 `setup.account_braked` with `Retry-After`, a `login_brake` security event), so the answer
  tells a guesser nothing; a quiet spell of that ceiling starts the count again, and a finished setup
  or a 2FA reset clears it. The wait read back is clamped to the ceiling (a clock set back cannot
  stretch it), and `LOGIN_LOCKOUT_MINUTES` is held to 1..1440 by the settings' validator, so the
  brake always runs. Each step reads the account again under the lock and asks the token, the
  address's brake and the account's brake again; a step refused before it never queues on the lock.
  Where a token is asked only its holder meets the brake, so the owner is held up at most the
  ceiling; where none is (self-hosted without `SETUP_TOKEN`) a guesser can keep the wait running
  with a wrong guess per ceiling, as the sign-in's lock would, and `SETUP_TOKEN` closes that.
  **The sign-in's wrong passwords count per address alone** (#2124; since the security audit of
  13 November 2026, SEC-AUTH-1, never on the account): `POST /login` counts a wrong name and a
  wrong password the same way against the address that sent them, with the same 401 after the same
  one verification, so neither the answer, its time nor a later lock tells whether the name was
  right, and no one who knows or guesses the name can lock its owner out of the password step. An
  address at half the account's limit, rounded up, of wrong passwords, none further than the
  lockout's minutes from the one before, is refused with a 429 before the account is read, until
  the lockout's minutes after its last (`_failed_passwords`); the right password ends its count.
  Before, an address put up to that share on the account itself, so a few addresses with the right
  name locked the account, and the lock, which a wrong name never set, confirmed the name. Guessing
  spread over many addresses meets the installation's bound (`_installation_failures`,
  `_next_turn`): every wrong name and wrong password at sign-in counts once, from any address, but
  one network (an IPv4 /24, an IPv6 /48, `_prefix_shares`) adds at most an address's share in a
  run. Once the count reaches the account's limit, the installation checks at most one password
  per interval, 1 second doubling with the count up to `_INSTALLATION_DELAY_MAX_S` (10), through one
  serialized next-allowed time. An attempt whose turn is at most that far away books it and waits
  for it before anything is read; one whose turn is further away is answered 429 (`login.busy`) at
  once and books nothing. Both happen before the password and the name are looked at, so a right
  and a wrong password, a known and an unknown name, get the same answer at the same time.
  **The trade-off, decided after six reviews of the design:** under a
  distributed attack, password sign-in pauses for everyone, the owner included, and the
  installation never checks more than one password per interval. The owner's way in stays open
  beside it: passkey sign-in and the reset link never take a turn and are never refused by it, and
  the 429's sentence says so; where no passkey is registered it says to ask for a reset link. Every
  429 of the brake writes a `login_global_brake` line (`audit=busy`, or `busy_no_passkey`, so an
  installation without a passkey is visible), and its start one with `audit=engaged`; none carries
  a name. One network holds a bounded share of the turns: at most
  `_SIGN_INS_IN_FLIGHT_PER_PREFIX_MAX` (2) of its password sign-ins are in flight, and one more is
  refused at once, before anything is checked (a `login_global_brake` line, `audit=in_flight`).
  A network that has put its share on the count takes turns on a clock of its own
  (`_network_turns`, one check per `_NETWORK_INTERVAL_S`, 10 seconds), so guesses from inside one
  /24 or /48, which never reach the count's limit alone, are bounded too, and no other network
  waits for it. The maps live in memory and are cleared with the count, at a completed sign-in or
  a quiet spell. **A known browser keeps its own lane:** a completed
  sign-in (password and code, or passkey) sets a signed device token (`_sign_device_token` in `auth.py`,
  HMAC under a key of its own, the `__Host-balance_device` cookie over https, `balance_device`
  over plain http, HttpOnly, `SameSite=Strict`, 90 days). A password sign-in that brings a valid
  one for the account takes no turn and adds nothing to the installation's count, so the owner on
  their usual browser keeps password sign-in through an attack; the lane has its own limit,
  `_DEVICE_LANE_MAX` (5) sign-ins per lockout's minutes per device, past which it takes turns like
  any browser, and the address's brake and
  rate hold there too. A token whose signature, shape, expiry, account or credential stamp is wrong
  counts as no token, so a new password and signing out everywhere end every lane; a reset link,
  which asks the second factor too, sets a token for the new password on its browser, so the owner
  does not loop between the reset and a busy sign-in. Unknown
  browsers use the passkey or a reset link while sign-in is busy. The designs the reviews turned down, in the commits
  of this change: a refusal before the check that every guess renewed, holding back only the wrong
  answers (a timing oracle), an installation-wide cap on sign-ins in flight (a few networks filled
  it), and turns clamped to the cap (no bound left on the rate). A completed sign-in (password and
  code, or a passkey) or a quiet spell of the lockout's minutes starts the count again. The refused
  guessable passwords and the second factor, whose wrong codes, reachable only with the right name
  and password, still lock the account, hold beside it. Passkey sign-in and the second step, a code or
  a recovery code, neither consult nor feed an address's count; Change password counts per
  account only. **The setup wizard's password checks go through the same share** (#2146): after
  `reset_2fa` both steps, `POST /setup` and `POST /setup/confirm`, count a wrong password against
  its address alone (#2625), and refuse an address at its share with the same 429
  (`_count_a_failed_password`, one count with the sign-in's); before,
  one address put the whole limit there and kept the owner out of the wizard. The counts live in
  memory, so a restart clears them.
  `test_failed_passwords_are_counted_per_address.py`, `test_setup_failures_count_per_address.py`.
  **Passkeys are listed and deleted one at a time** (#1084,
  the owner's decision of 20 September 2026 — B, no name column, so nothing migrated):
  `GET /webauthn/credentials` returns the user's rows oldest first as `WebAuthnCredentialRead`
  (id, credential_id, device_type, backed_up, transports, created_at, last_used_at — never the
  public key or the sign count), `DELETE /webauthn/credentials/{id}` removes one (404 for a row
  that is not the user's or is gone, with the route's own detail; behind a step-up since #1759,
  below), and the wipe-all
  `DELETE /webauthn/credentials` stays for *Reset & try again*, behind a step-up since #1583
  (below). Settings → App lock lists them in
  the API-keys table form (`app-lock.tsx`, hooks `usePasskeys`/`useDeletePasskey`); the row whose
  `credential_id` this browser's lock state holds reads *this device*, and deleting it calls
  `disableAppLock()` here so no lock is left that nothing can open. The row's second line — the
  prefix's place on an API key — reads *On several devices* (`multi_device` or `backed_up`) or
  *Only on this device* (`single_device`), nothing when the authenticator reported neither; the
  transports stay in the API and are not drawn (her answer of 21 September 2026).
  `test_passkeys_are_listed_and_deleted_one_at_a_time.py`. **Devices and sessions** (#1087, her
  answer of 20 September 2026): `GET /sessions` lists the user's LIVE sessions newest first as
  `AuthSessionRead` (id, `device` from `session_device.describe_user_agent` — browser family and
  platform, never a model — the raw user agent, ip, created, last seen, `current`; never the
  token hash or the CSRF token; revoked and expired rows are left out because a device that is
  already out has nothing to sign out of), `DELETE /sessions/{id}` revokes one (404 with the
  route's own detail for a row that is not the user's, gone, or already revoked; revoking the
  current session also clears its cookie and answers with `Clear-Site-Data` like a logout, #1778,
  where signing another device out clears nothing here), and `POST /logout-all` stays, behind
  a step-up since #1759 (below). Settings → Devices and sessions (`sections/sessions.tsx`, the twenty-first topic, group
  security, demo-locked; hooks `useSessions`/`useRevokeSession`) draws A ROW PER DEVICE, her
  build letter of 21 September 2026: `session-rows.ts` joins the sign-ins that share a device
  name and a network (the address without its last part) into one row with a count, gathers every
  nameless sign-in into one "Unknown browser" row, keeps one clock per row (last seen, her F7
  ladder) and puts this device first — on the tint, with the pill, "since <date>" instead of a
  count and no sign-out button (the account menu has Sign out). **This device's row is this
  session alone (#1961), our deviation from her rule:** every private address is one "local
  network", so a second Mac with Safari at home was folded into this row and lost its Sign out;
  the other sign-ins still group by her rule (`session-rows.test.ts`). The place stands under the name
  (local network for a private or loopback address, unknown network otherwise — no lookup on the
  box), never the address itself; *Sign out* is a word on the row, behind a dialog that names the
  device, and revokes every sign-in on the row; the count stands under the title as a micro; hair
  lines, no filled head, no zebra; the help entrance is the foot's inline link (one panel, one
  foot); there is no empty state because this device is always there. *Sign out everywhere* is
  its action button, ink not red (her A6), behind a dialog that says "this device too" and the
  step-up panel (#1759), then the auth context's `logout()` — only after the server's 204: any
  other failure (the brake's 429, a 5xx, no network) keeps the panel open with a sentence that
  nothing was signed out, and this device stays signed in (#2016), on the desktop and the phone
  alike (`sessions.test.tsx`, `mobile-settings-security.test.tsx`). After the 204 the screen also
  switches this browser's app lock off (`disableAppLock()`, #2103), as deleting every passkey does:
  the passkey it unlocked with went with the others, and the lock left on asked for it at the next
  start.
  **After a second factor changes**
  (#2028, ASVS V7.4.3, the owner's decision of 4 October 2026) the screen that changed it offers
  to sign the other devices out under its note, never does it by itself: the new-authenticator
  panel's done step, App lock after a passkey is added or deleted on both shells (*Reset & try
  again* included) and the dashboard's passkey invitation
  (`components/auth/sign-out-other-devices.tsx`). **The act is *Sign out other devices*, never
  *Sign out everywhere* (#2123, the owner's decision and the designer's words of 5 October
  2026):** until then the offer ran `POST /logout-all`, which also signed this device out and took
  every passkey (the one just added too) and every API key, so taking it undid what the reader had
  just done. It is `POST /auth/logout-others`: `auth_service.revoke_all_sessions` with this
  session as its exception, nothing else — the passkeys, the API keys, the password and this
  session's cookie stay — demo-refused like `/logout-all` (`_refuse_in_demo`), and one
  `sign_out_others` security line. It asks no step-up and no dialog: it changes no way in, and a
  session could already sign each other device out by its id without one. The sentence says this
  device, the passkeys and the API keys stay; the button is one click, and after the 204 the
  sentence becomes "Other devices are signed out." (`useSignOutOtherDevices`, which also refreshes
  the devices list) and the button goes. The app lock stays as it is. Any failure ends nothing:
  the button stays, and a line under it says nothing was signed out. *Sign out everywhere* stays
  only in Devices and sessions. `test_signing_out_the_other_devices.py`,
  `totp-reenroll-panel.test.tsx`, `app-lock-passkeys.test.tsx`, `sign-out-other-devices.test.tsx`,
  `app-lock-delete-all.test.tsx`, `mobile-settings-security.test.tsx`,
  `app-lock-invitation.test.tsx`. A passkey added switches this browser's lock on and deleting its
  own switches it off, and `AppLockGate` answered the switch with a different tree, which remounted
  both shells and lost the note and the offer; it now draws one tree in both states (its wrappers
  are `contents` while the lock is off), `app-lock-gate-keeps-the-offer.test.tsx`. The
  header's account group carries a route to the topic beside Recovery codes — her ruling: the
  button lives in the account menu only until a devices list exists, then moves to its panel
  and the menu keeps a route.
  `test_devices_and_sessions.py`, `sessions.test.tsx`. **In the demo subprocess** (#1572) every
  visitor is the one demo user, so the list is the caller's own session, and signing out
  everywhere, signing a session out by its id, a password change and both setup steps answer 403;
  the details are under Demo mode in `backend-architecture.md`, the tests in
  `test_the_demo_keeps_the_account_to_itself.py`.
- **Enforcement**: `enforce_auth` dependency on `app.include_router(api_router, …)`.
  **Measured, not assumed** (#1040): `tests/test_auth_coverage_walk.py` walks every route the
  app serves — FastAPI's lazily resolved include contexts included, which is where the include's
  dependency lands — and asserts that every `/api/v1` route carries `enforce_auth`, that the
  app-level API routes (Scalar and its script) carry it themselves, and that what stays outside
  is exactly a closed list with a reason each (`/health`, `/metrics` behind the bearer
  middleware, `/api/version` with the build's commit and date or `"unknown"` and nothing else,
  #3037; the framework's docs outside production). A new route without the gate is named.
  `tests/test_route_dependencies_unchanged.py` (#2973) holds every served route's whole dependency
  tree (the gate, `require_user`, the API token, each security scope) to the written list
  `tests/fixtures/route_dependencies.json`, as a set of callables per route, so work on when routes
  are built or included cannot change which dependencies one runs; a deliberate change rewrites the
  list and shows in its diff. It reads dependencies only: the middlewares (the body gate, the bearer
  on `/metrics`), mounts, overrides and a dependency's own arguments are not in it.
  **Open while setup is not complete** — but only the bootstrap routes in PRODUCTION: when
  `ENVIRONMENT=production` and setup is incomplete, non-bootstrap routes require the machine
  `API_TOKEN` (a fresh internet-facing install must not expose every endpoint pre-setup).
  Dev/test stay fully open (the suite never creates a user → stays green).
  After setup, every non-open route requires a valid session cookie (`__Host-balance_session`
  over https, `balance_session` over plain http, SEC-AUTH-3 above; HttpOnly and SameSite=Strict; `Secure` only when `SESSION_COOKIE_SECURE` is on, the default,
  AND the request came over https — its own scheme, or `X-Forwarded-Proto` from a trusted proxy
  — so a plain-http LAN install signs in whatever `ENVIRONMENT` says;
  `deps.py::set_session_cookie`), the machine `API_TOKEN` (escape hatch,
  e.g. `/metrics`), **or a named scoped API key**. Unsafe methods on cookie auth require a valid
  `X-CSRF-Token`; the gate's own check is tested on a gated route, because `/auth/logout` runs a
  copy of it (#2013, `test_auth_flow.py::test_csrf_required_for_unsafe_methods`).
  Open paths (the `_OPEN_AUTH_PREFIXES` allowlist in `api/deps.py`): `/auth/status`, `/auth/setup*`,
  `/auth/login*`, `/auth/webauthn/login*`, `/auth/password-reset*` (a one-time reset link's token
  in the body is the credential, below), `/auth/demo-login` (403s unless demo mode is on, still
  verifies the password), `/auth/logout` (#1778: a live session is ended only with its CSRF token,
  which the route checks itself; a cookie whose session already ended is deleted),
  `/sync/callback`, `/waitlist` (public signup — validated email only),
  `/founding` (the landing's anonymous price survey — 404 unless `FOUNDING_SURVEY` and
  `LANDING_PAGE` are both on; the founding checkout and its webhook were removed, #2604).
  `tests/test_auth_coverage_walk.py` pins that tuple literally and the /api/v1 routes it opens —
  sixteen, a reason each (#1379): a route added under an open prefix is served with no session,
  and that is a red test to answer, not a side effect of where it was declared.
- **A session's figures leave the browser with it** (#1379, #1763). The frontend keeps two copies
  of what it fetched — the query cache, persisted to `localStorage` as `balance-rq-cache`, and the
  service worker's `balance-api-*` Cache Storage — and `lib/auth/sign-out-purge.ts` empties both:
  on a sign-out, on a 401 that ends a signed-in session, and at the start of a load whose first
  session check answers signed out (a session that expired or was revoked while the app was
  closed), before the gate leaves its loading screen: a start that holds such answers waits on that
  check, though a start that holds none shows the sign-in form before it (#2822).
  `POST /auth/logout` and `POST /auth/logout-all` — and `DELETE /auth/sessions/{id}` on this
  device's own session — also answer with `Clear-Site-Data: "cache", "storage"` (#1778: the
  logout also when the cookie it
  carries names a session that was revoked or expired, which the gate used to answer 401; a
  request with no session cookie is asked to clear nothing), which a browser honours in a secure
  context (HTTPS or `localhost`): it drops the origin's HTTP cache and all of its storage — every
  `localStorage` key, the reader-preference mirror (the server restores it at the next sign-in) and
  the app-lock keys included, Cache Storage, and the worker's registration with its push
  subscription. Over plain HTTP the header is ignored and the purge is what empties the two copies.
  Details under PWA in `dashboard-and-features.md`. **A sign-out the server did not confirm says
  so** (#2016): when `POST /auth/logout` fails (a 429, a 5xx, no network — an already ended
  session answers 204), `logout()` still empties both copies but does not re-read the status,
  which would find the live session and put the app back; it also cancels a refresh's pending
  retry first (`clearInitRetryTimer`, #2166), which fired after the sign-out and did exactly that
  (`context-refresh-keeps-the-token.test.tsx`), and the sign-in screen says the session
  may stay valid until it expires; `logout({ endedOnServer: true })`, after a sign-out everywhere
  the server answered, says nothing. Either way `logout()` ends this tab's app-lock unlock
  (`setAppLockSessionUnlocked(false)`, #2103): after an unconfirmed sign-out the session is still
  valid, and a reload opened the app past the lock. `test_auth_flow.py`,
  `test_signing_out_clears_the_browser.py`, `providers.test.tsx`, `context.test.tsx`,
  `login-form-sign-out-unconfirmed.test.tsx`, `e2e/signed-out-start.spec.ts`.
- **Named API keys** — a third credential class, deliberately separate from the machine
  `API_TOKEN` (two-role note in `api/deps.py`): `api_keys` DB rows — multi-key, scoped, revocable,
  auditable — sent as `X-API-Key` or as a Bearer token that is not the machine token.
  `enforce_auth` order: open paths → machine `API_TOKEN` → named API key → session cookie.
  `_enforce_api_key_scope` enforces per request, by the template of the route the request reaches
  and never by the path's text, which a path parameter spells (#2018: a sync key wrote through
  `PUT /dashboard/recurring/overrides/sync/trigger`). `_route_template` matches the request
  against the app's routes itself, so the body gate, which asks before routing, gets the same
  answer as the route; `scope["route"].path` will not do, since FastAPI keeps an included router
  whole and that path is only the router's own part (`/connect`). `GET /sync/connect` needs
  `write`: starting a bank link issues the state the open callback writes a bank session with.
  Other safe methods need `read`, `POST /sync/trigger` needs `sync`, `POST /simplefin/connect` and
  `DELETE /simplefin` need `admin` (#1993: a write key could swap the bank feed or cut it), all
  other writes need `write`. An `expires_at` with an offset is converted to UTC before it is
  stored, because the column is naive UTC and is compared as such (#2018).
  `test_api_key_scope_follows_the_route.py`.
  **On a production install the `admin` scope grants SimpleFIN's connect and disconnect, and
  nothing else (#1731, #1993).** The code still accepts it (the scope set in `schemas/api_key.py`,
  offered in Settings → API keys) and `_enforce_api_key_scope` still asks it for a write under
  `/system/*` or `/apikeys`, but both routers also sit behind `require_api_token`, which admits
  only a session or the machine token once `API_TOKEN` is set, and production refuses to start
  without one. So a named key gets 401 there, reads included, whatever its scopes; only a
  development instance with no `API_TOKEN` lets `admin` through. SimpleFIN's two routes are not
  behind that dependency, so an `admin` key reaches them and a `write` key does not. The user docs
  name `admin` for that alone (the glossary's *Permissions*). Taking the scope out of the code
  touches `api/deps.py` and the key schema, and is the owner's call.
  API-key calls skip CSRF (no cookie involved). Create/list/delete at `/apikeys`
  (`endpoints/api_keys.py`, behind `require_api_token`; there is no update endpoint); the
  plaintext key is returned exactly once at creation, only the prefix afterwards.
  **Keys go with the sessions, and a new one is made in a signed-in session behind a step-up**
  (#1584, the owner's decision of 26 September 2026 — a key signs in without the password or a
  code, as a passkey does). `POST /logout-all`, `POST /change-password` and `scripts/reset_2fa.py`
  switch every key off (`api_key_service.revoke_all_api_keys`: `is_active` false, the row kept, so
  the list draws it *Revoked* and a script still sending it can be traced; its unique name stays
  taken until it is deleted). `POST /apikeys` refuses the machine `API_TOKEN`, before setup and
  after, because it cannot answer a step-up. Once setup is complete it refuses every caller that
  is not a signed-in session, a named key included, and wants `current_password` + `totp_code` in
  `ApiKeyCreate`: the passkey's step-up, braked by the login's per-IP limit, the code single-use
  (`_step_code_ok`). A refusal answers **403**, not the passkey's 401: `/apikeys` goes through the
  frontend's `post()`, which reads a 401 as an ended session and shows the sign-in screen. Before
  setup there is no account to ask, so development and the demo still make a key without one. The
  login audit records `api_key_created`, `api_key_create_refused` (a refused step-up) and
  `api_key_deleted`. The screen is `ApiKeyStepUpPanel`, in the passkey panel's shape; the session
  check's own 403 for a missing or stale CSRF token is no refusal there and reads as a failure
  (#2146, `step-up-panel-csrf.test.tsx`).
  `test_api_keys_go_with_the_sessions.py`, `api-key-step-up-panel.test.tsx`.
- **TOTP is single-use**: `security.verify_totp_step` returns the matched 30s time-step;
  `login/totp` and every step-up (`_step_code_ok`) accept a code only if its step is newer than
  `auth_users.last_totp_step` (persisted), so a code can't be replayed within its validity window.
  The check and the write are one conditional UPDATE (`auth_service.spend_totp_step`, #1379),
  which succeeds only when it moved the mark: a check on the row the request had loaded, then an
  assignment, let two requests carrying the same code both through. The new authenticator's
  confirm moves the mark through it as well, forward only and without refusing, and so does the
  setup confirm (`auth_service.confirm_totp_enrollment`, #1379): the code that finished the setup is
  not accepted again by a sign-in or a step-up inside its window. The test helpers confirm a setup
  with the previous step's code (`tests/test_auth_flow._confirm_setup`), so the current code stays
  free for the test's own sign-in or step-up.
  `test_two_requests_cannot_spend_one_code.py`, `test_the_setup_code_is_spent.py`.
- **The other one-time credentials are spent in one step too (#1766, #1721).** A recovery code is
  spent by `UPDATE … WHERE id = ? AND used_at IS NULL` (`auth_service.consume_recovery_code`) and a
  passkey challenge by `DELETE … WHERE id = ?` (`webauthn_service._consume_challenge`); a request
  goes on only when its statement matched the row (`rowcount == 1`), so of two requests carrying
  the same code or challenge the database lets exactly one through. The login challenge between
  the password and the second factor is checked and taken in the same step (`_claim_challenge`,
  no await in between): a second request carrying it is refused while the first is at work, a
  refused code hands it back to be counted (`_record_challenge_failure`), a sign-in keeps it spent.
  Each challenge carries a random nonce (#1778), so two password steps inside one second receive
  two challenges, each good for one sign-in, and a token of another shape under the same key is
  not one (`test_a_sign_in_challenge_is_one_attempt.py`). `test_one_time_credentials_are_spent_once.py`
  runs these on a database file in WAL mode with the production engine's pragmas, a connection per
  request.
- **The session token changes at every sign-in and every re-confirmation (#1767).** `login/totp`,
  `webauthn/login/verify` and `setup/confirm` revoke the session the request's cookie names, if
  any (`auth_service.revoke_presented_session`), before they issue a new one. A passed step-up
  (recovery codes, a new authenticator's begin, a passkey's registration options, deleting one or
  every passkey, a new API key, a new password since #2014) and a passed passkey unlock (`webauthn/authenticate/verify`) issue
  a new session token and revoke the one the request ran in (`_reissue_session` →
  `auth_service.reissue_session`); the response sets the new cookie. The new session carries the
  old one's CSRF token, so an open screen keeps sending a token the server accepts; it gets fresh
  absolute and idle windows, since the re-confirmation asked the full factors. A refused step-up
  leaves the session as it was. A request the browser sent with the old cookie and that the
  server reads after the revocation answers 401. `test_session_rotates_on_auth_events.py`.
  The two backup downloads and the restore kept the token until #2102. They issue the new one
  once the act is done (`system._renewed_session_cookie`, committed before the cookie is set):
  an error answer carries no cookie, so a token replaced before it would sign the reader out for
  a backup that never came. The downloads copy the cookie onto the file they return; the restore
  writes the new session into the restored database, beside the ones it carried over, and a
  failure there is logged and leaves the old token, since the restore itself is done.
  `test_a_backup_download_asks_the_step_up.py`, `test_a_restore_keeps_signed_out_devices_out.py`.
  **A session that ended while its request ran is not renewed (#2142).** The renewal comes after
  the snapshot, the encryption or the upload, so "sign out everywhere" on another device in that
  window was undone for this one: it got a fresh, valid session. `reissue_session` now revokes the
  old session in one conditional UPDATE that matches it only while it is live (not revoked, inside
  both windows), `spend_totp_step`'s shape, so a revocation another connection committed after the
  request loaded the row still counts. When nothing matched it writes nothing and returns None, and
  `_reissue_session` answers 401. A backup download then answers 401 with no file and no cookie,
  and its snapshot is removed; a restore that is done still answers 202, without a new cookie, and
  the session stays signed out in the restored database. On the step-up routes the 401 rolls the
  act back with the request, since each commits after the renewal. A new API key does too since
  #2166: `create_api_key` only flushes, and the route commits the key, its `api_key_created` row
  and the renewal at once; it used to commit the key first, which then stayed active in the list
  with no audit row. Two step-ups at once in one session (two tabs) meet the same 401: the second
  ran in the session the first one ended, while the browser already holds the first one's valid
  cookie. So `StepUpPanel` reads `/auth/status` before it treats that 401 as an ended session;
  while the status says signed in, the panel stays open, clears the code and says
  `auth.stepUpSessionRenewed`, and only a signed-out status (or none) sends the app to the sign-in
  screen (#2166, `step-up-panel.test.tsx`). That holds where the act is an auth route
  (`authRequest` leaves a 401 to its caller); a route the app's own request layer calls signs out
  on any 401 before the panel sees it, and the recovery codes', the new authenticator's, the new
  password's and the API key's own forms do not ask yet. `test_a_session_signed_out_meanwhile_is_not_renewed.py`,
  `test_a_key_made_as_the_session_ends_is_not_kept.py`.
- **Tests**: never create a user in existing endpoint tests → API stays open.
  `tests/conftest.py::_reset_database` clears auth + WebAuthn auth tables between tests.
  The in-memory login rate limiter (`auth_endpoints._login_history`) must be reset
  per test (see `test_auth_flow.py`); the `client` fixture does it since #1614, because
  `POST /setup/confirm` spends from it and every test client is the same address.

### The first screen's one read (#2696)

`GET /api/v1/first-screen?part=<path?query>…` answers the dashboard's first-screen reads in one
request (`backend/app/api/v1/endpoints/first_screen.py`). It takes `require_user` on top of the `/api/v1` gate:
a browser session (the machine token is refused 401, and so is an API key, which carries none). A part may name only
a path on the module's list of first-screen paths, compared as an exact string (no prefix, no normalisation: `..`, a
double or trailing slash, another case or an escape is a 400 and never dispatched), at most 32 parts
of at most 512 characters, ASCII. Each part is dispatched as a GET through the whole application —
middleware, the session gate, its router's own gate (`require_api_token` on `/system` and `/region`),
the route's own refusals — with the bundle's own headers, client address and request id and a fresh
`request.state`, so it is refused and answered exactly as the same read on its own would be; a part
that is not a 200 with JSON is reported by its status alone, and one that raises is that part's 500.
The bundle can therefore reach nothing the same session could not already GET (a part slides the session as any read does).
`backend/tests/test_first_screen_bundle.py` holds the list, the 401s, the refused parts, a part's own
gate and a failing part.

### Public waitlist & founding data & GDPR

The public waitlist (`/api/v1/waitlist`, open-auth) is minimal and read-back-safe by design.
Since #2080 (the owner's decisions of 5 October 2026) a signup is a double opt-in, every mail can be
left in one click, the owner reads the list behind the login, and the rows go on fixed terms. The code is
`services/waitlist.py`, `services/waitlist_key.py` and the two endpoint modules `waitlist.py`
(public) and `waitlist_admin.py` (the owner's). meetbalance.app does not use it: GitHub Pages serves
that site, and its form opens the reader's own mail program instead (28 December 2026).

- **Only where the landing is on (#2019):** with `LANDING_PAGE` off, every waitlist route, the
  owner's included, answers 404 and nothing is stored (`test_waitlist.py`).
- **Stored:** `email` (normalized, unique), `locale` (en, nl or de), `confirmed_at` (the consent:
  set only by the reader's own click), `confirmation_sent_at` and `launch_mailed_at`, plus
  `created_at` — no IP, no user-agent. `source` is neither written nor read since #2080; the column
  goes a release later, because a drop in the same update would refuse every existing database
  (#1933).
- **Double opt-in.** `POST /signups` stores a pending row and sends one confirmation mail; the row is
  on no list and in no export until `confirmed_at` is set. The mail's link opens a page (GET) with
  one button, and only the POST that button sends confirms (the owner's decision of 5 October 2026):
  the page carries no script, so a mail scanner that opens the link, even one that runs script,
  confirms nothing (`test_waitlist_confirm.py`). The page carries its own CSP: `default-src 'none'`,
  its one style block by hash, `form-action 'self'`, and no script source at all. One confirmation
  mail per address a day (the service's resend interval); the answer is the same
  `202 {"status":"ok"}` for a new, a pending and a confirmed address. An address the mail would not
  carry as written is a 422 (the service's address pattern):
  one past ASCII, since the mail goes without SMTPUTF8 and could never arrive, and one with a name,
  a comment, angle brackets, quotes, a group's colon or a domain literal, which `smtplib` sends to
  another mailbox than the one stored — `x<victim@…>` was a new one-mail-a-day budget for the same
  mailbox per spelling (`test_waitlist_security.py`), and the mailer never sends one. Without a mail server (the `SMTP_HOST` setting) a
  signup is refused with 503 and nothing is stored, and a mail that could not be sent is a 502 that
  takes back what it stored: there is no outbox fallback, as the report mailer has, and nothing is
  ever confirmed without the click. The mail server is judged when the mail is sent (#1779). Links point at the public origin
  (`FOUNDING_REDIRECT_BASE`). Known limit: while the mail server is failing, a confirmed address
  (which gets no mail) answers 202 where a new one answers 502.
- **The rows from before #2080** never confirmed: the daily job (`daily_waitlist_terms`) sends each
  one confirmation mail once a mail server is set and the owner has switched the waitlist on with
  `WAITLIST_MAIL_OLD_SIGNUPS` (the owner's answer 2a: when the waitlist is switched on; off by
  default, as a mail server set for the alerts alone mailed them all on the first run, #2145; the
  terms run either way), at most 200 a run, and the seven days below run from the mail. Only a
  mailbox refused for good goes at once — at RCPT, with an address code (5.1.1, 5.1.2, 5.1.3, 5.1.6
  or 5.1.10), or with a bare 550, 551 or 553 whose text says the mailbox is not there ("user
  unknown", "no such user", "does not exist", "not local", "unrouteable address") and names no relay
  and no sender — as does an address the address pattern refuses, which is never sent; a "try
  later" (a 4xx), any other refusal (a relay's, a policy's 5.7.x or bare "access denied" or
  blocklist, the sender's 5.1.7 or 5.1.8, a full mailbox, RFC 5321's own "mailbox unavailable",
  which it gives for a policy too), a refused message or a break leaves the row unstamped for the
  next run (#2143: a relay that would not relay deleted the run's rows; #2165: so did a bare 550
  from a blocklist), and the run goes on with the rows behind it (#2174: fifty such rows at the
  head held every later row back, run after run), except that a run stops after three
  batches in a row the server took no mail from and gave rows back from, a relay refusing every mail,
  rather than open a connection per fifty rows through the whole list (the launch mail since #2225,
  this daily run since #2243, which gives back the rows it claimed and did not reach); a server that does not
  answer leaves the run's remaining rows for the next run too. The launch mail counts only these two as refused. A mail the server took stays
  stamped whatever follows it, an odd answer to QUIT included, so no run mails an address twice.
- **Unsubscribe, in every mail:** a link and the RFC 8058 headers `List-Unsubscribe` and
  `List-Unsubscribe-Post: List-Unsubscribe=One-Click`. Only a POST unsubscribes (the mail program's
  one-click button, or the one button on the page the link opens, which holds no script); a GET
  removes nothing. The row goes and leaves only a fingerprint — an HMAC of the address under the
  waitlist's own key — and the moment, in `waitlist_unsubscribes`. A new signup with that address
  is a pending row and a confirmation mail like any other; only its own click confirms it, and that
  click removes the
  fingerprint (the owner's decision of 5 October 2026). No other path stores a row:
  `services/waitlist.py` is the one writer, and `test_waitlist_confirm.py` holds every other module
  to that.
- **The waitlist's key** (the owner's answer 1a): a random key in the `app_settings` row
  `waitlist.fingerprint_key`, sealed under `SECRET_KEY` (HKDF info `balance-waitlist-fingerprint-v1`).
  It makes the fingerprints and signs the links (`<id>.<hmac>`, the address inside the MAC, one
  prefix per purpose). A `SECRET_KEY` rotation re-seals it and `erase_instance.py` keeps it (both
  below), so neither brings an unsubscribed address back nor breaks a link already mailed. The
  database alone does not say which address a fingerprint is.
- **The owner's screen** is `/waitlist` in the app, reached by its address alone, on the
  installation that runs the landing. Its routes are under `/api/v1/system/waitlist` — behind the
  session or the machine `API_TOKEN`; `require_api_token` turns every named API key away there,
  whatever its scopes, wherever an `API_TOKEN` is set, as production requires
  (`test_waitlist_security.py`) — never under the two prefixes
  the landing forwards; the landing answers every other `/api/` path with a plain 404 (not JSON,
  which the public smoke check reads as the private API exposed). It lists the confirmed addresses
  with their language and consent, searches them, exports a CSV of exactly three columns (email,
  locale, confirmed_at; a value a spreadsheet would run as a formula is written as text,
  `spreadsheet_text.as_text`), erases an address on request (row gone, no fingerprint left), counts
  the unsubscribes per month and looks one address up among them, and sends the launch mail.
  Opening, searching, exporting and erasing each write one activity row (the kind `waitlist`) and
  one line on the `app.security` logger: what, and how many rows, never an address
  (`test_waitlist_admin.py`).
- **The launch mail** is typed by the owner in the screen at launch, subject and text in en, nl and
  de (the owner's answer 3a). It goes to every confirmed address in its language with the unsubscribe
  link and headers; each row is stamped before its mail goes, so a second run or a second click
  mails nobody twice. Any other refusal gives its row back for the next run, and a mailbox refused
  for good (the two cases above) keeps its stamp; either way the run goes on with the rows behind it
  (#2145: one dead address at the head of the list held every later batch back; #2174: so did fifty
  rows given back). A mailbox refused for good is never tried again, and as it has no other stamp
  the screen counts it with the mailed: "Mailed or refused for good" (#2174: the line said
  "Reached", so a dead mailbox read as one the mail reached). The result counts the rows given back
  apart, `deferred` ("not accepted now" on the screen, #2174): they were counted nowhere, so a relay
  that refused every mail read "refused 0", as a run with nothing wrong.
- **The terms** (point 15), applied by the daily job: a pending row seven days after its mail; a
  confirmed row 24 months after its click; every row 30 days after the launch mail; a fingerprint
  24 months after its unsubscribe, or with the rows 30 days after the launch. A pending row no mail
  ever reached goes 24 months after it came. After that a row lives on in the nightly copies for a
  week, in the copies before an update for five updates, and 30 days off-site. The launch mail's
  date is the `app_settings` row `waitlist.launch_mailed_at`, and `erase_instance.py` keeps it with
  the key and the rows, so an erasure does not stop their 30 days (#2145).
- **Limits:** 5 signups a minute per client (an IPv6 /64 is one client), 200 an hour from all
  clients together, 10 confirmations and 10 unsubscribe pages a minute per client, and 10
  unsubscribe requests that remove no row: each is counted before it runs and given back once it has
  removed its row, so the one-click unsubscribes a mail provider's servers send for many readers
  behind one client are refused only beyond ten in flight at once or after ten that removed nothing
  (#2145: after a launch mail the eleventh in a minute was a 429 and lost) — in memory, so a restart
  clears them; the one-mail-a-day rule is in the database. A honeypot (`company`, #129 step 1) is
  discarded with the clean answer, after the limits and after the 503, so a trapped request answers
  as a clean one does and sends no mail (`test_waitlist_honeypot.py`). Emails are redacted from logs
  (the redaction filter); the email column is plaintext at rest (encryption decided against — see
  `deferred-issues.md`).

- **Founding survey** (`/api/v1/founding`, open-auth; `POST /founding/survey` answers 404 unless
  `FOUNDING_SURVEY`, off by default because its one form went with the checkout, and `LANDING_PAGE`
  are both on) stores an **anonymous** willingness-to-pay row
  (`amount` + `locale` + `created_at`, no PII, rate-limited) in `founding_surveys` — nothing to
  erase per person, and no read-back endpoint. The founding sponsorship checkout on Mollie, its
  status read and its webhook were removed (#2604): Balance Cloud bills through its own route, and
  no payment provider is called from this repository.

### Passkeys, step-ups and the password (#1353)

- "Sign out everywhere" and a new password also remove every passkey (owner's decision of 23
  September 2026 — a passkey signs in on its own); the screens say so.
- Change-password and the step-up endpoints (recovery codes, a new authenticator) share the
  login's per-IP rate limit; a wrong current password is audited. A step-up code works once
  (`_step_code_ok`, the login's `last_totp_step` rule) — the new authenticator's begin too since
  #1379; it checked its code with `verify_totp` until then. Its confirm records the step of the code
  that confirmed it instead of clearing the mark: a step counts time, not a secret, so the clear let
  that same code sign in again inside its window.
- The login audit records `passkey_added`, `passkey_deleted`, `passkeys_deleted_all` (#1583),
  `logout_all`, `login_passkey` and `login_recovery`, a second step passed with a recovery code
  (#2103; it was written as a plain `login`, as a code is). The activity log reads both ways in as
  a sign-in and its search finds the event's name. A new authenticator begun with a recovery code
  in place of the current code writes `totp_reenroll_recovery` where the code writes
  `totp_reenroll_begun` (#2146); the log reads both as the begin. Its detail column names the way
  in wherever the screen has a word for it (`logs.tsx`, its table of method words): what a refused
  attempt tried, and a passkey or a spent recovery code on a sign-in or a begin; a sign-in with
  password and code names none. `test_a_spent_recovery_code_is_named_in_the_log.py`,
  `activity-log-names-the-way-in.test.tsx`.
- Registering a passkey is a step-up too (owner's decision of 24 September 2026):
  `POST /webauthn/register/options` takes `WebAuthnRegisterOptionsRequest` (`current_password` +
  `totp_code`), braked and single-use like the others, and a refusal is audited as
  `passkey_add_refused`. The screen is the recovery codes' panel (`PasskeyStepUpPanel`), opened
  by all three places that add one; the client asks for the options once and runs one ceremony on
  them — since #1583 there is no retry (next item).
- **A failed registration deletes nothing; every passkey goes only behind a step-up (#1583).** The
  client wiped every passkey of the account through `DELETE /webauthn/credentials` and tried once
  more whenever a registration failed — on `InvalidStateError`, which any device already holding
  one of the account's passkeys answers (the lock switched off and on again, a synced passkey), and
  on any 400 from the verify, which no wipe repairs — and that route needed only a session and
  wrote no audit row. Now `registerAppLockPasskey` runs one ceremony and hands the error back as it
  came; `isPasskeyAlreadyOnDevice` (read by shape, as #1145 reads a dismissal) gives that case a
  sentence of its own in all three places that add a passkey. The route takes
  `WebAuthnResetCredentialsRequest` (`current_password` + `totp_code`), braked and single-use like
  the other step-ups, and writes `passkeys_deleted_all` or `passkeys_delete_all_refused`. Its one
  caller is *Reset & try again* in Settings → App lock, shown after a failed enable: it opens
  `PasskeyStepUpPanel` with `purpose="delete-all"`, which says what goes before anything does, and
  then opens the add panel, which wants the next code. One passkey is still deleted by its id.
  `test_deleting_every_passkey_asks_first.py`, `app-lock-register.test.ts`,
  `app-lock-delete-all.test.tsx`.
- Named API keys go the same way (#1584, the owner's decision of 26 September 2026): sign out
  everywhere, a new password and the 2FA reset switch every key off, and a key is made only in a
  signed-in session, behind the same step-up, refused with 403. The details are under *Named API
  keys* above.
- **Three more acts are behind the step-up (#1759):** `DELETE /webauthn/credentials/{id}` and
  `POST /logout-all` take `StepUpRequest` (`current_password` + `totp_code`) and refuse with 401,
  audited as `passkey_delete_refused` / `logout_all_refused`; `POST /system/restore` takes the two
  as form fields beside the file and refuses with 403 (the frontend's `api.system.restore` goes
  through `handleStatus`, which reads a 401 as an ended session), audited as `restore_refused`.
  One helper, `auth._require_step_up`: braked by the login's per-IP limit, the code single-use
  (`_step_code_ok`). The restore asks before anything else is looked at, once an account exists
  (the password alone while it has no authenticator yet, #1959) — before it there is no account
  to ask, as for a new API key; whatever authenticated the request (session, machine
  `API_TOKEN`, a named key with `admin`), the factors are the account's. The screens keep their
  confirmation (dialog on a large screen, in place on a phone) and its button opens `StepUpPanel`
  (`components/auth/step-up-panel.tsx`) — whose `onFailed` takes any failure but a refusal, and keeps
  the panel open when it returns a sentence (#2016); on the 403 routes the session check's own 403
  for a missing or stale CSRF token is no refusal either and goes there (#2146,
  `step-up-panel-csrf.test.tsx`); an auth route's 401 for an ended session
  (`require_user`'s "Authentication required.") is no refusal and sends the app to the sign-in
  screen (`api.signedOutOnEndedSession`, #2114, `step-up-panel.test.tsx`; the account menu's own
  panels, Change password, Recovery codes and a new authenticator's begin and confirm, ask it first
  too, #2146, `account-panels-on-an-ended-session.test.tsx`) — the panel `PasskeyStepUpPanel` now renders: Settings →
  Devices and sessions and the phone's list, Settings → App lock and the phone's passkey list,
  Settings → System's restore, and since #1959 its backup download and the phone's.
  `test_step_up_covers_sensitive_acts.py`, `sessions.test.tsx`, `app-lock-passkeys.test.tsx`,
  `mobile-settings-security.test.tsx`, `system-restore-step-up.test.tsx`.
- **A new password is behind the step-up too, and its refusals count toward the lock (#2014).**
  `POST /change-password` asked for the password alone, kept this session's token and counted a
  wrong password only on the per-IP brake. `ChangePasswordRequest` now carries `totp_code` beside
  `current_password` and `new_password`, and the route goes through `_require_step_up` with
  `counts_toward_lock`: a refusal (wrong password or wrong code) is audited as an unsuccessful
  `change_password` and counts on the login's counter (`register_failed_attempt`), and a locked
  account answers 423 before the password or the code is checked. Only this route counts; the other step-ups
  refuse without touching the lock. A pass clears the count, as a finished sign-in does
  (`reset_failed_attempts`, and the addresses' shares of the run, #2114): the typos before it
  locked the next sign-in sooner. It revokes every other session, every passkey and every
  API key and gives this session a new token (`_reissue_session`). The session is read by
  `require_user` before anything is written, and the new password, the revocations, the new token
  and the audit row are one commit (#1961): the route wrote the password first and then read the
  session, whose touch commits, so a revocation that failed after it left the password changed.
  The panel (`change-password-panel.tsx`) asks for the code under the current password and clears
  it on a refusal; after the 204 it switches this browser's app lock off (`disableAppLock()`,
  #2146), as *Sign out everywhere* does, since the passkey the lock asks for went with the others.
  `test_changing_the_password_asks_both_factors.py`, `change-password-panel.test.tsx`,
  `change-password-drops-the-app-lock.test.tsx`.
- **A new password that is common, leaked or the obvious one is refused (#2027, ASVS V6.1.2,
  V6.2.4, V6.2.11, V6.2.12; the owner's decision of 4 October 2026).** Setting up and changing the
  password checked the length alone. `app/core/password_policy.py` (`refusal`) now refuses, with a
  422 whose `detail` is `{code, message}` (the module and its list are STOP paths since #1943):
  - `password.common`: the password, lower-cased and without the spaces around it (#2103: a space
    before or after passed the list), is on the shipped list
    `backend/app/data/common_passwords.txt.gz` — the 46,146 passwords of 12 characters or more
    among SecLists' one million most common, lower-cased, so the list holds the most common
    passwords the length rule lets through (V6.2.4). Its source commit, sha256 and MIT licence are
    in `NOTICE-common-passwords.md` beside it, its attribution in `THIRD-PARTY-NOTICES.md`.
  - `password.guessable`: the password's letters alone (lower-cased; digits, punctuation and spaces
    dropped) are the username's letters or a context word. The context words (V6.1.2, V6.2.11) are
    the account's username and "balance"; "Balance2026!" is refused, "balancebalance" is not. Its
    letters and digits (punctuation and spaces dropped) are compared with the username's too, so a
    name without letters, a phone number say, is refused as itself: "+31612345678" and
    "31-6-1234-5678" for the name "+31612345678".
  - `password.short` (#2142), when neither of those refuses it: the password without the spaces
    around it is shorter than the 12-character floor. The floor counts those spaces, and the list
    holds no core that short, so " password12 " and "  qwerty1234" passed both.
  It is read from disk once and kept in memory (about 6 MB); nothing is asked outside the box. It
  judges only a NEW password: `POST /setup` for a new account (not the branch that asks an existing
  account's password after a 2FA reset, which refuses only a new username that the kept password
  spells, `spells_username`, with a 422 of its own, `username.spelled_by_password`, once the
  password checks out, and only when the kept password did not spell the account's own name
  already: an account set up before the rule can hold such a pair, the login takes it, and refusing
  it there would only lock the owner out, #2103; until #2146 that refusal was `password.guessable`,
  whose "choose another one" sent the reader into wrong passwords that count toward the lock, where
  another name is the remedy), and `POST /change-password` before the step-up, so a
  refusal spends no code, counts toward no lock and writes no audit row. A password set before
  keeps signing in and is accepted as the current one. The setup form and the change-password panel
  read the code (`auth.passwordCommon`, `auth.passwordGuessable`, `auth.passwordShortWithoutSpaces`,
  and on the setup form `auth.usernameSpelledByPassword`,
  `setup-form-a-name-the-password-spells.test.tsx`). The panel's meter measures the length the
  same way, without the spaces around the password (#2166): it ticked *At least 12 characters*
  for "  password12  " and sent a password the server then refused. The host's
  `reset_2fa --new-password` judges it by the same rule and the same bounds, 12 to 256 characters,
  before it writes anything (#2103): it took any password of 12 characters or more, the list's, the
  username's and one too long for any sign-in form. `test_a_guessable_password_is_refused.py`,
  `test_reset_2fa.py`.
- **A change voids what was handed out before it, and an unknown name tells nothing (#2015).**
  Three edges of the sign-in, no column and no migration:
  - *The login challenge* carries a keyed stamp of the password hash (`security.credential_stamp`,
    an HMAC under the app's secret key, so the token the browser holds says nothing about the
    hash), and `login/totp` refuses one whose stamp is not the hash's now. A new password replaces
    the hash; `POST /logout-all` sets the same password again under a new salt, so it moves too. A
    challenge issued before either opened a session for its 300 seconds with a right code; now it
    opens nothing, and a password step after the change issues one that does. A rehash at sign-in
    happens before the challenge is signed, so it does not spoil its own challenge.
  - *The new authenticator's token* carries the stamp of the CSRF token of the session that began
    it, and the stamp of the stored secret it replaces. The confirm takes it only in a session with
    that CSRF token and only while the stored secret is still that one, so an abandoned token can no
    longer be confirmed after a newer one (which stopped the app confirmed last), from another
    device, or a second time. The CSRF token and not the session's row: a re-confirmation's new
    session token keeps the CSRF token (#1767), so a passkey unlock between the begin and the
    confirm — the app lock after five minutes away, or a new tab, which starts locked — leaves the
    token good for its ten minutes; bound to the row, it was refused.
  - *`POST /login`* checks the lock before the username, and a username that is not the account's
    costs one Argon2 verification against a hash no password matches
    (`security.verify_password_of_no_one`): it answered at once, about fifty times faster than a
    wrong password, and before the lock, so both the time and a 401 against a 423 said whether the
    name was right. That hash is encoded from the hasher's own parameters with a random salt and
    digest, not made by hashing at import, which cost every start 64 MiB of peak memory (#2291):
    Argon2's work is set by the parameters alone, the verification runs to the digest comparison,
    and the first unknown name pays one verification and no hash, like every later one
    (`test_the_hash_of_no_one_costs_the_start_nothing.py`). Neither such a name nor a wrong
    password counts toward the lock (SEC-AUTH-1, above), so no visitor can lock the password
    sign-in, with the name or without it.
  `test_a_stale_challenge_a_stale_token_and_an_unknown_name.py`.
- **A whole database leaves or replaces this one only behind the step-up, and a restore keeps the
  sign-in (#1959).** `POST /system/backup` and `POST /system/backup/online` (GET until #1959, with
  a session alone) take `current_password` and `totp_code` as form fields, as the restore does,
  refuse with 403 and are audited as `backup_refused`. One helper asks for all three,
  `system._require_database_step_up`: once an account exists, its password and current code, or
  the password alone while it has no authenticator yet — setup begun, or after the host's 2FA
  reset — through `_require_step_up(code_required=False)`; the restore asked nothing in that
  state. The machine `API_TOKEN` is not exempt: a monitoring host may hold it without being the
  owner, and the backup carries the account. Either download's snapshot folder (a hidden `.part`
  folder under `backups/` beside the database, not the temporary directory, which is a
  tmpfs in memory in a cloud tenant; the start wipes one a stopped process left; one download is
  built at a time, and a disk without one and a half times the database and 64 MiB free answers 507
  before anything is written, as one without room for the token beside the tarball does,
  `test_a_backup_download_is_built_beside_the_database.py`) goes on every way out, a request cancelled while `VACUUM INTO` runs (a client gone, a
  stop) included (#2171, `test_a_cancelled_backup_leaves_nothing.py`): `except Exception` let a
  plain copy of the ledger stay there. The restore wrote the whole upload over the live
  database, the account's tables included, so a backup from before "sign out everywhere" or a new
  password made that day's sessions, passkeys, password, recovery codes, authenticator and API
  keys valid again. `system._keep_live_sign_in` now writes the live account row and every row of
  the sign-in tables — sessions, recovery codes, passkeys, WebAuthn challenges, named API keys and
  the login audit, and the password-reset links (a revoked link or a spent `full` link's setup
  grant stays ended, #2628) — into the upload before `os.replace`. The restored user row keeps its id,
  which the data's own rows name (`ondelete="CASCADE"`), and takes the live row's columns; the
  schema-version check makes both sides' columns the same. With no account live — a new machine
  before setup — the backup's own sign-in comes with it, or the restore would lock its owner out.
  That state has no account to step up as, so there the restore asks what setup asks (#2625,
  `auth.refuse_without_the_setup_token`): the installation's `SETUP_TOKEN` in `X-Setup-Token`
  (403 `setup.token_required` or `setup.token_expired` otherwise), and on a cloud installation
  started without one a 403 `setup.token_not_configured`; the machine token alone no longer brings
  a crafted database's account in on an unclaimed installation. A self-hosted installation without
  `SETUP_TOKEN` is open to its first visitor, its setup and its restore alike, as before.
  An encrypted copy of another machine opens with the form field `recovery_key` (#2081); one made
  under another `SECRET_KEY` (another machine, or this one before a rotation) has its encrypted
  columns re-keyed onto the live key by `key_rotation.rotate` before the carry-over, and a copy
  that does not open is refused with `backup.copy_refused`. A secret inside that does not open under
  the key the copy names is cleared instead (`rotate(clear_unopened=True)`, #2163: a channel's target
  emptied and the channel switched off, the authenticator's secret emptied, the SimpleFIN access and
  the waitlist's key deleted) and named in the answer's `detail` and by the command; the
  authenticator only where the copy's sign-in comes along. One stray channel refused the whole
  ledger. `rotate_secret` keeps the refusal. `scripts.backup_copy decrypt`, which the pre-update
  restore helper and the manual restore open a copy with, moves a copy's columns the same way since
  #2171 (it moved none: a copy from before a rotation came back with secrets under a key the server
  no longer holds), and refuses (exit 3, nothing left) a copy whose tables the move cannot read. The
  live recovery key's row is carried
  over like the sign-in (`_keep_live_recovery_key`): a copy from before a new key would otherwise
  seal every later copy to the old one. `scripts.restore_with_recovery_key`
  does the same on the host, the key read from a prompt or stdin and never from the command line,
  and keeps the copy's own sign-in. The command, and the Settings restore with no key live, leave
  the restored database naming the key typed (`backup_recovery_key.adopt`): a copy sealed to a newer key after it was made still
  holds the older key's half inside. A new recovery key (`POST /system/backup/recovery-key`) asks
  the password and the current code, always (409 while the account has no authenticator), is
  audited as `recovery_key_made` / `recovery_key_refused` and reissues the session. The key is
  committed before the copies are sealed to it, so `seal_copies` never raises: a copy pruned or
  unreadable meanwhile is logged and skipped, and the answer still carries the key. Since #2163
  nothing after the commit can cost that answer: the route counts the copies (`copies`) and seals
  them in a background task once the answer is sent, one seal at a time and none for a key the
  database no longer names, and a session renewal that fails is logged and keeps the old token.
  The carry-over writes into the upload, so a trigger in it fired there — an `AFTER INSERT ON
  auth_users` rewrote the password before the file took the live one's place — and stayed in the
  live database after. `_validate_sqlite_backup` refuses (422) a backup with a trigger or view the
  live database does not hold by type, name and whitespace-normalised text (#2102); the shipped
  ones, the money twins' and the search index's, pass. Since #2155 it also refuses one the live
  database holds and the backup lacks: a backup at the same schema version without a money twin's
  trigger restored, and that twin stopped following its float. The type is read in any case, as SQLite
  reads it: a schema row typed `TRIGGER` still loads as a trigger. The tables and the triggers and
  views are one check, `services/restore_checks.py`, which `scripts.restore_with_recovery_key` runs
  too since #2163, against the database it replaces and after migrating an older copy: it checked
  integrity and version only, and the recovery key proves nothing about a copy's origin, since its
  public half is in every copy's header. With no database there yet, the command refuses.
  `test_a_restore_keeps_signed_out_devices_out.py`, `test_a_backup_download_asks_the_step_up.py`,
  `system-backup-step-up.test.tsx`, `mobile-backup-step-up.test.tsx`.
- **A ceremony answers the dashboard's own origin, a known id is refused, and a separate key may
  register (#2020).** Three edges of the passkey, no column and no migration:
  - *The origin.* Without `WEBAUTHN_ORIGIN` (the installer writes only `WEBAUTHN_RP_ID`) the
    expected origin was the `Origin` header the request carried, so a page on a subdomain of the
    RP ID that sent its own origin with the options passed the ceremony — a passkey sign-in relayed
    from it opened a session. `auth._request_origin` now builds it from the RP ID: `https://`, the
    RP ID as host, and only the port from the request (the browser's `Origin`, else the host the
    trusted proxy forwarded, as before). On a loopback name (`localhost`, `*.localhost`) the scheme
    is the request's too, since a browser allows a passkey there over plain http — the E2E stack
    runs on `http://localhost`. The default port is dropped, as a browser drops it. An operator's
    `WEBAUTHN_ORIGIN` is still the expected origin; it is what a dashboard on any host other than the
    RP ID needs, a subdomain of it included. It is read as a browser sends an origin (#2146): the
    spaces around it dropped, scheme and host in lower case, no path and no default port, so a value
    written with capitals or a slash behind it no longer fails every ceremony; a value of only
    spaces counts as none, and one with no scheme or host is kept as written. Settings → System's
    connection panel reads `WEBAUTHN_RP_ID` as the ceremony does, trimmed and lower-cased, so a
    name of only spaces is no name there and raises no mismatch over passkeys that work
    (`test_hand_edited_passkey_settings_are_read_as_a_browser_sends_them.py`). The installer's RP ID is the certificate's name, which
    is the dashboard's host, so install.sh is unchanged.
  - *A known credential id.* A registration whose id was already on the account replaced that
    row's key and set its counter to nought. `webauthn_service.finish_registration` raises
    `PasskeyAlreadyRegisteredError` for an id on record, whichever account holds it, and
    `register/verify` answers 409; the row stays as it was. The browser refuses such a registration
    first (the options exclude every passkey of the account), so a 409 is a client that ignored
    that list. The id is checked by a read before the insert, so two finishes at once both passed
    it and the second met the unique column at its commit: the app-wide conflict sentence, and the
    rollback kept its challenge. The insert is flushed in a savepoint now, and a unique-id conflict
    there is the same refusal (#2114, `test_a_passkey_registered_twice_at_once_answers_409.py`).
  - *A separate key* (the owner's decision of 4 October 2026). The options asked for
    `authenticatorAttachment: platform`, while the landing and the first-run guide promise
    hardware keys; they ask for no attachment now, so a key on USB or NFC and a phone by QR code
    register as well. Still a discoverable credential with user verification required. The app
    lock unchanged: it unlocks with the credential this browser registered (`credential_id` hint,
    `allowCredentials` of that one), whatever its attachment.
  `test_passkeys_answer_their_own_origin_and_take_a_separate_key.py` (real ES256 ceremonies through
  the routes).
- **An encrypted backup restores one file, bounded (#1769).** `/system/restore` reads a `.bkp`'s
  first tar member's size from its header before it unpacks any of it: larger than
  `MAX_RESTORE_BYTES`, or a second member in the archive, is a 400 and nothing is extracted; the
  copy to disk stops at the limit as well and removes what it wrote. A `.bkp` is what
  `/backup/online` writes — one database file. `test_encrypted_restore_is_bounded.py`.
  **It is decrypted on disk, a chunk at a time (#1778)**: the restore read the whole upload and its
  plaintext into memory. `security.decrypt_fernet_file` decodes, signs over and decrypts the token
  as it reads it, into a temporary file beside the upload that is opened only after the token's
  signature has checked out and is removed on any refusal; the tar is read from that file. Memory
  no longer grows with the upload, and the format is Fernet's as before, so every `.bkp` written
  earlier restores. `test_encrypted_restore_is_streamed.py`. The download is the mirror:
  `/backup/online` packs the snapshot into a tarball on disk and `security.encrypt_fernet_file`
  encrypts it a chunk at a time into a second file, which the answer streams from disk; the
  directory is removed once that file is open, and at once on a failure, so nothing of it stays
  behind whether the answer is sent or not. `Fernet(key).decrypt` reads the result as before.
  `test_encrypted_backup_is_written_in_chunks.py`.
- **A failed passkey ceremony spends its challenge (#1379, #2125).** The service deletes the
  challenge before it checks the browser's response, and the endpoint's rollback on a failure put
  it back: it stood for the rest of its five minutes, open to another try.
  `webauthn_service.discard_challenge` now runs after that rollback in `/webauthn/authenticate/verify`,
  `/webauthn/login/verify` and, since the owner's decision of 5 October 2026 (#2125),
  `/webauthn/register/verify` — a 400 or a 409 there, after which a correct attestation on the same
  challenge used to register a passkey. Registration had been the one exception (24 September
  2026), kept for a client retry on the same challenge that #1583 removed; the client asks for new
  options, behind the step-up, for every ceremony. A malformed assertion or credential used to
  escape as a 500 and keep its challenge. The unlock and the sign-in turn any `WebAuthnException`
  into their refusal; registration turns any exception from the attestation check into its 400,
  because the library's attestation-format verifiers also raise a plain `TypeError`, `KeyError` or
  `ValueError` on a crafted statement (a `packed` signature sent as text, a junk `tpm` statement).
  `tests/test_webauthn_failed_ceremony_spends_its_challenge.py`,
  `tests/test_a_failed_passkey_registration_spends_its_challenge.py`.
- **The backup state follows the passkey (#1379).** `device_type` and `backed_up` were written at
  registration and never again, so a passkey a password manager synced later still read "this
  device only" in Settings. Every verified assertion now stores the flags it reported (WebAuthn
  Level 3 updates the backup state on every assertion).
- **A failed unlock never lowers the app lock (#1615).** `unlockWithAppLock` ran `disableAppLock()`
  on any 400, from the options or from the verify. Deleting the account's last passkey from another
  device (the lost-phone move) therefore let the phone's next tap on *Unlock with passkey* switch
  its lock off and show the ledger over a session that was still alive. A 400 from
  `/webauthn/authenticate/options` (the server has no passkey left to ask for) now throws
  `AppLockNoPasskeyError`, and `AppLockGate` keeps the overlay with one sentence and *Sign out and
  use password* as its only button; a refused assertion is an ordinary failed unlock and keeps the
  retry. Only a person switches the lock off: *Disable* in Settings, or deleting the passkey marked
  *this device*. Deleting a passkey still leaves the device that held it signed in, so the help
  sends the reader to Devices and sessions as well. The server's 400 was right and is unchanged.
  A 429 from the unlock (the sign-in's per-address brake, #2146) says to wait a minute
  (`authAppLock.rateLimited`, #2166) instead of *Try again or use the password fallback*: on a
  braked address both answer 429 too. `app-lock-gate-no-passkey.test.tsx`.
- **The app lock is a passkey prompt in front of a session that is already signed in (#1731),
  held by the server too since #2270 (below).** In this browser: `app-lock.ts`
  keeps the switch and the credential id in `localStorage` and the unlock for the tab in
  `sessionStorage`, and `AppLockGate` locks while WebAuthn is available there and that stored
  state reads as on, or cannot be read at all. **A storage error keeps the app locked** (the owner,
  9 November 2026; #2755): the rule of #1731 that storage the browser refuses leaves the app open
  is gone. Storage that THROWS on the read fails closed: `readAppLockState` marks the state
  `unreadable`, the gate locks, and the unlock asks the server for any of the account's passkeys
  (no credential hint) and writes nothing back, so an account without one is offered only signing
  out. The tab's unlock is kept in memory as well, so the password sign-in that follows gets in
  where storage cannot hold it. Before, a throwing read counted as "off" and one storage error
  showed the ledger. What still leaves the app open is a lock that is not there: storage the
  browser has cleared reads as off, and without WebAuthn there is no passkey to ask for. Nothing of
  the app the gate wraps is under the overlay (#2755): until the gate has once been opened it
  renders no children at all, so none of their elements and none of their queries. The command
  palette and the keyboard shortcuts are under the lock too (#2765): they stood beside the gate,
  so under the lock Ctrl+K still opened the palette and read the accounts and the transactions it
  finds, and `s` still started a sync. The gate now mounts them (`onlyWhileUnlocked`) only while
  it is open, on the same `locked` the overlay draws on, so an unreadable state shuts them too:
  under the lock no key has a listener, the palette reads nothing and none of it is in the DOM,
  and a lock that comes down over an open palette closes it
  (`app-lock-palette-and-shortcuts.test.tsx`).
  A lock that comes down over the open app (five minutes away, *Lock now*, a passkey just added)
  keeps the app in `<Activity mode="hidden">` inside an
  `inert` wrapper, where it is `display: none` and every effect is torn down, so no query observes,
  polls or refetches until the unlock, and the page's own state (the note and offer of #2028, a
  re-enrolment in progress) survives. It used to stay mounted and fetching under `opacity-0` and
  `aria-hidden`. `app-lock-gate-under-the-lock.test.tsx`, `passkey.spec.ts`.
  **The server holds the lock too** (the maintainer, 16 November 2026; #2270). Before, the server
  knew nothing of it and the session cookie answered the API under a locked screen. Every time the
  lock comes down, in the gate's first locked render included, the gate calls
  `POST /auth/app-lock`, and `enforce_auth` (`api/deps.py`) answers that session 423 with
  `X-App-Locked: 1` and the code `auth.app_locked` on every route but `GET /auth/me`, the passkey
  unlock (`POST /webauthn/authenticate/options|verify`) and the lock itself, matched by method and
  exact path; the open routes (the status, signing out, signing in) come before the session and stay
  open. The passed unlock issues a new session token (#1767), so the new session is unlocked and the
  old one revoked; signing out and in again gives an unlocked session too, so an account without a
  passkey still gets back in by its password. The locked sessions are named by their token's hash
  (a row id may be reused) in the setting `auth.app_locked_sessions` (`services/app_lock.py`,
  pruned to the live sessions at every lock, written by compare-and-swap so two sessions locking at
  once both stay locked, no migration); a value that does not read locks nobody, because failing
  closed there would shut every session out, a new sign-in included. Machine tokens, named API keys
  and the scheduled jobs are no session and go on. A 423 with that header draws the lock in the gate
  (`setAppLockedHandler`) whatever this browser's storage says, and the unlock then asks for any
  passkey of the account, as for an unreadable state. The lock call is tried until the server
  confirms it (204) or the session has ended (401), with a growing wait and at once when the browser
  is back online or the tab is shown; a tab hidden for the lock's five minutes locks while still
  hidden, so the server holds it from then on. The cookie is one per browser, so a lock in one tab
  (a new tab opens locked) gives every other tab of that browser a 423 and its lock screen. What the
  server lock does not cover: the minutes before the lock comes down (a tab hidden less than five
  minutes, a browser closed without locking: there the session's own idle expiry is the limit), a
  request that started before the lock and is still running, what is already on the device (the
  persisted query cache and the worker's API cache), and a database whose setup is not complete
  (development, tests and the demo), where `enforce_auth` returns before any session is read.
  `test_the_server_holds_the_app_lock.py`, `app-lock-gate-server-lock.test.tsx`.
  The gate reads that state in its first render, so the lock is in the first frame the browser
  paints; read in an effect, as before #2022, the dashboard showed for a frame first, while the
  help says the lock comes before Balance draws anything (`app-lock-gate.test.tsx`).

### The public demo: keys of its own, and no way out (#1636)

- **What the demo subprocess starts with.** With `DEMO_INSTANCE` on, the operator's backend spawns
  one per demo household on loopback, :8100 and :8101 (#1822), and `main.demo_subprocess_env` builds
  each one's whole environment (the owner's decision of 26 September 2026). It used to start from
  `{**os.environ}` and read the operator's `backend/.env` as well, since `Settings` reads that file
  by its path and the demo runs from `backend/`: a public sandbox that lets everyone in held the
  operator's `SECRET_KEY`, every key in that file. Of the operator's process it
  now keeps the path, the home and temp directories, the locale and time zone and the unit's three
  process variables, and nothing that configures Balance. `BALANCE_ENV_FILE` names
  `backend/data/demo/demo.env`, created empty (0600) and emptied again at every start; a scrubbed
  environment alone would still have read `backend/.env`. `BALANCE_DATA_DIR` is
  `backend/data/demo/` (0700), so its logs, report archives, mail outbox, attachments and
  certificate root are its own; its database stays `balance_demo.db` beside the real one. Its
  `SECRET_KEY` is new at every start of the operator's backend, so a login challenge, a pending
  authenticator or an unsubscribe link it signs does not verify on the real instance, and nothing
  it encrypts opens there. Its `API_TOKEN` is an HMAC of the operator's (`main.demo_api_token`),
  and `server.mjs` gives the demo frontend the same derivation: the demo's report export and its
  render page authenticate to each other with it, so both ends hold one value and neither holds
  the operator's. The demo frontend itself starts from `lib/demo-env.mjs`: of the operator's
  frontend environment, which the unit fills from `backend/.env.frontend` (#1765), it keeps how to run (path, home,
  locale, Node settings), where to bind and `TRUSTED_PROXY_IPS`, and nothing else
  (`lib/demo-env.test.mjs`). From the operator's settings it takes `ENVIRONMENT` and `CORS_ORIGINS`, which a
  production start requires, and `TRUSTED_PROXY_IPS`, which the demo frontend reads from the
  operator's file as well: without it every visitor behind the reverse proxy is one address to the
  demo, and one bucket for the copilot's per-address rate limit. `ENABLE_BANKING_APP_ID` is a
  placeholder the validator accepts and nothing reads as configured; push is off, which also keeps
  the VAPID generator from writing keys into the empty file; and `DEMO_INSTANCE` is set, because
  every demo gate reads it beside the `BALANCE_DEMO_SUBPROCESS` marker and would fall open without
  it. The seed runs as a process of its own in that environment (`python -m scripts.seed_demo_db`,
  at start and at 03:00), so the seeded notification channels are encrypted under the demo's key
  and the archive's PDFs lie in the demo's directory.
- **What a visitor can make it do.** `enforce_auth` lets everyone in there, so a route in the demo
  is something an anonymous visitor can make the box do. The `system` and `sync` routers are absent as
  a whole. Every other route that sends something out, or stores an address to send to, answers
  the same 404 through `api/demo.py::block_in_demo`: notification channels (add, change, test),
  push (subscribe, test), `/assistant/models` and `/assistant/test`, reports by mail (share, and
  share from the archive), report schedules (add, change, test) and crypto wallets (add, sync).
  Their reads, deletes and trigger choices stay, so the seeded channels, schedule and wallet still
  draw. What sends only with a key finds none there: the copilot answers on the box, because the
  empty file names no provider and the settings that could name one are written only through
  `/system`. The
  jobs that send or fetch (the three daily notification checks, both digests, the alert mail, the
  report schedules, both crypto jobs, the exchange-rate refresh and the category proposals:
  `_DEMO_SILENT_JOBS` in `main.py`) come off the demo's scheduler before it starts; the two bank
  jobs were never registered there (#1117). `test_the_demo_talks_to_no_one.py`,
  `test_the_demo_renders_on_its_own_frontend.py`. The Settings topics whose acts answer 404 there
  are demo-locked on both shells, so a visitor meets the lock notice instead of an error: Crypto
  wallets, Notifications, Notification channels and Assistant, four of the fourteen topics
  `registry.ts` marks `demoLocked` (the phone reads the same register; `registry.test.tsx`,
  `mobile-settings-security.test.tsx`). Screens outside Settings carry no lock: the report
  builder's share by mail and the report schedules still offer their acts in the demo, and
  pressing one there gets the 404.
- **What a visitor can leave on the disk (#2017).** Two routes the demo keeps write a file into its
  data folder: a receipt (both upload routes, up to 10 MB each) and a report PDF (`/reports/export`
  archives what it renders). `api/demo.py::limit_files_in_demo` counts them there before the route
  reads the file: ten a day from one visitor (by `resolve_client_ip`, behind the trusted proxies, an
  IPv6 /64 as one visitor, `rate_key`),
  five hundred a day from all together (which also bounds the table of addresses), and none at all
  once the demo's data folder holds 250 MB (429, 429 and 507). The nightly reseed empties the
  receipt and report folders and writes the seeded archive's PDFs again
  (`seed_demo_db._empty_what_visitors_left`), only in the demo's own environment: run by hand in
  the operator's, those folders hold the operator's files. Starting over in Settings takes no copy
  of the demo's database there (`reset_categorisation(copy_first=False)`): the copy landed in
  `backups/manual` beside it, which is beside the operator's own database, and nothing cleared it.
  The operator's backend has none of these limits. `test_the_demo_fills_no_disk.py`.
- **What it still shares.** The service user and the disk: code running inside the demo could read
  `backend/.env` from the file system, so this closes the application's paths, not a compromised
  process. The demo *frontend* (:3001) is started by the operator's frontend, as the frontend's own
  user (#1765), which cannot open `backend/.env`; only its machine token is replaced.

### SECRET_KEY rotation & 2FA recovery

- **One key per instance, checked, not assumed (#1121):** `scripts/check_fleet_secret_keys.py` reads a
  fleet's `.env` files and goes red when two instances share a `SECRET_KEY` or `API_TOKEN`, or when one
  runs on a placeholder — the login challenge is `f"{user_id}:{expiry}:{nonce}:{stamp}"` under HMAC and `user_id`
  is 1 everywhere, so a shared key lets one instance's signed tokens verify at another (since #2015 the
  challenge's stamp, a keyed digest of each instance's own password hash, stops it at the second step).
  Names only in the output.
  A value is read the way dotenv reads it: a trailing `# comment` hid a shared key until #1734.

- **What's `SECRET_KEY`-derived:** two DB columns and two settings rows, each via `derive_fernet`
  (HKDF-SHA256, `app/core/security.py`) with its own `info` context — `auth_users.totp_secret`
  (`balance-totp-secret-v1`), `notification_channels.target_encrypted`
  (`balance-notification-channel-v1`), and since #1795 the SimpleFIN Bridge access URL in the
  `app_settings` row `simplefin.access_url`, a bank secret, under `balance-simplefin-access-v1` since
  #1998 (`security.encrypt_secret` given the access's own `info`). It was under the TOTP
  secret's `info`; a row from then is read under that one once, by the next sync, and stored again
  under its own, and the rotation moves it the same way. No route returns it, the JSON data export leaves `AppSetting`
  out, and the demo has no SimpleFIN route. Since #2080 the `app_settings` row
  `waitlist.fingerprint_key` holds the waitlist's own random key, sealed under
  `balance-waitlist-fingerprint-v1` (the owner's answer 1a of 5 October 2026); the rotation re-seals
  it, so the key itself, the fingerprints made under it and the links in mails already sent stay
  the same. A third derived key (`balance-backup-v1`) protects exported
  `.bkp` backups under *Settings → System*; those live off-box, so rotation **cannot** re-encrypt
  them — take a fresh `.bkp` after rotating (see `docs/self-hosting/backup-and-recovery.md`).
  Since #2081 every copy of the database in `backend/data/backups/` is encrypted, its data key
  wrapped under `balance-backup-server-slot-v1` (and under the owner's recovery key, whose public
  half alone the server keeps): the rotation wraps that slot again for every copy, after the
  database commit and before `.env` is written, so each opens under the new key (`rotate_secret`
  `_rewrap_copies`); a copy it cannot open stays as it was and is named on stderr. Run as root (the
  installer's heal), each rewritten copy keeps the owner of the one it replaces (`backup_cipher`
  `_replacing`, #2163): a root-owned 0600 copy is one the drill and the off-site job cannot read. A
  snapshot's last step (the recovery key read, the copy written), the plain copies' seal and a new
  key's seal each hold one lock on the backups folder they write in, across processes
  (`backup_cipher.held`, an flock on the folder, #2171): two sealers (the installer's as root and the
  service's) could each find a copy plain and encrypt it, the second over the first, and a daily copy
  finishing during a new key's seal stayed sealed to the old key, the copy then sent off-site. A
  fourth (`balance-ml-model-signature-v1`, `ml_model_signature_key`) is an HMAC key, not a Fernet
  one: it signs the categorisation model file, which is loaded only when the signature matches
  (#1770). Rotation does not re-sign it; the model is refused and the next sync retrains it.
- **Rotation CLI** (`backend/app/core/key_rotation.py` + `backend/scripts/rotate_secret.py`, run
  from `backend/`): `uv run python -m scripts.rotate_secret --auto` heals only if the current key is
  a placeholder/weak (`secret_key_weakness()`, same check as the config validator); otherwise it
  no-ops, so it's safe on every deploy. A bare `uv run python -m scripts.rotate_secret` (or `--yes`
  to skip the prompt) deliberately rotates a real key. It decrypts both columns, the SimpleFIN
  access and the waitlist's key with the old key and re-encrypts them with a fresh one inside one DB transaction, backing up `.env` and stashing the new key
  (both gitignored, and 0600 from their first byte: since #2170 each is written under a partial
  name of its own, synced and renamed into place, so a write that fails half-way leaves no cut-off
  copy in the ring; the new `.env` is written the same way; since #2715 the stash and the backup are
  linked into place, never renamed over a file of their name, and a rotation in the same UTC second
  takes the next stamp, `<stamp>.1` …, so a re-run never replaces an earlier run's key; since #2719
  a number in that suffix written in other digits than 0-9 is refused by name, never parsed, and a
  failed sync of the ring removes the run's unused stash and backup again) before it touches the database — see
  `docs/self-hosting/backup-and-recovery.md` for the crash-safe protocol and recovery. `scripts/apply_update.sh` runs `--auto` on every update (after
  `uv sync`, before `alembic upgrade`) so an install still on the placeholder key self-heals instead
  of failing the hardened startup validator (`secret_key_weakness()` in `core/config.py`).
- **2FA reset CLI** (`backend/scripts/reset_2fa.py`, host-only, not exposed via the API):
  `uv run python -m scripts.reset_2fa` clears `totp_enabled`/`totp_secret`/`last_totp_step`,
  deletes recovery codes, and revokes every `AuthWebAuthnCredential` and `AuthSession` (C55 —
  a surviving passkey would otherwise remain a full passwordless login after the reset) and
  switches every named API key off (#1584, the same reason), dropping the account back to the
  setup wizard. It also clears `failed_attempts`/`locked_until` (#1978): the wizard checks the
  account's lock before the password, so a lock from wrong sign-ins would otherwise answer 423 to
  the owner's right password there until it ran out. Passkey login is additionally refused with a 403 while
  `totp_enabled` is false, closing the setup-incomplete window. The stored password is
  not cleared, and the reopened wizard **requires** it (#1614): `setup_begin` used to overwrite a
  non-matching password and return a new authenticator, so whoever reached the screen between the
  reset and the owner took the account. Once an account row exists, both setup steps verify its
  password, share the login's per-IP rate limit and audit a refusal (`setup_refused`); a
  wrong password on either step counts towards the calling address's share of wrong passwords
  (429 once braked) but not towards the account's lockout (#2625: from #1978 it did, and anyone
  who reached the wizard could lock its owner out of it); it feeds the account's setup brake
  instead, a wait that never passes the lockout's minutes (#2628, under the endpoints above), and a
  finished setup clears both. Where setup asks a token, the reopened wizard asks it too (#2628). A
  brand-new install, with no row, is set up as before
  (`test_setup_after_a_2fa_reset_asks_for_the_password.py`). A lost password is set on the host
  instead: `reset_2fa --new-password` asks for one twice (never an argument, which would land in
  the shell history), refuses what the app refuses as a new password (#2103, above) and stores it
  with the reset — do not wipe the database for it.
  Use the reset if the authenticator + recovery codes are both lost, or if a `SECRET_KEY`
  mismatch left `totp_secret` undecryptable; a new phone with the old app or a recovery code at
  hand goes through Two-step verification in the account menu instead (#1235, above). On a deployed box: `sudo systemctl stop
  balance.service`, then run it as the service user — `cd /opt/balance/backend &&
  sudo setsid -w runuser -u balance -- .venv/bin/python -m scripts.reset_2fa` — so the DB/WAL files
  stay `balance`-owned (see `docs/self-hosting/backup-and-recovery.md`).
- **One-time reset links** (`backend/scripts/password_reset_token.py`, `services/password_reset_service.py`,
  `POST /auth/password-reset/check` and `POST /auth/password-reset`): the app knows no email
  address, so the hosting side (Balance Cloud's billing, which does) runs `python -m
  scripts.password_reset_token issue --scope password|full` in the tenant's container and mails
  `https://<tenant>/reset-password#token=<token>`. The token is 32 random bytes; only its SHA-256 is
  stored (`auth_password_reset_tokens`), a new one ends every older one (and deletes the rows that
  could no longer be spent, so the table holds two rows at most), a new password and signing out
  everywhere end every open one too, it lives 30 minutes by
  default (a `password` link 24 hours at most, a `full` link an hour) and is spent once, in one
  conditional UPDATE. It travels in the URL
  fragment (no proxy, access log or Referer sees it; `Referrer-Policy: no-referrer` besides) and in
  request bodies, never in a log or a security event; the page takes it out of the address bar at
  once. Every token that cannot be used gets the same 400 (`password_reset.invalid_link`); both
  routes share the sign-in's per-address limit. Scope `password` sets a new password (the app's
  rule first) and, on an account with 2FA, still asks the authenticator code (replay-guarded) or an
  unused recovery code; each attempt is reserved on the token first (a conditional UPDATE, so
  parallel requests cannot pass the cap), the token dies after 5, and a wrong code counts toward
  the account lock, which is read again after the reservation (a lock found there answers 423 and
  writes the security event `password_reset_refused` with `audit=locked_meanwhile`; the prune drops
  an ended link's `failures`, which the login audit keeps as refusals). TOTP and recovery codes stay; passkeys go, as with every new password (#1353). Scope
  `full` asks no second factor and resets 2FA as `reset_2fa` does (`clear_two_factor`, shared,
  which also ends every reset link still open): billing issues it only after its own
  identity proof and waiting period. Because that reopens setup, and setup asks a token wherever
  one is configured (#2628, above), the spent `full` link's token opens the setup it leaves for an
  hour after it was spent, counted again from each `/setup` it lets through
  (`password_reset_service.renew_setup_grant`, so a wizard begun at minute 55 still confirms at
  minute 70, but never past the hour after the last successful step nor past 24 hours after the
  spend, counted from `ended_at`, which a renewal leaves alone; the hour
  restarts at the step's time, and a spend or step stamped more than five minutes after now
  (the clock was set back after it) counts as ended, so a clock set back can end a grant and
  stretch it by at most those five minutes) (`password_reset_service.opens_setup`: only the newest link, compared in
  constant time, and only a spent one: `spent_at` is written by a successful reset alone, so a link
  revoked or ended unspent by a 2FA reset, a new password or a sign-out everywhere opens nothing; a
  newer link, a `revoke` or the host's `reset_2fa` ends the grant, and a finished setup deletes the ended
  links); the reset page
  hands it to the wizard in the origin's local storage with the grant's end beside it, so another
  tab, the installed app or a reload after closing the tab finds it while the grant runs
  (`frontend/src/lib/auth/setup-token.ts`, renewed with each `/setup`, dropped when the end passes,
  when the server refuses it, a `token_not_configured` refusal included, and when setup is finished;
  a garbled `#setup=` link leaves a running grant alone, and the reset page keeps the token only where
  `/auth/status` says setup asks one, or cannot be read); a refused or ended one tells the owner to
  request a new reset link rather than the welcome link. Accepted trade-off: the raw token stays in
  that local storage across a browser restart until its end time (a shared browser profile can read
  it meanwhile), because the owner who closes the browser mid-wizard must still finish; it opens
  nothing without the account's password, and it is wiped at its end, on a refusal and on a
  finished setup. A `password` link's token opens nothing. Either way every session ends, every API key is switched off
  and the lock is cleared, all in one commit; the login audit records the issue, a `revoke` and the outcome.
  The sign-in page links to `FORGOT_PASSWORD_URL` (cloud only, process environment only, https).
  `test_password_reset_link.py`, `test_password_reset_token_cli.py`.
- **What survives a rotation untouched:** sessions (keyless SHA-256 — rotation does **not** log you
  out), CSRF tokens, WebAuthn public keys, the Enable Banking cert, and Argon2 password/recovery-code
  hashes — none of them derive from `SECRET_KEY`.
- **Clean failure on a stale key:** if `totp_secret` can't be decrypted at login (e.g. `SECRET_KEY`
  was hand-edited instead of rotated), `POST /auth/login/totp` returns a redacted HTTP 500 pointing
  at the rotation tool instead of an unhandled exception (`api/v1/endpoints/auth.py`).

---
