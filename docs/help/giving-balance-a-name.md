<!-- help
group: system
order: 7
summary: Enable Banking wants the redirect address to be https on a name, and https does not work on an IP address. What a name takes: DNS, a reverse proxy, a certificate that renews itself, and the same address registered on their side.
keywords: name, domain, https, certificate, tls, reverse proxy, dns, redirect url, ip address, enable banking, callback, caddy, nginx, let's encrypt, dns-01
-->

# Giving Balance a name

**Settings → Enable Banking** asks for one address that has to be the same on both sides: the one your browser comes back to after you have logged in at your bank. Its tail is fixed — `/api/v1/sync/callback` — and only the beginning is yours. When that beginning is an `http://` address or an IP address, the screen puts one line under the field:

> Enable Banking wants https on a name. An IP address cannot do that.

This page is the rest of that sentence. It is an afternoon's work, once, and nothing on the settings screen should have to carry it.

## Why https, and why not an IP address

Enable Banking registers redirect addresses that use `https`. And `https` needs a certificate, and a certificate is issued to a **name** — `balance.example.com` — never to a number. So an address like `http://192.0.2.10:3000`, which is a perfectly good way to open Balance at home, cannot be the address you register there.

Their second requirement is exactness: the address you save in Balance must match, character for character, one of the addresses registered under your application in the Enable Banking Control Panel. **Copy** on the settings screen exists so that you never type it twice.

## A name

You need a name that points at the machine Balance runs on. Two ways in:

- **A domain you own**, or a subdomain of one — `balance.yourname.nl` — with an A record (IPv4) or AAAA record (IPv6) at your DNS provider pointing at your machine's address.
- **Only at home.** A name does not have to be reachable from the internet to carry a valid certificate. A subdomain whose A record points at an address on your own network still resolves there, and a certificate for it can be issued through a DNS challenge (DNS-01), which proves you control the name rather than the machine. Caddy and certbot both support this with most DNS providers.

## A reverse proxy in front

Balance itself serves `https` on port 3000, with a certificate from an authority the installation made for itself — trusted only on the devices where you installed that authority ([Trust this dashboard on your phone](trust-on-your-phone.md)). A name every browser accepts without that step needs a certificate from a public authority: something has to answer on `https://<name>` and hand the request on — a reverse proxy, on the same machine or another one. [Exposing Balance](../self-hosting/expose.md) has the minimal Caddy and nginx examples and the two headers the proxy must send.

The test that it works, before you touch Enable Banking: open `https://<name>/api/v1/sync/callback` in a browser. Balance answers on that path — you are not expected to read what it says, only to see that it is Balance answering and not the proxy's own error page.

## The certificate, and renewing it

A certificate from Let's Encrypt lasts ninety days. Caddy renews it by itself; with nginx, certbot installs a timer that does the same. Either way, set it up once and never think about it again — a certificate that lapsed is the one failure on this list that arrives months later, on a day you changed nothing.

## Register it on their side

In the Enable Banking Control Panel, under your application, add the redirect address exactly as the settings screen shows it — beginning and fixed tail together. Then save the same address in Balance. The [Enable Banking setup guide](../self-hosting/enable-banking.md) walks through the Control Panel step by step.

## When it is not right

Two ways it shows:

- **The redirect runs into a wall.** You log in at your bank, and the way back lands on the proxy's error page, or on nothing. The address on their side and the address the proxy answers on are not the same string.
- **The key test says so.** On the settings screen, **Test the key** asks Enable Banking for its list of banks and nothing else. An answer that names the redirect address is on [Errors and their codes](errors.md#setting-eb), each with what to do.

Back on **Settings → Enable Banking**, the line under the field disappears the moment the beginning is `https://` on a name. That is the whole check.
