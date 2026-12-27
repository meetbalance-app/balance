# HTTPS, remote access — the local CA, a reverse proxy, a VPN

Out of the box Balance serves **HTTPS** on your LAN: the dashboard on port 3000, with a
certificate from a certificate authority the installation makes for itself (#1764). Plain HTTP on
port 3000 from another machine is redirected to HTTPS; the box itself keeps plain HTTP on
loopback, which is what everything inside it uses. The backend API is loopback-only on port 8000.
This page covers trusting that authority on your devices, and the two ways to reach Balance from
elsewhere — a VPN, or a reverse proxy with a certificate of its own — and every setting that
changes when you do.

**The one rule that applies to all of them:** anything that fronts Balance must target the
*frontend* (`<box>:3000`). The backend on `:8000` is hardcoded to loopback and is only reachable
through the frontend's `/api/*` proxy — never try to expose it directly.

## HTTPS out of the box — the local certificate authority

A certificate on its own does not give a browser what HTTPS is for here: the service worker (the
installable app, offline use, web push) and passkeys need a connection the browser **trusts**, and
a browser refuses passkeys outright on a certificate error. So `install.sh` makes a certificate
authority of this installation's own, which you install once on each device, and a certificate
for the box signed by it:

| File (under `/etc/balance/tls/`) | What |
|---|---|
| `ca.crt` | The authority — the file a device installs. Valid 10 years, so a device trusts it once. It may vouch for this box's names and addresses only (a critical NameConstraints extension): trusting it does not let it vouch for any other site. One made since #1998 vouches for web servers only, and for names of two labels or more (`balance.lan`, not `balance`): a one-label name would also cover every name under it. |
| `ca.key` | Its key: root's alone (0600), outside the app's data directory, never read by the dashboard. |
| `server.crt` / `server.key` | The dashboard's certificate and key (0640, readable by the frontend service's group). Valid 397 days; the daily `balance-tls-renew.timer` replaces it 30 days before it runs out and restarts the frontend. It also reads the certificate the dashboard serves, and restarts the frontend while that is an older one of this authority's: a restart that failed is tried again the next day, and one that does not bring the new certificate up sends the failure alert. |

The installer writes `TLS_CERT_FILE`, `TLS_KEY_FILE` and `TLS_CA_FILE` into `backend/.env` where
they are missing. `TLS_CA_FILE` is what anyone may download, so the dashboard does not start on one
that holds anything but a single certificate — a key beside it, say — and its journal says why. Its closing box shows the dashboard's address; the authority's download address
and its SHA-256 fingerprint are in its log (`/var/log/balance/install-….log`, or `update-….log`),
with the paragraph on putting a proxy in front, which this page has in full (#1894). On screen the
box ends with one line instead: "Want a trusted certificate? Put Balance behind a reverse proxy:
docs/self-hosting/expose.md" — gone behind a proxy, where the proxy does HTTPS already.

### The name

Passkeys need a **name**: a browser never accepts an IP address as the relying party. The
certificate carries the box's name — the name the installer announced the dashboard on when that
is a name, otherwise `<hostname>.local`, the machine's mDNS name — plus the addresses the box had
at install time (those give HTTPS by address, but no passkeys). While the installation holds no
passkeys, the installer also writes `WEBAUTHN_RP_ID=<name>` into `backend/.env` where that line is
missing or empty, so a passkey is enrolled for that name from any device on your network. Once
there is a passkey, an update never changes that name (#1814): the database does not record which
name a passkey was made for, so an empty line stays empty, the app keeps taking the name from the
address you come in on, and the installer says so. A value you set yourself (for a proxy's domain,
say) always stays. Behind a proxy the name stays empty (#2083): once `TRUSTED_PROXY_IPS` names a
proxy on another machine, a later run empties the name it wrote itself while there are no passkeys.

- `<hostname>.local` resolves on your devices only when the box runs an mDNS responder
  (`sudo apt-get install -y avahi-daemon`); the installer says so when none runs. For a name of
  your own, or a certificate every device already trusts, put a reverse proxy with that name in
  front (Option 2 below).
- The installer also takes a name you give it, for a box that must keep its own HTTPS under a
  name in your router's DNS: `BALANCE_TLS_NAME=<that name>` on the run that makes the authority.
  A new authority takes a name of two labels or more; an authority made earlier for a one-label
  name keeps it, and the installer goes on asking for that name.
- The authority can vouch only for the names it was made for. To change the name later, re-run
  the installer with `BALANCE_TLS_NAME=<new name> BALANCE_TLS_NEW_CA=1` — a new authority, which
  every device must then trust again. That run also sets `WEBAUTHN_RP_ID` to the new name, so
  **every passkey registered under the old name stops working**: the installer warns when there
  are any, and you remove them and register them again on the new name (Settings → Security →
  App lock).

Open the dashboard by that name: `https://<name>:3000`.

### Trust the local CA

Get the authority onto the device: download it from `https://<name>:3000/balance-local-ca.crt`
(the browser warns once, because the authority is not trusted yet), or copy
`/etc/balance/tls/ca.crt` off the box. Before trusting it, compare its SHA-256 fingerprint with the
one in the installer's log (`sudo balance-local-tls fingerprint --dir /etc/balance/tls` prints it
too). Then, per platform:

- **iOS / iPadOS** — open the file in Safari and allow the configuration profile; install it under
  Settings → General → VPN & Device Management; then switch it on under **Settings → General →
  About → Certificate Trust Settings** ("Enable full trust for root certificates"). The last step
  is the one that is easy to miss: installed but not switched on, it is not trusted.
- **Android** — Settings → Security (or Security & privacy) → Encryption & credentials → Install a
  certificate → **CA certificate**, and pick the file. Chrome on Android trusts user-installed
  authorities for websites.
- **macOS** — open the file (Keychain Access adds it to the login keychain), open the certificate
  in Keychain Access, expand Trust and set "When using this certificate" to **Always Trust**.
  Safari and Chrome use the system trust.
- **Windows** — open the file → Install Certificate → Local Machine (or Current User) → "Place all
  certificates in the following store" → **Trusted Root Certification Authorities**. Chrome and Edge
  use the system trust.
- **Firefox** (any platform) — Firefox keeps its own store: Settings → Privacy & Security →
  Certificates → View Certificates → Authorities → Import, and tick "Trust this CA to identify
  websites".
- **Linux (Chrome/Chromium)** — Chrome reads the user's NSS database: chrome://certificate-manager
  → Local certificates → Custom → Import, or
  `certutil -d sql:$HOME/.pki/nssdb -A -t "C,," -n balance -i ca.crt` (package `libnss3-tools`).

Once trusted, `https://<name>:3000` opens without a warning, and passkeys, installing the app and
web push work there. Nothing else changes: the session cookie is now `Secure`, and the HSTS header
the app sends makes the browser keep to HTTPS for that name.

### Turning local TLS off

Behind a reverse proxy with a certificate of its own you may not want a second certificate. Set
`TLS_CERT_FILE=` and `TLS_KEY_FILE=` (both empty) in `backend/.env` and restart both services, or
set `TLS_CERT_FILE=` alone and run the installer, which empties the key and authority lines with
it; with only one of the two empty the frontend does not start. The dashboard then serves plain
HTTP as it did before, and the installer leaves an empty line alone on every later run. See
"Moving from local TLS to a proxy" below first.

**Behind a proxy on another machine the installer does this by itself (#1814).** Once
`TRUSTED_PROXY_IPS` names an address off the box (Option 2 below), an install or update makes no
certificate, empties `TLS_CERT_FILE`, `TLS_KEY_FILE` and `TLS_CA_FILE` together where the
certificate line is missing or empty, leaves `WEBAUTHN_ORIGIN` and a `WEBAUTHN_RP_ID` of yours alone,
empties the `WEBAUTHN_RP_ID` it wrote itself for its certificate while there are no passkeys (#2083),
and prints what it chose. A `TLS_CERT_FILE` an earlier run wrote stays, with its key and authority,
until you empty it (for a proxy that forwards to the box's own HTTPS); empty it and the next run
empties the other two with it. A proxy on the box itself is loopback, which the installer cannot tell from no
proxy at all: set the empty line yourself there. To have local HTTPS back, delete the line (and
the proxy's address from `TRUSTED_PROXY_IPS`) and run the installer again.

## Option 1 — VPN (WireGuard, Tailscale, …)

The simplest remote access: put the box and your devices in the same VPN and open
`https://<name>:3000` — the name on the certificate, resolved over the VPN (Tailscale's MagicDNS,
or the VPN's own DNS). An address the certificate does not carry (a VPN address, typically) is
redirected to HTTPS and then refused by the browser as a name mismatch. Without a name over the
VPN, either give it one (`tailscale cert`, below), or turn local TLS off and open
`http://<vpn-ip>:3000`: login, TOTP, bank sync, statement import, reports and the copilot all work
over plain HTTP — the session cookie's `Secure` flag disables itself automatically on HTTP
requests.

What you give up without HTTPS is exactly the browser's secure-context features:

- **Passkeys / WebAuthn** — browsers only expose the API on secure origins. Enrolling in
  Settings shows a "browser does not support WebAuthn" notice, and the login screen's passkey
  button fails with an error. HTTPS alone is not enough either: the relying-party ID has to be
  a domain name, and a bare IP address is refused by the browser itself — so a certificate on
  an IP buys the other features below, not passkeys.
- **PWA install, offline caching and web push** — all need a service worker, which browsers
  only start on HTTPS (or localhost). Nothing errors; the features are just absent.

If you can live with password + TOTP and no push notifications, a VPN is the least
configuration and the smallest attack surface.

## Option 2 — reverse proxy with TLS

Terminate TLS at any reverse proxy (on the box or elsewhere) and forward to port 3000. Two
upstreams work:

- **Plain HTTP.** A proxy on the box forwards to `http://127.0.0.1:3000` — loopback keeps plain
  HTTP. A proxy on another machine forwards to `http://<box>:3000` once its IP is in
  `TRUSTED_PROXY_IPS` (below): a trusted proxy is served plain HTTP, everyone else is redirected
  to HTTPS.
- **The local HTTPS.** Forward to `https://<name>:3000` and have the proxy trust
  `/etc/balance/tls/ca.crt` for that upstream — the traffic between proxy and box stays encrypted.

If the proxy runs on the box itself, also set `EXPOSE_HOST=127.0.0.1` in `backend/.env` and
restart both services, so the dashboard stops listening on the LAN.

### What the proxy must send

- **`X-Forwarded-Proto: https`** — the backend marks the session cookie `Secure` only when it
  can see the request was HTTPS. Login still works if the header is missing; the cookie is
  just set without `Secure`, which defeats part of the point of TLS.
- **`X-Forwarded-Host`** with the public host, or `Host` preserved (Caddy and Traefik preserve
  it; nginx needs `proxy_set_header Host $host`, below) — this is what the passkey RP ID is
  derived from when `WEBAUTHN_RP_ID` is not set.
- **`X-Forwarded-For`** with the client address — and add the proxy's own IP to
  `TRUSTED_PROXY_IPS` in `backend/.env` (default: loopback only, covering the bundled frontend
  proxy). The rule is that every hop that can appear *inside* the forwarded chain must be
  trusted, or client-IP resolution stops at the first unlisted hop. Don't use a CIDR so broad
  it includes real clients — a "trusted" client IP gets skipped over, which breaks resolution. A
  range of every address (`0.0.0.0/0`, `::/0`, or `::ffff:0:0/96`, which holds every IPv4 address
  in its mapped form) refuses the start, with a journal line that names it.

  **That one line has three readers, and the proxy's IP must be on it for the other two headers
  too.** The bundled frontend proxy on :3000 reads the same line — from `backend/.env.frontend`,
  the copy the backend writes of the few lines the frontend may read — and believes an inbound
  `X-Forwarded-Host` / `X-Forwarded-Proto` only from a peer on that list — from anyone else it states what it observed: the `Host` it was given, and plain
  http. A proxy *on the box* is loopback and already covered. A proxy on another machine that is
  not listed gets its two headers replaced: the session cookie loses `Secure`, and if the proxy
  rewrites `Host` and you rely on `X-Forwarded-Host` for the RP ID, passkeys are refused. The
  frontend's journal says so once per peer, naming the setting. The public landing (`LANDING_PAGE`
  on) is the third reader: it passes the two headers on to the backend for the forms it relays by
  the same test, from settings of its own process, which take a change at the next backend
  restart. Restart **both** services after editing the line — the frontend reads it at start.

  An honest caveat: client-IP resolution feeds the login rate limiter and the login audit log
  only — never authentication. The bundled frontend proxy appends the address it actually
  observed to the right of any client-supplied `X-Forwarded-For`, and the backend walks the
  chain from the right, so a forged header cannot win the rate-limit bucket. The one case this
  cannot separate is a client reaching the proxy *from the box itself* (loopback), whose
  appended address is trusted and therefore skipped — such a caller already has local access.

Most proxies send both headers out of the box (Caddy does; nginx needs the `proxy_set_header`
lines shown below).

### What the proxy must *not* do

- **Don't inject security headers.** Balance already sends a strict set — a per-request
  nonce-based CSP on the dashboard and a hash-based one on the `LANDING_PAGE` site,
  `X-Frame-Options: DENY`, `X-Content-Type-Options`,
  `Referrer-Policy`, and HSTS in production. A second CSP or a conflicting HSTS from the proxy
  can break every script on the page. Pass responses through untouched.
- **Don't cache the API.** The backend sends `Cache-Control: no-store` on `/api/*`; make sure
  the proxy respects it.
- **Don't buffer the copilot stream.** The assistant streams over `POST
  /api/v1/assistant/chat/stream` as `text/event-stream`. The backend already sends
  `X-Accel-Buffering: no` (which nginx honours), but note this is a *POST* — proxy rules that
  only exempt GET/EventSource requests from buffering won't match it. Give `/api/` a generous
  response timeout too: a copilot turn can take tens of seconds. If the proxy buffers anyway,
  chat still works — the answer just arrives in one lump instead of streaming.

### Minimal examples

Caddy (sets both forwarding headers by default; the box is a trusted proxy's upstream, or the
proxy runs on the box):

```text
balance.example.com {
    reverse_proxy 192.0.2.10:3000  # the Balance box
}
```

Caddy to the local HTTPS instead, trusting the installation's authority for that hop only:

```text
balance.example.com {
    reverse_proxy https://balance-box.local:3000 {
        transport http {
            tls_trusted_ca_certs /etc/balance/tls/ca.crt
        }
    }
}
```

nginx (inside the `server` block for the TLS host — example, adapt to taste):

```text
location / {
    proxy_pass http://192.0.2.10:3000;  # the Balance box
    proxy_set_header Host $host;
    proxy_set_header X-Forwarded-Proto $scheme;
    proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
    proxy_buffering off;
    proxy_read_timeout 120s;
}
```

### A real certificate for a box that stays on the LAN

A publicly trusted certificate needs no authority on your devices, and you do not have to open a
port for it:

- **Let's Encrypt over DNS-01.** The certificate authority checks a TXT record in your domain's
  DNS instead of connecting to the box, so the box can stay LAN-only. Caddy does it with a DNS
  provider module (built with `xcaddy build --with github.com/caddy-dns/<provider>`); point a name
  in your domain at the box's LAN address in your router or DNS, and:

  ```text
  balance.example.com {
      tls {
          dns <provider> <api token for that DNS zone>
      }
      reverse_proxy 127.0.0.1:3000
  }
  ```

- **Tailscale.** `sudo tailscale cert <machine>.<tailnet>.ts.net` fetches a Let's Encrypt
  certificate for the box's name in your tailnet (HTTPS certificates switched on in the tailnet's
  admin settings). Serve it with a proxy on the box as above, or `tailscale serve` to
  `http://127.0.0.1:3000`. It is renewed by running the command again (it lives 90 days).

Either way the proxy terminates TLS, so follow "Moving from local TLS to a proxy" below.

### Moving from local TLS to a proxy

1. Leave `WEBAUTHN_RP_ID` and `WEBAUTHN_ORIGIN` empty (the table below): the passkey name is then
   taken from the visit, the `X-Forwarded-Host` of a trusted proxy. Behind a proxy on another
   machine the next installer run empties the line it wrote for the local name while there are no
   passkeys; with passkeys it stays, so empty it yourself once you remove them. A proxy on the box
   itself is loopback, which the installer cannot tell from no proxy, so empty that line yourself
   there. An empty line stays empty on every later run.
2. Choose the upstream: keep local TLS and forward to `https://<name>:3000` trusting
   `ca.crt`, or forward plain HTTP from loopback or a trusted proxy — and, if nothing reaches the
   dashboard directly any more, set `TLS_CERT_FILE=` and `TLS_KEY_FILE=` (both empty) and
   `EXPOSE_HOST=127.0.0.1` (or empty `TLS_CERT_FILE` alone and run the installer, which empties
   the other two).
3. Restart both services: `sudo systemctl restart balance.service balance-frontend.service`.

What does not move with you:

- **Passkeys are bound to the name they were enrolled on.** A passkey made at
  `https://balance-box.local:3000` does not sign in at `https://balance.example.com`; remove it
  (Settings → Security → App lock → reset) and enrol one on the new name. Behind a proxy on
  another machine a passkey is added through the proxy only: opened at the box's own address,
  App lock offers none and the server refuses one, and Settings → System says "Passkeys work
  through your own domain, not through this address." (#2083). Opened on the domain itself from
  the LAN (split-horizon DNS) it is added there too, when that domain is the `WEBAUTHN_RP_ID` you
  set, or, with the name empty, is on a certificate of your own in `TLS_CERT_FILE` rather than the
  installer's; a `WEBAUTHN_ORIGIN` you set must then carry the port you came in on (#2166).
- **An installed app belongs to its origin.** Install it again from the new address.
- **Browsers remember HSTS for the old name** for up to two years: while you still open the local
  name, keep local TLS on for it.

### Settings to update for the new origin

| Setting | Why |
|---|---|
| `WEBAUTHN_RP_ID` + `WEBAUTHN_ORIGIN` | Leave both empty (the owner's decision of 5 October 2026). The RP ID is then the host of the visit: the `X-Forwarded-Host` of a proxy listed in `TRUSTED_PROXY_IPS`, or the `Host` it preserves — so list the proxy and have it send one of the two, or the name becomes the internal address. `WEBAUTHN_ORIGIN` is then `https://` with that host and the port the browser came on. On a proxy on the box itself, empty the `WEBAUTHN_RP_ID` line the installer wrote for the local name yourself. A passkey bound to a different address than the page is refused by the browser before any prompt; the login screen then says so and names this setting. Passkeys enrolled under the old address stop working on the new domain — remove them (Settings → Security → App lock → reset) and enroll fresh ones. |
| `ENABLE_BANKING_REDIRECT_URL` | Change to `https://balance.example.com/api/v1/sync/callback` (Settings → Enable Banking, or `backend/.env`) **and** register that exact URL in the Enable Banking Control Panel. Existing bank connections keep syncing; connecting or reconnecting a bank breaks with a "Redirect URL mismatch" until both sides match. |
| `TRUSTED_PROXY_IPS` | Append the proxy's IP, as above — read by the backend (client IP) **and** the bundled frontend proxy (`X-Forwarded-Host` / `-Proto`). Editable in Settings → System → *Reverse proxy*, where a save reaches both without a restart (the public landing, when on, at the next backend restart); edited in the file, restart both services. |
| `EXPOSE_HOST` | `127.0.0.1` if the proxy is on the box, so only the proxy is reachable. |
| `TLS_CERT_FILE` + `TLS_KEY_FILE` | Both empty to turn the local HTTPS off when the proxy talks plain HTTP to the box (one empty alone stops the frontend; the installer empties the key and authority lines when the certificate line is empty); left as the installer wrote them when the proxy forwards to the local HTTPS. |

`backend/.env` is read at service start: after editing these, restart `balance.service` (and
`balance-frontend.service` for `EXPOSE_HOST` — the backend copies it into the frontend's own
`backend/.env.frontend` when it starts, so restart both, backend first or together).

`CORS_ORIGINS` does **not** need to change: the browser only ever talks to the frontend origin,
which proxies the API same-origin, so no cross-origin requests exist in this topology. (The
production validator refuses `localhost` entries in `CORS_ORIGINS` at startup, but the value the
installer wrote stays valid regardless of the proxy in front.)

What you gain over HTTPS: passkeys, PWA install, offline caching and web push (the VAPID keys
for push are generated automatically at backend startup; optionally set `VAPID_SUBJECT` to your
own contact address).

### Health checks

`/health` lives on the loopback backend only and is *not* proxied. From outside the box, probe
the dashboard root (`/`, expect 200) or the open, unauthenticated
`/api/v1/auth/status` (expect 200 with JSON). A `502 Bad Gateway` from the frontend means the
frontend is up but the backend behind it is down — useful when deciding whether your proxy or
Balance itself is the problem.

## Things to know either way

- **The session cookie is `SameSite=Strict`.** If you chain an SSO/auth portal in front that
  redirects cross-site into the dashboard, the first request after the redirect arrives without
  the cookie and looks logged-out; a same-site navigation (reload) fixes it.
- **Don't expose the side ports.** With `DEMO_INSTANCE=true` a second app runs on `:3001`, with
  a backend per demo household on `:8100` and `:8101` (loopback only), and with `LANDING_PAGE=true` the marketing page runs on `LANDING_PORT`
  (`:3100` unless set). All are off by default; only proxy them if you truly run a public
  demo/landing. The landing listens on all interfaces by default, for a reverse proxy on another
  machine; when the proxy runs on the same host, set `LANDING_HOST=127.0.0.1` in `backend/.env`.
- **HSTS pinning:** in production the app sends `Strict-Transport-Security` (2 years,
  `includeSubDomains`). With HTTPS the default, it applies to the box's name from the first
  trusted visit: browsers then refuse plain HTTP on that name for a long time — on every port of
  it, not only 3000. Turning local TLS off later while still opening the same name therefore needs
  a proxy that serves HTTPS on it. The demo on `:3001` (`DEMO_INSTANCE=true`) serves the same
  certificate the same way for that reason: plain HTTP there would stop opening by the box's name
  after the first visit to the dashboard, whatever `includeSubDomains` says, since it is the same
  name.

## Further reading

- [install.md](install.md) — ports, `EXPOSE_HOST`, firewall examples, the installer's HTTPS step
- [first-run.md](first-run.md) — passkey enrollment after setup
- [enable-banking.md](enable-banking.md) — the redirect-URL registration flow in full
- [configuration.md](configuration.md) — the full settings reference
