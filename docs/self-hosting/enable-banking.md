# Enable Banking — Setup Guide

This guide walks you through creating an Enable Banking developer account and linking
your first bank to Balance.

---

## What is Enable Banking?

[Enable Banking](https://enablebanking.com) is a PSD2 AIS aggregator (Account
Information Service). Through a single API it provides access to account data at
hundreds of European banks, without requiring you to obtain PSD2 licences yourself.

- **AIS only** — read-only access to accounts and transactions. Balance has no payment
  licence and can never move your money.
- **Free developer tier** — sufficient for personal use; check
  [enablebanking.com](https://enablebanking.com) for current limits.
- **Your own RSA key** authenticates every API request: Balance signs short-lived JWTs
  with the private key, and Enable Banking verifies them against the certificate you
  upload to their Control Panel. (No mutual TLS is involved — the "certificate" is a
  signing identity.)

---

## Step 1 — Create a developer account

1. Go to <https://enablebanking.com> and click **Sign up**.
2. Choose **Developer account** and fill in your details.
3. Confirm your email address via the verification email.
4. Log in to the **Control Panel** (<https://enablebanking.com/sign-in/>).

---

## Step 2 — Create a production application and activate it

1. In the Control Panel go to **Applications → New application**.
2. Give the application a name (e.g. `Balance`) and choose the **Production**
   environment — Sandbox applications only reach test banks.
3. Click **Create** and note the generated **Application ID** (UUID format).
   This is your `ENABLE_BANKING_APP_ID`.

A new production application starts in **restricted mode**: on the application's page,
use **Activate by linking accounts** and link your **own** bank accounts there. This is a
required portal step — only accounts linked there are accessible to Balance, so do it
*before* linking the bank inside Balance. Data retrieval stays limited to those accounts,
which is exactly right for self-hosting. (The unrestricted mode, which involves Enable
Banking's manual review and KYC, is for companies serving third parties.)

---

## Step 3 — Generate a key pair; certificate to Enable Banking, private key to Balance

Balance needs the **private key**; Enable Banking needs the matching **certificate**.

The portal can generate the key pair for you during application registration ("generate in
the browser" — a `.pem` downloads once; **that file is your private key**, keep it and skip
to "Give Balance the private key" below). Or generate your own pair:

### Generate the pair (anywhere, e.g. your laptop)

```bash
openssl req -x509 -newkey rsa:2048 \
  -keyout key.pem \
  -out  cert.pem \
  -days 3650 -nodes \
  -subj '/CN=balance'
```

### Upload the certificate in the Control Panel

1. Go to **Applications → your application → Certificates → Add certificate**.
2. Paste the contents of `cert.pem` (including the `-----BEGIN CERTIFICATE-----`
   header) and click **Save**.

### Give Balance the private key

The recommended path is the in-app upload: **Settings → Enable Banking**, drop
`key.pem` on the certificate field ("PEM with private key"). Balance validates the
key — an RSA key of at least 2048 bits, as the command above makes; one copied into place by hand
that is shorter is not used — stores it as `backend/data/certs/balance.pem` with `0600`
permissions, and updates the configuration — nothing else to do. A file it refuses is not stored,
and the field says why: no private key in it, a key it cannot read (damaged, or protected with a
password), a key that is not RSA, or an RSA key shorter than 2048 bits. The key it replaces stays
beside it as
`balance.pem.prev-<stamp>` (the newest three are kept), so a wrong file can be put back by hand:
copy it over `balance.pem` and restart the backend.

Manual alternative (host shell):

```bash
sudo install -o balance -g balance -m 0600 key.pem /opt/balance/backend/data/certs/balance.pem
```

Afterwards, delete any stray copies of `key.pem` — it is the secret that grants
read access to your bank data. (Key files — `*.pem`, `*.key` and friends — under
`backend/data/certs/` are gitignored.)

> A missing key does **not** fail startup — Balance tolerates it until you upload one.
> The failure shows up at the first **Link bank** attempt instead. The quickest check is the
> third step of **Settings → Enable Banking**, *The certificate that belongs to that app ID*: a
> tick with the file name and **Replace** when the key is there, the empty drop field "Drop your
> .pem here" when it is not.

---

## Step 4 — Whitelist the redirect URL

Enable Banking redirects you back to a callback URL after bank authorisation.
This URL must be registered exactly in your application.

1. Go to **Applications → your application → Redirect URLs → Add redirect URL**.
2. Add the URL of your installation:

```text
https://<your-domain>/api/v1/sync/callback
```

**It has to be `https` on a domain name.** Enable Banking registers https redirect addresses,
and https needs a certificate, which is issued to a name — never to an IP address. So
`http://192.0.2.10:3000/…`, which is a perfectly good way to open Balance at home, cannot be the
address you register here. What a name takes — DNS, a reverse proxy in front of the box, a
certificate that renews itself — is one page: [Exposing Balance](expose.md), and the in-app help
page *Giving Balance a name*. The settings screen puts one line under the address field while the
beginning is `http` or an IP address, for the same reason.

> The callback goes through the **frontend origin** — the address the proxy answers on, which
> forwards to the dashboard on `:3000` and from there to the loopback backend. The backend listens
> on the loopback address only, so the address never carries `:8000`.
>
> **Upgrading from an older install?** Earlier versions used `:8000` for the callback. After
> updating, change the redirect URL here (and in **Settings → Enable Banking**, which edits
> `ENABLE_BANKING_REDIRECT_URL` in `backend/.env`) to the `https://<your-domain>` form, or bank
> linking will fail. The installer migrates the `.env` default automatically; this Enable Banking Control
> Panel entry must be updated by hand because it lives in your Enable Banking account.
>
> `http://localhost:3000/api/v1/sync/callback` is what a fresh install stores until you save an
> address; it is only good for a browser on the machine itself.

---

## Step 5 — Configure Balance

Everything lives in **Settings → Enable Banking**, as three steps: the app ID, the address
(you type the beginning — `https://<your-domain>` — and the fixed tail is already in the field;
**Copy** puts the whole thing on the clipboard for the Control Panel), and the private key, which
is saved the moment you choose the file. Changes saved there apply immediately — no restart
needed.

The `.env` alternative, if you prefer configuring on the host
(restart the backend afterwards — `sudo systemctl restart balance.service`):

```dotenv
ENABLE_BANKING_APP_ID=xxxxxxxx-xxxx-xxxx-xxxx-xxxxxxxxxxxx
ENABLE_BANKING_CERT_PATH=/opt/balance/backend/data/certs/balance.pem
ENABLE_BANKING_REDIRECT_URL=https://<your-domain>/api/v1/sync/callback
```

---

## Step 6 — Link your first bank

1. Open the accounts panel on Balance's dashboard.
2. Click **Link account** at its foot; the **Link bank** dialog opens.
3. Pick the country (all EEA countries plus the UK) and search for your bank.
4. Click **Link** — you are redirected to your bank to grant consent (the PSD2 flow).
5. After consent you are returned to Balance and the bank appears in the accounts panel under
   **Bank links**, as a card of its own.

A phone lists the links under **Settings → Bank connections**, but cannot add one: link a bank
from a larger screen.

**The first sync does not start by itself.** Trigger it from the account menu (top
right) — see [first-run.md](first-run.md) for the places the sync button lives. After
that, the background scheduler syncs every 6 hours by default.

---

## Step 7 — Verify the connection

The dashboard's accounts panel shows each linked bank as a card: its name with **Active** or
**Restore needed**, the number of linked accounts and the date its access lasts until, and a
**Refresh all** button (**Restore** when a link needs it). Each account row has its own access date,
and its row menu holds **Refresh link** (or **Restore link**) and **Unlink**. On a phone,
**Settings → Bank connections** lists the same links, with **Reconnect** and **Disconnect**. The
manual **Sync** action is in the account menu (top right), and the last-sync time under
**Settings → System**.

**Unlink** revokes the consent at Enable Banking and removes the connection locally
(if the consent was already expired at the bank, that's fine — Balance tolerates it).
Linking multiple banks is fully supported: each bank is its own session with its own
expiry.

---

## Consent validity and renewal

Balance asks each bank for the **longest consent it grants** — `maximum_consent_validity`
from the bank list, 90 days for most Dutch banks, 180 for Rabobank — and **90 days** when the
bank does not say; the bank decides what it actually grants, and that granted end date is what
Balance tracks. There is no automatic renewal — PSD2 requires you to re-authorise at the bank.

- The dashboard's accounts panel shows each bank as **Active** or **Restore needed**, with the
  date its access lasts until; an account row turns to the warning colour, with an alert mark,
  inside 35 days of its end date.
- On the host, `curl -s http://127.0.0.1:8000/health` exposes
  `sync.days_until_expiry`, which the external monitoring recipe watches
  ([../ops/uptime-monitoring.md](../ops/uptime-monitoring.md)).
- To renew, click **Refresh all** on the bank's card (**Restore** when a link has lapsed or
  broken), or **Refresh link** in an account row's menu, and walk the same consent flow; the old
  session is superseded automatically. Renewing before the end date works the same way.

---

## Troubleshooting

| Symptom | Cause | Solution |
|---------|-------|----------|
| The certificate step of Settings → Enable Banking shows the empty "Drop your .pem here" field, not a tick with the file name, or the first Link bank fails with a file error | The private key was never installed | Upload `key.pem` in **Settings → Enable Banking** (or install it manually as in Step 3) |
| `401 Unauthorized` when linking | The certificate in the Control Panel doesn't match the private key in Balance | Re-upload `cert.pem` in the portal; verify the pair matches: `openssl x509 -noout -modulus -in cert.pem` vs `openssl rsa -noout -modulus -in key.pem` |
| Redirect URL mismatch | The URL in Balance does not exactly match the registered URL | Copy it verbatim between **Settings → Enable Banking** and the Control Panel |
| File permission error on startup | The key file is not `0600` (a wrong *owner* passes startup and fails at the first link/sync instead) | `sudo chown balance:balance /opt/balance/backend/data/certs/balance.pem && sudo chmod 0600 /opt/balance/backend/data/certs/balance.pem` |
| Bank not in the list | Bank not (yet) supported by Enable Banking | Check <https://enablebanking.com/open-banking-apis> for up-to-date coverage |
| Bank linked but shows 0 accounts | Usually: the accounts were never activated in the Enable Banking portal (**Activate by linking accounts** — Step 2); some banks also deliver the list late | Activate the accounts in the portal, then trigger a sync (a sync re-checks sessions that returned no accounts) or use **Refresh all** on the bank's card |
| A bank's card says **Restore needed** | The consent lapsed or was revoked, or the bank delivered no usable account under it | **Restore** on that card in the dashboard's accounts panel |
| `ASPSP_TIMEOUT` or `ASPSP_RATE_LIMIT_EXCEEDED` | Bank temporarily unavailable | Temporary bank errors (HTTP 429/5xx and network failures) are retried up to 3 times with backoff; other errors, and a sync run that still fails, wait for the next scheduled sync (or trigger one manually) |
| Transactions missing or duplicated | Sync interrupted | Use **Reload transactions** (or **Full reset + reload**) on the affected account in the dashboard's accounts panel |

---

## Further reading

- [first-run.md](first-run.md) — where the sync trigger lives; what happens after linking
- [import-statements.md](import-statements.md) — the no-bank-connection alternative
- [Enable Banking API reference](../enable-banking-api.md) — full AIS documentation
  for developers
- [Enable Banking Control Panel](https://enablebanking.com/sign-in/)
- [Enable Banking ASPSP coverage](https://enablebanking.com/open-banking-apis)
