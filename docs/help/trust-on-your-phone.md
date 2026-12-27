<!-- help
group: system
order: 8
summary: The dashboard's certificate comes from an authority this installation made for itself. Trust it once on a phone, and passkeys, app lock, the installed app and push alerts work there.
keywords: certificate, https, tls, trust, phone, iphone, ipad, android, local ca, certificate authority, warning, not secure, not private, passkey, app lock, install the app, push
-->

# Trust this dashboard on your phone

Balance serves its dashboard over HTTPS on your network, with a certificate from a certificate authority the installation made for itself. Your phone does not know that authority, so the first visit shows a warning — and until the phone trusts it, the things that need a connection the browser trusts do not work there: passkeys and app lock, installing Balance as an app, and push alerts.

You trust the authority once per device. It can vouch only for this box's own names and addresses, so trusting it does not let it vouch for any other site.

## Open the dashboard by its name {#by-its-name}

Use the name the dashboard is on — `https://<name>:3000`, often the box's own name followed by `.local` — and not its number address. A certificate covers both, but a passkey never works on an address, so app lock would fail there even with the authority trusted. The name is in the closing lines of the installer.

## Get the authority onto the phone {#get-the-certificate}

Open `https://<name>:3000/balance-local-ca.crt` on the phone. The browser warns once more, because the authority is not trusted yet.

Before you trust it, check that it is the one your box made: its SHA-256 fingerprint is in the installer's log, and `sudo balance-local-tls fingerprint --dir /etc/balance/tls` prints it on the box. The two must match to the last character.

## iPhone and iPad {#iphone-and-ipad}

1. Open the file in Safari and allow the configuration profile.
2. In the phone's Settings app, install it under General → VPN & Device Management.
3. Then switch it on under General → About → Certificate Trust Settings.

The third step is the one that is easy to miss: installed but not switched on, the authority is not trusted, and the warning stays.

## Android {#android}

In the phone's Settings app, go to Security (on some phones Security & privacy) → Encryption & credentials → Install a certificate → CA certificate, and pick the file. Chrome on Android trusts an authority installed this way for websites.

## When it worked {#when-it-worked}

`https://<name>:3000` opens without a warning. App lock can be switched on — see [Signing in and staying safe](security.md#setting-app-lock) — and Balance can be installed as an app. Nothing else changes.

A computer is trusted the same way, with steps of its own per system and browser; they are in [Exposing Balance](../self-hosting/expose.md), with what to do when the name changes. A new authority, made for a new name, has to be trusted again on every device.
