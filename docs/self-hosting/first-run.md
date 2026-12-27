# First run — the setup wizard

Balance is single-user: the first person to open the dashboard creates *the* account. This page
walks through the three wizard steps and what to do right after.

> **Finish the wizard immediately after installing.** The dashboard listens on your LAN
> (`0.0.0.0:3000` by default) and the setup endpoints require no authentication until setup is
> complete — anyone who can reach port 3000 before you finish can claim the instance. Install,
> then set up, in one sitting. (A hosted Balance is set up from its welcome link only: its setup
> token, in the link, is what opens the wizard until setup is finished, #2467, #2628; without the link,
> or past the link's end, the page asks for a new one instead of showing the wizard, #2623.) The connection is HTTPS with the installation's own authority,
> which your browser does not trust yet: compare the certificate's authority with the fingerprint
> in the installer's log (`sudo balance-local-tls fingerprint --dir /etc/balance/tls` prints it)
> before you type a password, and set up over a trusted LAN ([expose.md](expose.md), "Trust the
> local CA").

Open `https://<name>:3000` — the address in the installer's closing box (its QR code opens it on
your phone). Any path shows the wizard until setup is complete — there is no special setup URL.

## Step 1 — account

Choose a username (3–64 characters; the sign-in compares it exactly, capitals included, so the
form keeps a phone keyboard from capitalising it) and a password of **at least 12 characters** (no
composition rules; a passphrase works well). Setup also refuses a common or leaked password, and
your username or the word "balance" give or take capitals, digits and punctuation; the message
says which. Passwords are stored as Argon2id hashes.

## Step 2 — two-factor authentication

TOTP two-factor is **mandatory** — the wizard cannot be skipped past it, and an account does
not count as set up until the first code is verified. Scan the QR code with any TOTP
authenticator app (standard 6-digit, 30-second codes — Aegis, Ente Auth, Google Authenticator,
1Password, etc.), or copy the manual secret, then enter the first code.

The moment that first code verifies, setup is complete and you are signed in — the setup
endpoints answer `409` from then on.

Passkeys cannot be enrolled during setup; you can add one later (see below).

> If you close the browser at this step and start over, submitting step 1 again generates a
> **new** TOTP secret — delete the stale entry from your authenticator app and scan the new QR,
> or the codes will never match. Step 1 then asks for the password you chose the first time: the
> account exists from step 1 on, and the wizard only restarts for its own password.

## Step 3 — recovery codes

The final screen shows your **10 recovery codes exactly once** (format `xxxxx-xxxxx`), with a
button that downloads them as `balance-recovery-codes.txt`. Each code replaces a TOTP code at
login exactly once.

**Save them before leaving this screen.** Your account already exists at this point (step 2
completed it), so this screen cannot be reached again, and these codes are never shown again. A
reload, a closed tab or the back button from here, or from the recovery key after it, asks first
(Safari on a phone does not ask). The country and time zone of step 1 are saved by then: they are
written the moment the first code verifies.
Later, **Recovery codes** in the account menu shows how many are left and, after your password and
an authenticator code, makes a new set that replaces them. Store them somewhere that survives
losing your phone: a password manager, or printed on paper. If both the authenticator and the
codes are ever gone, recovery means shell access to the host (see [locked-out.md](locked-out.md)).

## After the wizard

You land on an empty dashboard with an onboarding checklist. There are two main ways to get
transactions in (plus manual accounts with hand-entered transactions, for cash and the like):

- **Connect your bank** (EU/EEA + UK, via PSD2 AIS) — one-time Enable Banking setup, then link
  accounts. Follow [enable-banking.md](enable-banking.md).
- **Connect your bank** (US and Canada) — your own SimpleFIN Bridge subscription and one setup
  token. Follow [simplefin.md](simplefin.md); the first sync starts when you connect.
- **Import bank statements** by file — no bank connection needed; see
  [import-statements.md](import-statements.md) for what formats actually work.

**The first sync does not start by itself.** After connecting a bank, trigger a sync manually —
it lives in the account menu (top right), the mobile header, and the command palette. The
background scheduler syncs every 6 hours (configurable), but its *first* run is one full
interval after backend startup, so a fresh install that just waits will see an empty dashboard
for hours.

## Sessions, in numbers

Logging in sets an `HttpOnly`, `SameSite=Strict` session cookie. Sessions last at most 30 days,
and expire after 7 days of inactivity. Five failed login attempts lock the account for
15 minutes (the login form will say so). All of these are configurable — see [configuration.md](configuration.md).

## Adding a passkey (optional)

After setup you can register a passkey (Face ID / Touch ID / security key) under
**Settings → Security → App lock**. A registered passkey is a full sign-in method of its own on
the login screen.

Three requirements, all browser policy: WebAuthn only exists in a **secure context** —
`https://` with a certificate the browser trusts, or `http://localhost` — so install the local
authority on the device first (a browser refuses passkeys on a certificate error); the
relying-party ID must be a **domain name** — an IP address is never a valid RP ID, so open the
dashboard by its name (`https://<name>:3000`), not by address; and when the app runs behind a
reverse proxy on its own domain, the proxy must be in `TRUSTED_PROXY_IPS` and send the name it
serves, while `WEBAUTHN_RP_ID` and `WEBAUTHN_ORIGIN` stay empty. Details in [expose.md](expose.md).

## Further reading

- [enable-banking.md](enable-banking.md) — connect your bank (Europe and the UK)
- [simplefin.md](simplefin.md) — connect your bank (US and Canada)
- [backup-and-recovery.md](backup-and-recovery.md) — set up backups **now**, not after the
  first incident; your recovery codes and `SECRET_KEY` are part of that story
- [expose.md](expose.md) — HTTPS, passkeys and remote access
- [locked-out.md](locked-out.md) — every way back in when 2FA or the password is lost
