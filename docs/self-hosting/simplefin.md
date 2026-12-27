# SimpleFIN Bridge — Setup Guide (US and Canada)

Balance reads banks in the United States and Canada through
[SimpleFIN Bridge](https://beta-bridge.simplefin.org/), with a subscription of your own. This
guide takes you from nothing to a first sync. For banks in Europe and the UK, see
[enable-banking.md](enable-banking.md); everywhere else, [import statements](import-statements.md).

---

## What SimpleFIN Bridge is, and what it is not

- **Your own subscription.** SimpleFIN Bridge is a paid service: **$1.50 a month or $15 a year,
  plus tax**, for up to 25 institutions and 25 apps. Balance holds no SimpleFIN account, takes no
  share of the fee and is never an intermediary: the subscription is between you and SimpleFIN.
- **Read-only.** The protocol has accounts, balances and transactions, and nothing that moves
  money.
- **US and Canadian banks**, through MX, which SimpleFIN Bridge uses to reach the banks. Your bank
  passwords are entered at SimpleFIN Bridge, never in Balance.
- **Limits.** SimpleFIN expects at most 24 requests a day and answers at most 90 days per request.
  Balance stays well under that: see [How Balance syncs](#how-balance-syncs).

---

## Step 1 — Take a subscription and add your banks

1. Go to <https://beta-bridge.simplefin.org/> and sign up.
2. Add each bank you want Balance to read. SimpleFIN Bridge signs in to the bank with you.

## Step 2 — Create a setup token

1. At SimpleFIN Bridge, create a new setup token for Balance
   (<https://bridge.simplefin.org/simplefin/create> takes you there).
2. Copy the token. **It works once**: Balance exchanges it for an access of its own the moment you
   connect, and after that the token no longer works for anyone.

## Step 3 — Paste it into Balance

1. In Balance, open **Settings → SimpleFIN Bridge**.
2. Paste the token into step 3 and press **Connect**.
3. The first sync starts at once. The accounts appear under their institutions, and the header's
   sync row shows the progress.

If Balance says the token **may have leaked**, SimpleFIN refused it: it had been claimed already
or does not exist. If you did not claim it yourself, someone else may have. Disable that token at
SimpleFIN Bridge, create a new one and connect again.

---

## How Balance syncs

- **Every six hours, at a minute chosen once** when you connected — SimpleFIN's own advice, so not
  every app asks at the same second. **Sync now**, on the SimpleFIN page or in the header, asks at
  once.
- **One sync at a time.** A SimpleFIN sync and an Enable Banking sync share one slot; the second
  waits for the next turn.
- **The first sync reads back as far as the bank goes**, 90 days per request, a few requests per
  sync, until five older windows in a row come back empty (450 days, more than a year, so a quiet
  quarter does not end it, #2754) or the history setting under Settings → Sync & matching ends it.
  SimpleFIN documents no history limit of its own; it varies per bank. A history an older version
  ended at its first empty window is read on once, on the next sync. Later syncs ask from the last
  one's end minus five days.
- **Balance counts its requests** and stops at 20 in any 24 hours, below SimpleFIN's 24. The page
  shows how many were used.
- **Errors from the bridge are shown** on the SimpleFIN page, cleaned of anything that looks like a
  credential. A bank that needs you to sign in again at SimpleFIN Bridge says so on its accounts.

Accounts, balances and transactions land exactly as bank data from Enable Banking does: the same
check recognizes a booking that also arrived by statement or by hand, and a transfer between two of
your own accounts is marked as one, also when the accounts carry no IBAN.

---

## What Balance stores, and where

| What | Where | How |
|---|---|---|
| The access URL SimpleFIN answers the token with (it carries a user and password) | the database, table `app_settings`, row `simplefin.access_url` | encrypted with a key derived from `SECRET_KEY`; re-encrypted by the key rotation tool |
| When you connected, the sync's minute, the requests of the last day, the bridge's last errors, which account is which | `app_settings`, row `simplefin.state` | plain JSON; nothing secret |
| Accounts, balances, transactions | the usual tables | like every synced account |

The access URL never appears in a log line, an API response, the JSON data export or the demo. The
setup token is not stored at all.

---

## Revoking access

1. In Balance, **Settings → SimpleFIN Bridge → Disconnect**. Balance forgets the access and stops
   syncing. Your accounts and transactions stay.
2. **At SimpleFIN Bridge, disable the access you gave Balance.** Disconnecting in Balance does not
   do that for you: the access stays valid at SimpleFIN until you revoke it there.

If SimpleFIN refuses the access (you revoked it there first, or it was disabled), Balance stops
syncing and says so on the SimpleFIN page. Disconnect, create a new setup token and connect again.

---

## Troubleshooting

| What you see | What it means |
|---|---|
| *This is not a setup token* | Part of the token is missing. Copy the whole token again. |
| *…it may have leaked* | The token was claimed before. Disable it at SimpleFIN Bridge and create a new one. |
| *Balance does not connect to the address in this token* | The token does not lead to SimpleFIN Bridge over https. Balance speaks to SimpleFIN Bridge's own two hosts only (beta-bridge.simplefin.org and bridge.simplefin.org): create the token there. |
| *SimpleFIN refused access* | The access was revoked or disabled at SimpleFIN Bridge. Connect again with a new token. |
| *SimpleFIN's daily limit is reached* | Balance used its 20 requests of the last 24 hours. The page says when the next one is allowed. |
| *SimpleFIN Bridge asks for payment* | The subscription lapsed. Renew it; the next sync continues. |
| A bank's accounts carry *sign in to this bank again* | SimpleFIN lost the bank login. Sign in to that bank again at SimpleFIN Bridge. |
