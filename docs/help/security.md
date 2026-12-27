<!-- help
group: system
order: 40
summary: One account, a password and a second factor, sessions that expire twice over, and the two ways back in if you lose something.
keywords: security, password, 2fa, two factor, totp, authenticator, recovery codes, session, timeout, app lock, passkey, webauthn, api key, locked out, reverse proxy, trusted proxy, x-forwarded, secure cookie, rp id
-->

# Signing in and staying safe

Balance holds one account — yours. There is no sharing, no second user and no invitation flow, which removes a whole class of things that can go wrong and leaves a smaller set worth understanding.

## Password and second factor

Setting up asks for both at once:

> Secure your dashboard with a password and two-factor authentication.

The password has a floor of **12 characters**, not counting spaces around it, and a ceiling of 256. Setting it up and changing it also refuse a common or leaked password, and your username or the word *balance* give or take capitals, digits and punctuation; the message says which. The second factor is an authenticator app — scan the code, or type the key.

Signing in is then two steps: password, then the six-digit code. Where a passkey is registered for the account, the second step also offers **Confirm with passkey**: the device checks your face, fingerprint or PIN in place of the code, which is the same two factors in one gesture. **Sign in with passkey** on the first step skips the password as well.

:::key The recovery codes are the whole safety net

At the end of setup Balance shows a set of recovery codes, once:

> Store these codes somewhere safe. Each code works once and this is the last time you'll see them.

**Each code works once**, and Balance cannot show them again — they are not stored in a form it can read back. A lost phone with no recovery code means getting back in through the machine itself, which is possible but is an operator job rather than a login.

Put them somewhere that is not the phone with the authenticator on it. **Copy codes** puts them on the clipboard for a password manager; **Download codes** writes them to a file. Where the browser refuses to copy, the button says **Copy failed**: select the codes and copy them by hand, or download them.

**Recovery codes** in the account menu, beside Change password, tells you how many of the set are left — a count, never the codes — and issues a **new set** when you have used a few or lost the list. A new set asks for your password and the code from your authenticator app; the old codes stop working the moment the new ones exist, and the new ones are shown once, with the same Copy and Download.

:::

### A new phone {#two-step-verification}

**Two-step verification**, in the same menu beside Recovery codes, enrolls a new authenticator app without a script on the server. It asks for your password and the code from the current app — or a recovery code, when the old phone is gone — and then shows a new QR code and its key, like setup did. The current app keeps working until the first code from the new one is right, so you are never locked out between scanning and confirming; the new key is good for ten minutes, after which the panel asks you to start again. Your recovery codes and passkeys stay as they are.

## When sign-in refuses

One message is a hint rather than a complaint:

> That combination doesn't match. Check the username first — capitals count in the password.

Repeated wrong two-factor codes at sign-in, or repeated failures in **Change password**, pause the account for a while:

> Account temporarily locked after too many attempts.

Wrong passwords from one place pause that place alone:

> Too many attempts. Please wait and try again.

Both end by themselves; waiting is the answer, and there is nothing to clear.

## How long you stay signed in

Two clocks, and whichever runs out first ends the session:

- **Idle** — a week without using it, by default.
- **Absolute** — thirty days, by default, from signing in. A passkey unlock, or confirming with your password and code, starts them again.

Both are configurable on this machine; the absolute one never exceeds thirty days. See the [Configuration reference](../self-hosting/configuration.md) for the keys.

Signing out ends the session immediately, and you can end **all** sessions at once under [Devices and sessions](#setting-sessions). The sign-in screen names a sign-out the server did not confirm; that session may live on until it expires.

## Devices and sessions {#setting-sessions}

Where you are signed in, one row per device:

> Where you are signed in. Sign out a device you don't recognize.

A device is named by what its browser says about itself — *Safari on iPhone*, *Chrome on Windows* — with its network underneath and how many times it signed in; the row you are reading from stands first, says *this device*, and shows since when. It is this sign-in alone: a second Mac with Safari at home has its own row and *Sign out*. Other sign-ins from one device share a row, and a browser that says nothing about itself is one row, *Unknown browser*. One clock per row: when the device was last seen. Nothing here names a person or shows the address.

**Sign out at the end of a row signs that device out** — every sign-in on the row. It is out the moment it next asks for anything; your other devices stay signed in. This device has no such button: to sign out here, use *Sign out* in the account menu.

**Sign out everywhere**, at the top, is the one for a lost phone: every device on this account is signed out, this one too, and you land on the sign-in screen. It then asks your password and an authenticator code. Every passkey goes too, because a passkey signs in on its own and the lost phone may hold one; add yours again under [App lock](#setting-app-lock), which switches off here. Change your password afterwards too, since a session is not a password; a new one asks the same two, removes the passkeys and switches the lock off here. Both also switch every [API key](#setting-api-keys) off: a key lets a script in without a password or code. Unconfirmed by the server, it signs nothing out, and says so.

A new authenticator app or a passkey added or deleted leaves other devices signed in; that screen offers **Sign out other devices**, which keeps this one, your passkeys and your API keys.

The account menu carries a row to this page.

## App lock, on a phone {#setting-app-lock}

A separate, local lock for the device in your hand:

> Lock the app locally with a passkey.

It is not a second password. It is a face, a fingerprint or a PIN, checked by the device or a security key, before Balance draws anything:

> Session lifetime can be longer while this local lock keeps your dashboard private when reopening the app.

That is the trade: a long session, without an unlocked dashboard for whoever picks up the phone.

It needs a browser with passkey support:

> This browser does not support WebAuthn passkeys. Use a modern mobile browser or Safari/Chrome with biometrics.

Behind a proxy on another machine, passkeys are added through your own domain only.

It is per-device, and it does not replace signing in — it sits in front of an existing session. The passkey may be the device's own or a separate one — a security key on USB or NFC, or a phone through a QR code — and the lock asks for the one added in this browser.

**Switching it on asks for your password and the code from your authenticator app first.** A passkey opens the app on its own, without either of them, so adding one is guarded like a new set of recovery codes: an open session alone is not enough. Each code works once — if you just used one, wait for the next.

**Every passkey the account has is listed under the switch,** one row each, once there is one: whether the authenticator called it a synced passkey or one bound to a single device, when it was added, and when it last unlocked the app. No names — a passkey does not carry one. The row this browser unlocks with says *this device*. The thin cross at the end of a row deletes that one passkey, after your password and the code from your authenticator app; delete the one marked *this device* and the lock switches off in this browser, because nothing here could open it any more. Deleting a lost phone's passkey from another device does not open that phone: its lock stays shut, and once the account has no passkey left, the lock screen says so and offers only to sign out. The phone is still signed in behind it, so sign it out under [Devices and sessions](#setting-sessions) too. **Reset & try again** is the other thing, and it is deliberately blunter: it deletes every passkey at once, on every device. It appears only after switching the lock on has failed; it says what will go and asks for your password and the code from your authenticator app before anything does, and then opens the panel that adds a passkey again, which wants the next code.

**A failed attempt deletes nothing.** Where the browser reports that this device already holds one of the account's passkeys — after the lock was switched off and on again, or where a synced passkey arrived from another device — the app says so, rather than that it failed:

> This device already has a passkey for your account. Delete it under Settings → App lock, then add it again.

## API keys {#setting-api-keys}

For scripts and home automation:

> Manage named API keys for external access (scripts, home automation, etc.).

**A key is shown once.**

> Save this key — it won't be visible again after closing.

**Deleting one breaks whatever used it, immediately.**

> {name} stops working immediately. A new key is a different secret, so anything still using this one stays broken.

A key is a way past the password and the second factor, because a script cannot type a six-digit code. Treat it like a password: one per thing that uses it, so revoking one does not break the others.

That is also why **creating one asks for your password and the code from your authenticator app first,** the way adding a passkey does: a key lets a script in without either of them, so an open session alone is not enough to make one. Keys are made here only: a script cannot make one, not even with a key of its own.

**Sign out everywhere and a new password switch every key off,** and so does the 2FA reset on the server. The keys stay in the list, dimmed and marked *Revoked*, so you can see which scripts need a new one. A revoked key keeps its name until you delete it: delete it first if the new key should carry the same name.

## What this box can talk to {#setting-integrations}

The bank is the connection Balance needs. It is not the only address in the code, and **Settings → External services** is the whole list:

> Which external APIs Balance calls, and what leaves your server.

It is a catalog of what the code can reach, not a record of what it has reached: every entry is listed, on or off.

| Service | What it is for | What leaves this machine |
|---|---|---|
| **Enable Banking** | the bank link | your consent at the bank; the accounts and transactions come back the other way |
| **Enable Banking (bank logos)** | a linked bank's logo beside its accounts | which bank you use — asked by your browser |
| **SimpleFIN Bridge** | the bank link in the US and Canada | the setup token once, then the access it gave — kept encrypted here — with each read; accounts and transactions come back the other way |
| **European Central Bank** | the daily euro reference rates | nothing; it downloads a public file |
| **CoinGecko** | crypto prices, for valuation | coin identifiers |
| **Blockstream** | the balance of a Bitcoin wallet | your public BTC address |
| **Etherscan** | the balance of an Ethereum wallet | your public ETH address |
| **CARTO (map tiles)** | the map around a transaction's place | the map area being drawn — asked by your browser |
| **Anthropic (category proposals)** | a proposed category for a counterparty Balance is unsure about — only if you switch it on | a counterparty's name and one description line, a name written as initials and a surname as a code (a first name on its own goes as written); account numbers, dates, amounts and long numbers are taken out of the line |
| **AI provider (assistant)** | the copilot's reading of your questions, its conversation, its digest and why a finding on Insights stood out — only with a provider you choose | your question and the conversation, your category and account names, the totals worked out here, a short summary of this month and up to 30 facts it remembers about you; for a finding on Insights, a trip abroad as its country, days and number of payments, never its dates; single transactions only if you let it read them |
| **GitHub (updates)** | whether a newer release is out, and the download when you update | the version this install runs |
| **jsDelivr (API reference)** | the script behind the API reference page, when this install holds no copy of its own | nothing; your browser downloads a public file |
| **Mail server (SMTP)** | e-mail alerts and scheduled reports, through the server you set | the alert or the report, to the addresses you set |
| **Notification channels** | alerts and the copilot's digest to Discord, Telegram, Slack, Pushover, Gotify, e-mail or any other address you add | the alert's title and text |
| **Web push** | push alerts to a browser or phone you switched them on in | the alert, sealed for your device |
| **Off-site backup** | a copy of the day's database snapshot on another machine, set up by the operator | the whole database, encrypted before it leaves |
| **Report renderer (hosted)** | prints a hosted installation's PDFs; a self-hosted one never calls it | the finished report, or for a scheduled report its data, the names it leaves out included |

Open a row and it shows the host it calls, what triggers the call, what it sends, and whether a key is involved. Balance states the ones people worry about plainly enough to be worth repeating. On the exchange rates:

> Nothing — downloads a public daily rates file.

And on a crypto wallet, which is the one place a permanent identifier of yours leaves this machine:

> Your public BTC address(es). A balance read only.

An address is not like a coin name. Coin prices are asked for with a fixed list — bitcoin and
ethereum, the same request from every install — so that call says only that somebody wanted a
price. An address is yours, it stays yours, and everything that wallet ever does hangs off it.
Balance only sends one if you add a wallet to watch.

And on the map, one of three entries your browser calls rather than the server, with the bank logos and the API reference's script:

> The map area around a transaction's place, at street level — so it says where you paid. Your browser asks, not the server.

Where a city is comes from Balance's own table; nothing is looked up outside to put the pin there.
A place the table does not know yet gets an empty map with a sentence saying so, and no tiles are
asked for.

And the one entry that sends text from your ledger to a model — off until you switch it on under **Filing**, which shows the exact lines first:

> A counterparty's name and one description line; a name written as initials and a surname is replaced by a code, a first name on its own goes as written. No amounts, account numbers or dates, also where the bank wrote one into the text; a bare number of up to four digits stays in the name, as it is usually a shop's number.

It asks about each counterparty once, and its answer is only a proposal on the question screen: it never puts a transaction in a category by itself.

Nothing in the list uploads your transactions unless you set it up to — the off-site copy carries the whole database, encrypted, and the copilot sends single transactions only if you let it read them. The bank entry's **Sends** line says which way they move:

> OAuth consent + account/transaction reads. No payment initiation.

A phone's list shows its purpose instead: PSD2, read-only.

### What the badges mean

Each entry carries one of four, and three of them say something about how this install is configured.

**Active** means the check behind that feature answered yes: an Enable Banking application id is configured, a bank is linked (for its logo), SimpleFIN is connected, the copilot has a provider, a mail server is set, a notification channel is switched on, a browser has push switched on, the last off-site copy went through, or you have at least one crypto wallet. That last check counts wallets, not chains — a single Bitcoin wallet turns CoinGecko, Blockstream *and* Etherscan active. The update check is Active where updates come from GitHub; it is Off elsewhere and where the operator's own actions are switched off, as in a hosted container.

**Off** is that same check answering no: optional, not set up, nothing being sent.

**Not working** belongs to the one entry that remembers how its last run went, the category proposals: switched on, and the last run failed. The red line under the switch on **Settings → Filing** says the same, and the entry reads **Active** again after the next run that works.

**Available** means keyless and used as part of ordinary operation, so there is no configuration to read back. The Central Bank rates and the map tiles always show this way; jsDelivr does only where this install lacks its own copy of the API reference's script, and reads Off where the copy is there. It is not a claim that a request was made — it means nothing has to be switched on for one to happen. The scheduled rates refresh, for instance, only runs when you hold something in a second currency, unless `FX_AUTO_REFRESH` is on, and that is **off** by default.

The Auth line inside an opened row ends in **Required** or **Optional**. Only the bank link is Required. Etherscan is the one entry with an API key of its own, and the Auth line is where it says it works without one:

> Works without a key; a key raises the rate limit

That key is `ETHERSCAN_API_KEY`, in the [Configuration reference](../self-hosting/configuration.md).

### What the catalog does not cover {#what-the-catalogue-does-not-cover}

It is a list kept by hand, and a check holds it to the source: every web address the code holds is a host on the list, or one that is not a call — a link, an example, a name inside a file format.

Where you or your browser choose the address, one entry stands for the kind. **AI provider (assistant)** is whichever provider the copilot is pointed at — a cloud provider, a model on this box, or none — see [The copilot](copilot.md). **Notification channels** go to whatever delivery service you name, and none exists until you add one — see [Notifications](notifications.md). **Web push** goes through the push service of the browser you switched it on in, and cannot be read on the way:

> The alert, encrypted for your device: the push service sees that a message went to it and when, not what it says.

**Off-site backup** is the remote the operator names — see [Backups](backups.md).

Two things are not on it. Links you open yourself — the source code, a place on Google Maps — which your browser follows only when you click. And the packages that installing and updating fetch from their public registries.

One entry that *is* on the list is configured nowhere: **GitHub (updates)**. While you are signed in, Balance asks the GitHub repository it updates from for its newest published release — on page load and once an hour after that — and sends the version it runs. From another host or a local mirror it asks nothing. Nothing about your finances goes with it, and no screen has a switch for it; the operator setting that turns off the server's own actions turns it off too.

Which is the honest limit of the screen. It tells you what this build is capable of contacting. If you want to know what your machine actually contacted, watch the machine.

## On a phone

Settings on a phone is a tree of four groups — bank connections, money and categories, smart and notifications, and system — with no security group among them. **App lock** and **Devices and sessions** stand in the third, beside **Notification channels** — app lock because the phone is the device it locks; **API keys** are set up on a larger screen. Changing your password, your recovery codes and **Two-step verification** are not in Settings on either surface: they sit in the account menu behind the initial at the top right.

The initial at the top right opens a sheet that carries three of the account menu's rows. **Recovery codes** and **Two-step verification** open the same panels as on a larger screen, across the whole width, and do the same things: a count of the codes left and a new set, and a new authenticator app behind the current code or a recovery code. **Devices and sessions** opens the list in Settings. Changing your password is the one account row the sheet does not carry; it sits in the account menu on a larger screen.

The devices list on a phone is a card per device — its name, the network, how many sign-ins or since when, and when it was last seen — with **Sign out** under every device but this one. It asks in place before it does anything, and names the device. **Sign out everywhere** stands above the list and asks the same way, in the large screen's words, then for your password and an authenticator code.

App lock deserves the extra sentence, because it is the phone feature on this page. It is a switch stored in one browser and the passkey added there, so switching it on elsewhere does not reach the phone in your hand; that is the per-device rule above, read from the other end. Under the switch the phone lists the account's passkeys as a larger screen does, and **Delete** under each removes that one after asking, and after your password and the code from your authenticator app; deleting the one marked *this device* switches the lock off here. **Reset & try again** is on a larger screen only.

Signing in is unchanged: password, then the six-digit code. Signing out is in two places and only one of them asks — the initial at the top right opens a sheet that asks first, while the button at the foot of Settings signs you out on the tap.

**Settings → External services** is on the phone, as a list of names, what each is for and the hosts it calls, with a colored dot standing in for the **Active** / **Off** / **Available** / **Not working** badge. The rest of what an entry holds — what triggers the call, what leaves this machine, whether a key is involved, and **Required** or **Optional** — is on a larger screen.

## Where Balance actually sits

The frontend serves your network; the backend listens only on the machine itself and is reached through the frontend. Nothing about Balance is public unless you have deliberately put it there. The one call it makes for itself is the update check to GitHub, which carries the version it runs and nothing of yours — it is on the list above.

The one outbound connection it needs is to your bank's provider, and that one only ever reads — see [Your banks](banks-and-consent.md).

Losing access is a different risk from losing data. [Backups](backups.md) is the other half — and one thing there belongs here too: the recovery key setup shows after your recovery codes opens a backup on another machine and brings your two-factor secret along. Keep it in a password manager, not on this machine and not with the backup.

## Behind a reverse proxy {#setting-trusted-proxies}

If you reach Balance through a reverse proxy — Caddy, nginx or Traefik terminating TLS in front of port 3000, on this box or another — there is one setting to make, and it is a list of addresses: `TRUSTED_PROXY_IPS`, in the backend's `.env` file. It names the machines that may *speak for the visitor*. A request that comes through a proxy carries headers saying where the visitor really came from and which address they typed, and Balance believes those headers only from a peer on that list.

:::figure behind-a-reverse-proxy

**Who needs it:** anyone whose browser reaches Balance through a proxy. Add the proxy's address to the list — the loopback entries already there stay, because the frontend on port 3000 is itself the proxy the backend sits behind. A proxy running on the same machine is loopback too and is already covered.

**Who does not:** anyone who opens Balance straight at the address of the box, by IP or by hostname. There is nothing to add.

:::warn What goes wrong without it
Behind a proxy that is not on the list, Balance takes the proxy for an ordinary visitor and replaces what it says. Two things follow. The session cookie is set without its `Secure` flag, because the frontend saw plain HTTP arrive and has no reason to believe TLS happened one hop earlier. And a passkey may be bound to the wrong address: the frontend forwards the address it was given, so if your proxy rewrites it to an internal one, that is the address the passkey ties itself to — and the browser refuses it at sign-in, with a message naming `WEBAUTHN_RP_ID`. Setting that value directly also works, and the [Configuration reference](../self-hosting/configuration.md) lists both.
:::

**Both halves read one line, and the dashboard edits it.** Settings → Reverse proxy shows the list: the two loopback entries, which are the bundled frontend proxy and stay whatever you save, and your additions — an address or a range each. A save reaches the backend and the frontend proxy without a restart, and the screen says so from the proxy's own answer: it tells the backend which list it is applying on every request, so *applying the same list* on that screen is measured, not assumed. Two things the server refuses, with its reason on the screen: a range of every address, and a range that contains the address you are saving from — a proxy that is believed about the visitor is the last thing a visitor should be able to make of themselves. On an instance where your operator provisions the list, the screen shows it and says who sets it.

Editing the file by hand still works: `TRUSTED_PROXY_IPS` in `backend/.env`, then restart both services (`balance.service` and `balance-frontend.service`). The frontend also says so in its own journal, once per address, when it replaces a header from a peer it does not trust — that line names the setting, and the address it names is the one to add. The full set-up, with the proxy's own configuration, is `docs/self-hosting/expose.md`; if a wrong value has left you unable to sign in, `docs/self-hosting/locked-out.md` has the way back.
